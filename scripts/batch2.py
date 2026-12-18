"""Auto-refine v5: the audio decides what was said. Captions are merged with what Whisper heard (merge.py
with qwen_decide's rules; each side's fit to the audio is the share of its words Parakeet heard,
qwen_merge.score), split into dictation sentences (segment.py) and timed with Qwen3-ForcedAligner
(qwen_align_sentences.py, Apache-2.0) in windows cut between Whisper anchors. Each row keeps how far Qwen put
it from where Whisper heard it and how much of it Whisper and Parakeet heard; qwen_review_marks turns those
into text marks and the quality gate (set on the 228 evaluation videos, P2). MMS_FA (CC-BY-NC) isn't used:
batch2_v4.py keeps v4 to reproduce its evaluation.
Writes batch/out_v5/{key}.json {key, duration, transcript, review, quality, merge}.
Usage: venv/bin/python -I scripts/batch2.py [KEY ...]"""
import difflib
import json
import os
import sys
import time
import traceback

import soundfile as sf

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import clean as cleaner  # noqa: E402
import crosscheck_batch as cc  # noqa: E402
import merge  # noqa: E402
import parakeet_words  # noqa: E402
import qwen_align_sentences  # noqa: E402
import qwen_decide  # noqa: E402
import qwen_merge  # noqa: E402
import qwen_review_marks  # noqa: E402
import segment  # noqa: E402
import vote_parakeet as vp  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align/new/batch'
OUT, LOG = f'{ROOT}/out_v5', f'{ROOT}/log_v5.jsonl'
PARAKEET = f'{ROOT}/parakeet'  # Parakeet's words per video (parakeet_words), transcribed when missing
PARAMS = {'min_words': 5, 'max_words': 28, 'min_part': 8}
FILTERS = json.load(open(f'{ROOT}/filters.json'))
OFF = 1.0          # a sentence edge further than this from where Whisper heard it is flagged 'off whisper'


class Skip(Exception):
    pass


def anchors(sents, wh):
    """Per sentence, (Whisper start of its first heard word, end of its last) or None: from runs of
    at least two words both have."""
    toks, owner = [], []
    for k, s in enumerate(sents):
        ws = cc.spoken(s['text'])
        toks += ws
        owner += [k] * len(ws)
    wt, wo = merge._flat(wh)
    wtok_word = [i for i, (a, b) in enumerate(wo) for _ in range(a, b)]
    sm = difflib.SequenceMatcher(None, toks, wt, autojunk=False)
    times = [[] for _ in sents]
    for a, b, n in sm.get_matching_blocks():
        if n >= 2:
            for d in range(n):
                w = wh[wtok_word[b + d]]
                times[owner[a + d]].append((w['start'], w['end']))
    heard = [len(t) / max(1, len(cc.spoken(s['text']))) for t, s in zip(times, sents)]
    return [(t[0][0], t[-1][1]) if len(t) >= 2 else None for t in times], heard


def unmatched(ids, wh, segs):
    """Whisper words with no caption counterpart that weren't added: {text, conf, t0, t1}."""
    return {'text': ' '.join(wh[i]['text'] for i in ids), 'conf': round(merge.confidence(wh, segs, ids), 3),
            't0': wh[ids[0]]['start'], 't1': wh[ids[-1]]['end']}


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
    if not os.path.exists(f'{cc.WHISPER}/{vid}.json') or not os.path.exists(f'{cc.AUDIO}/{vid}.wav'):
        raise Skip('no_audio_or_whisper')

    whisper_redone = cc.redo_whisper(vid, lines) if cc.whisper_problems(vid, lines) else None
    wh, segs = merge.whisper_words(vid)
    cleaned = cleaner.clean(lines, heard=[t for w in wh for t in w['toks']], spoken=cc.spoken,
                            filters=FILTERS.get(key.split(':', 1)[0], []))
    cap = merge.caption_words(cleaned)
    regions, anchored, stats = merge.regions(cap, wh)
    # Each side's fit to the audio: the share of its words Parakeet heard there (no MMS emissions)
    qwen_merge.PARAKEET = parakeet_words.words_for(vid, audio=cc.AUDIO, out=PARAKEET)
    merge.score = qwen_merge.score
    wave, sr = sf.read(f'{cc.AUDIO}/{vid}.wav')
    duration = len(wave) / sr
    feats = [merge.features(r, cap, wh, segs, None, None, duration) for r in regions]
    sides = merge.resolve_moves(regions, {k: qwen_decide.decide(f) for k, f in enumerate(feats)}, cap, wh)
    # 'drop' takes Whisper's side too: nothing (Whisper heard nothing there)
    take = {k: side != 'caption' for k, side in sides.items()}
    decisions = [{**f, 'side': sides[k]} for k, f in enumerate(feats)]
    # Inside regions kept as captioned: discourse phrases only Whisper has are added on their own, and
    # what else only Whisper has is kept for review
    for k, r in enumerate(list(regions)):
        if sides[k] != 'caption' or r['lead'] or r['trail'] or not r['w']:
            continue
        if not r['c']:
            decisions[k]['unmatched'] = [unmatched(r['w'], wh, segs)]
            continue
        subs, link, others = merge.inside_inserts(r, cap, wh, segs)
        decisions[k]['unmatched'] = [unmatched(ids, wh, segs) for ids in others]
        if subs:
            anchored.update(link)
        for sub in subs:
            take[len(regions)] = True
            regions.append(sub)
            decisions.append({'nc': 0, 'nw': len(sub['w']), 't0': round(sub['t0'], 2), 't1': round(sub['t1'], 2),
                              'lead': False, 'trail': False, 'conf': round(merge.confidence(wh, segs, sub['w']), 3),
                              'sc': None, 'sw': None, 'ctext': '', 'wtext': ' '.join(wh[i]['text'] for i in sub['w']),
                              'side': 'whisper', 'discourse': True})
    merged, source = merge.merged_lines(cleaned, cap, wh, regions, anchored, take)

    sents = segment.sentences_of(None, **PARAMS, texts=merged)
    if not sents:
        raise Skip('nothing_spoken')
    for s in sents:
        s['text'] = merge.tidy(s['text'])
    anchor, heard = anchors(sents, wh)
    res, realigned = qwen_align_sentences.align(wave, sr, duration, [s['text'] for s in sents], anchor)

    review = []
    for k, (s, a) in enumerate(zip(sents, res)):
        an = anchor[k]
        off = None if not an else round(max(abs(a['spokenStart'] - an[0]), abs(a['spokenEnd'] - an[1])), 2)
        flags = [f for f, bad in (('off whisper', off is not None and off > OFF), ('not heard', heard[k] < 0.5)) if bad]
        toks = cc.spoken(s['text'])
        pheard = vp.found(toks, vp.window(qwen_merge.PARAKEET, a['spokenStart'], a['spokenEnd'])) if toks else None
        review.append({'i': k, **a, 'anchor': an and [round(an[0], 2), round(an[1], 2)], 'off': off,
                       'heard': round(heard[k], 2), 'pheard': None if pheard is None else round(pheard, 2),
                       'realigned': k in realigned, 'flags': flags, 'text': s['text']})
    transcript = [{'start': a['start'], 'end': a['end'], 'transcript': s['text']} for s, a in zip(sents, res)]
    bad = [t for t in range(len(transcript) - 1) if transcript[t]['end'] > transcript[t + 1]['start'] + 1e-6]
    if bad or any(t['end'] <= t['start'] for t in transcript):
        raise Skip(f'bad_times (overlaps at {bad[:5]})')

    n = len(review)
    quality = {
        # Share of the caption words Whisper heard too (before the merge): the captions are the video's
        'agreement': round(stats['anchored'] / max(1, stats['caption_tokens']), 3),
        'whisper_words_added': sum(x == 'whisper' for x in source),
        'caption_words_dropped': sum(len(r['c']) for k, r in enumerate(regions) if take.get(k)),
        'regions_changed': sum(take.values()),
        'off_share': round(sum('off whisper' in r['flags'] for r in review) / n, 3),
        'text_marked_share': round(sum(qwen_review_marks.text_marked(r) for r in review) / n, 3),
    }
    quality['publish'] = qwen_review_marks.publish(quality)
    if whisper_redone is not None:
        quality['whisper_redone'] = whisper_redone  # the problems left after transcribing again
    os.makedirs(OUT, exist_ok=True)
    json.dump({'key': key, 'duration': duration, 'transcript': transcript, 'review': review,
               'quality': quality, 'merge': decisions},
              open(f"{OUT}/{key.replace(':', '__')}.json", 'w'), ensure_ascii=False)
    return {'sentences': n, **quality}


def log(key, status, **kw):
    entry = {'key': key, 'status': status, 'at': time.strftime('%H:%M:%S'), **kw}
    with open(LOG, 'a') as f:
        f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    print(json.dumps(entry, ensure_ascii=False), flush=True)


def main():
    data = json.load(open(f'{ROOT}/all.json'))
    keys = sys.argv[1:] or sorted(json.load(open(f'{ROOT}/auto_import.json')))
    done = {json.loads(l)['key'] for l in open(LOG)} if os.path.exists(LOG) and not sys.argv[1:] else set()
    for key in keys:
        if key in done:
            continue
        t0 = time.time()
        try:
            log(key, 'ok', seconds=round(time.time() - t0), **process(key, data[key]))
        except Skip as e:
            log(key, 'skipped', reason=str(e))
        except Exception as e:
            log(key, 'error', reason=f'{type(e).__name__}: {e}'[:300], trace=traceback.format_exc()[-800:])


if __name__ == '__main__':
    main()
