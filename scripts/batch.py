"""Auto-refine every private video: download its audio, re-split its captions, align, check, and save
the result for import. Resumable: videos already in the log are skipped.
Usage: venv/bin/python -I scripts/batch.py [KEY ...]   (no keys: all private videos)"""
import json
import os
import subprocess
import sys
import time
import traceback

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import aligner  # noqa: E402
import crosscheck_batch as cc  # noqa: E402
import segment  # noqa: E402

ROOT, AUDIO = '/Users/songtao/Projects/dictation-studio-align/new/batch', '/Users/songtao/Projects/dictation-studio-align/new/audio'
OUT, LOG = f'{ROOT}/out', f'{ROOT}/log.jsonl'
YTDLP = '/Users/songtao/Projects/dictation-studio-align/venv/bin/yt-dlp'
PROXY = 'http://127.0.0.1:6268'
PARAMS = {'min_words': 5, 'max_words': 28, 'min_part': 8}
# Where speech of the captions ends, for videos whose last sentences were aligned into the outro
# Each channel's transcript filters from the admin editor
FILTERS = json.load(open(f'{ROOT}/filters.json'))
END_LIMITS = json.load(open(f'{ROOT}/end_limits.json')) if os.path.exists(f'{ROOT}/end_limits.json') else {}
os.makedirs(OUT, exist_ok=True)


class Skip(Exception):
    pass


def log(key, status, **kw):
    entry = {'key': key, 'status': status, 'at': time.strftime('%H:%M:%S'), **kw}
    with open(LOG, 'a') as f:
        f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    print(json.dumps(entry, ensure_ascii=False), flush=True)


def download(vid):
    wav = f'{AUDIO}/{vid}.wav'
    if os.path.exists(wav):
        return wav
    found = lambda: [f for f in os.listdir(AUDIO) if f.startswith(vid + '.') and not f.endswith(('.wav', '.part'))]
    if not found():
        r = subprocess.run([YTDLP, '-q', '--no-warnings', '--no-playlist', '--proxy', PROXY,
                            '--cookies-from-browser', 'chrome', '--js-runtimes', 'node', '-f', 'bestaudio/best',
                            '-o', f'{AUDIO}/{vid}.%(ext)s', f'https://www.youtube.com/watch?v={vid}'],
                           capture_output=True, text=True, timeout=900)
        if not found():
            lines = [l for l in (r.stderr or '').splitlines() if 'ERROR' in l] or ['no file']
            raise Skip('download_failed: ' + lines[-1][:200])
    subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', '-i', f'{AUDIO}/{found()[0]}', '-vn', '-ac', '1',
                    '-ar', '16000', wav], check=True, timeout=600)
    return wav


def caption_distance(t, lines):
    return min(0.0 if l['start'] <= t <= l['end'] else min(abs(t - l['start']), abs(t - l['end'])) for l in lines)


def process(key, v):
    vid = key.split(':', 1)[1]
    lines = json.loads(v.get('original_transcript') or v.get('transcript') or '[]')
    lines = [l for l in lines if isinstance(l, dict) and str(l.get('transcript', '')).strip()]
    if not lines:
        raise Skip('no_transcript')
    text = ' '.join(str(l['transcript']) for l in lines)
    letters = [c for c in text if c.isalpha()]
    if letters and sum(not c.isascii() for c in letters) / len(letters) > 0.3:
        raise Skip('not_english')
    marks = sum(text.count(c) for c in '.?!') / max(1, len(text.split())) * 100
    if marks < 2:
        raise Skip(f'no_punctuation ({marks:.1f} sentence ends per 100 words)')
    # Whisper's words decide whether bracketed text and labels are spoken
    heard = [h['word'] for h in cc.heard_words(vid)] if os.path.exists(f'{ROOT}/whisper/{vid}.json') else None
    sents = segment.sentences_of(lines, **PARAMS, heard=heard, spoken=cc.spoken,
                                 filters=FILTERS.get(key.split(':', 1)[0], []))
    wav = download(vid)
    res = aligner.align(wav, [s['text'] for s in sents], end_limit=END_LIMITS.get(key))
    cap_end = max(float(l['end']) for l in lines)
    # Captions that end well before the audio are for another cut of the video, or another video
    if cap_end > res['duration'] + 5 or res['duration'] > cap_end * 1.5 + 30:
        raise Skip(f"audio_mismatch (captions end {cap_end:.0f}s, audio {res['duration']:.0f}s)")
    review = []
    for k, (s, a) in enumerate(zip(sents, res['sentences'])):
        n = len(s['text'].split())
        dist = caption_distance(a['spokenStart'], lines)
        flags = [f for f, bad in (('low score', a['meanScore'] < 0.5), ('rate', a['rate'] > 5 or a['rate'] < 0.8),
                                  ('off captions', dist > 1.5), ('long', n > PARAMS['max_words']),
                                  ('short', n < PARAMS['min_words'])) if bad]
        review.append({'i': k, **a, 'captionDistance': round(dist, 2), 'words': n, 'flags': flags, 'text': s['text']})
    transcript = [{'start': a['start'], 'end': a['end'], 'transcript': s['text']} for s, a in zip(sents, res['sentences'])]
    bad = [t for t in range(len(transcript) - 1) if transcript[t]['end'] > transcript[t + 1]['start'] + 1e-6]
    if bad or any(t['end'] <= t['start'] for t in transcript):
        raise Skip(f'bad_times (overlaps at {bad[:5]})')
    json.dump({'key': key, 'duration': res['duration'], 'transcript': transcript, 'review': review},
              open(f"{OUT}/{key.replace(':', '__')}.json", 'w'), ensure_ascii=False)
    return {'sentences': len(transcript), 'lines': len(lines), 'flagged': sum(bool(r['flags']) for r in review)}


def main():
    data = json.load(open(f'{ROOT}/all.json'))
    keys = sys.argv[1:] or sorted(k for k, v in data.items() if v.get('visibility') == 'private')
    done = {json.loads(l)['key'] for l in open(LOG)} if os.path.exists(LOG) else set()
    for key in keys:
        if key in done:
            continue
        t0 = time.time()
        try:
            result = process(key, data[key])
            log(key, 'ok', seconds=round(time.time() - t0), **result)
        except Skip as e:
            log(key, 'skipped', reason=str(e))
        except Exception as e:
            log(key, 'error', reason=f'{type(e).__name__}: {e}'[:300], trace=traceback.format_exc()[-600:])
        print(f'  {time.time() - t0:.0f}s', flush=True)
        time.sleep(2)


if __name__ == '__main__':
    main()
