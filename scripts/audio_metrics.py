"""Audio difficulty metrics per English video, from Whisper's word timings (batch/whisper) and the
current transcript (difficulty/transcripts.json):
  wpm      words per minute of speech: transcript words Whisper heard, over the time they take
           (each word at most 1 s, plus the pauses between them up to MAX_PAUSE; longer silences,
           music and untranscribed talk don't count)
  clarity  share of transcript words Whisper heard (in runs of at least two), counting only misses of
           up to MAX_MISS words: accent, noise, overlapping voices and music lower it
Writes difficulty/audio_metrics.json {key: {wpm, clarity}}.
Usage: venv/bin/python -I scripts/audio_metrics.py"""
import difflib
import json
import os
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402

ROOT = '/tmp/align'
MAX_PAUSE = 0.5
MAX_WORD = 1.0
MIN_HEARD = 30
MAX_MISS = 12


def metrics(transcript, heard):
    toks = [w for item in transcript for w in cc.spoken(item.get('transcript', ''))]
    if not toks:
        return None
    sm = difflib.SequenceMatcher(None, toks, [h['word'] for h in heard], autojunk=False)
    matched = sorted(b + k for a, b, n in sm.get_matching_blocks() if n >= 2 for k in range(n))
    if len(matched) < MIN_HEARD:
        return None
    seconds = 0.0
    for j, i in enumerate(matched):
        w = heard[i]
        seconds += min(MAX_WORD, max(0.0, w['end'] - w['start']))
        if j + 1 < len(matched) and matched[j + 1] == i + 1:
            gap = heard[i + 1]['start'] - w['end']
            if 0 < gap <= MAX_PAUSE:
                seconds += gap
    # Clarity counts only short misses: a long run Whisper didn't hear is an outro, a song or captions
    # of something else, not a hard-to-hear speaker
    got = len(matched)
    missed = sum(i2 - i1 for tag, i1, i2, _, _ in sm.get_opcodes() if tag != 'equal' and i2 - i1 <= MAX_MISS)
    return {'wpm': round(got / seconds * 60, 1), 'clarity': round(got / (got + missed), 3)}


def main():
    videos = json.load(open(f'{ROOT}/difficulty/transcripts.json'))
    out = {}
    for key, v in sorted(videos.items()):
        vid = key.split(':', 1)[1]
        if not os.path.exists(f'{ROOT}/batch/whisper/{vid}.json') or not v.get('transcript'):
            continue
        m = metrics(json.loads(v['transcript']), cc.heard_words(vid))
        if m:
            out[key] = m
    json.dump(out, open(f'{ROOT}/difficulty/audio_metrics.json', 'w'), indent=1)
    print('videos', len(videos), 'with audio metrics', len(out))


if __name__ == '__main__':
    main()
