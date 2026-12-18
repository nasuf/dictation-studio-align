"""Auto-refine v4 (frozen: MMS_FA, CC-BY-NC, kept only to reproduce the v4 evaluation; batch2.py is v5): the audio decides what was said. Captions are merged with what Whisper heard
(merge.py), split into dictation sentences (segment.py), force-aligned to the audio, and each sentence
is checked against where Whisper heard its words: one placed away from them is aligned again inside
that window. A quality check decides whether the video can be published as it is.
Writes batch/out_v4/{key}.json {key, duration, transcript, review, quality, merge}.
Usage: venv/bin/python -I scripts/batch2.py [KEY ...]"""
import difflib
import json
import os
import statistics
import sys
import time
import traceback

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import aligner  # noqa: E402
import clean as cleaner  # noqa: E402
import crosscheck_batch as cc  # noqa: E402
import merge  # noqa: E402
import segment  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align/new/batch'
OUT, LOG = f'{ROOT}/out_v4', f'{ROOT}/log_v4.jsonl'
PARAMS = {'min_words': 5, 'max_words': 28, 'min_part': 8}
FILTERS = json.load(open(f'{ROOT}/filters.json'))
OFF = 1.0          # a sentence edge further than this from where Whisper heard it is realigned
WINDOW = 0.6       # seconds around Whisper's times a realigned sentence may move in
# Quality gate: publish only when the captions and the audio agree and the alignment is sure
# (off_share is reported but not gated: on the hand-refined videos a sentence flagged off Whisper was
# no more often wrong than one not flagged, 5% vs 4%)
GATE = {'agreement': 0.90, 'low_score_share': 0.10}
os.makedirs(OUT, exist_ok=True)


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


def _align_words(em, spf, a, b, words):
    """Word spans [(word, start, end, score)] of words aligned inside frames a..b, or None."""
    flat = [aligner.STAR] + words + [aligner.STAR]
    tokens = aligner._tokenizer(flat)
    if b - a < sum(len(t) for t in tokens) * 2:
        return None
    spans = aligner._aligner(em[a:b], tokens)
    out = []
    for w, sp in zip(words, spans[1:-1]):
        sp = aligner._compact(list(sp), spf)
        frames = sum(t.end - t.start for t in sp)
        score = sum(t.score * (t.end - t.start) for t in sp) / max(1, frames)
        out.append((w, (a + sp[0].start) * spf, (a + sp[-1].end) * spf, score))
    return out


def align(em, spf, duration, texts, anchor):
    """Like aligner.align on precomputed emissions, then every sentence placed more than OFF away from
    its Whisper anchor is aligned again inside the anchor's window."""
    flat, owner = [aligner.STAR], [-1]
    for i, text in enumerate(texts):
        ws = aligner.words_of(text)
        if not ws:
            raise Skip(f'nothing to align in sentence {i}: {text!r}')
        flat += ws + [aligner.STAR]
        owner += [i] * len(ws) + [-1]
    spans = aligner._aligner(em, aligner._tokenizer(flat))
    per = [[] for _ in texts]
    for w, i, sp in zip(flat, owner, spans):
        if i >= 0:
            sp = aligner._compact(list(sp), spf)
            frames = sum(t.end - t.start for t in sp)
            per[i].append((w, sp[0].start * spf, sp[-1].end * spf,
                           sum(t.score * (t.end - t.start) for t in sp) / frames))
    realigned = []
    for k, p in enumerate(per):
        an = anchor[k]
        if not an:
            continue
        if abs(p[0][1] - an[0]) <= OFF and abs(p[-1][2] - an[1]) <= OFF:
            continue
        lo = an[0] - WINDOW
        hi = an[1] + WINDOW
        if k > 0 and anchor[k - 1]:
            lo = max(lo, anchor[k - 1][1] - 0.2)
        if k + 1 < len(per) and anchor[k + 1]:
            hi = min(hi, anchor[k + 1][0] + 0.2)
        got = _align_words(em, spf, max(0, int(lo / spf)), min(em.size(0), int(hi / spf) + 1),
                           [x[0] for x in p])
        if got:
            per[k] = got
            realigned.append(k)
    for p in per:
        for j, (w, s, e, sc) in enumerate(p):
            limit = aligner.MAX_WORD + aligner.PER_LETTER * len(w)
            if e - s > limit:
                p[j] = (w, e - limit, e, sc) if j == 0 else (w, s, s + limit, sc)
    n = len(texts)
    starts = [p[0][1] for p in per]
    ends = [p[-1][2] for p in per]
    # Realigned sentences can now overlap a neighbour: never start before the previous one ends
    for k in range(1, n):
        if starts[k] < ends[k - 1]:
            starts[k] = ends[k - 1]
            ends[k] = max(ends[k], starts[k] + 0.05)
    pad = aligner.PAD
    seg_start = [max(0.0, starts[0] - pad)] + [min(ends[k - 1] + pad, starts[k]) for k in range(1, n)]
    seg_end = seg_start[1:] + [min(duration, ends[-1] + pad)]
    out = []
    for k in range(n):
        scores = [x[3] for x in per[k]]
        out.append({'start': round(seg_start[k], 3), 'end': round(seg_end[k], 3),
                    'spokenStart': round(starts[k], 3), 'spokenEnd': round(ends[k], 3),
                    'meanScore': round(statistics.mean(scores), 3),
                    'weakWords': [x[0] for x in per[k] if x[3] < 0.3]})
    return out, realigned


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
    em, spf = merge.emissions(vid)
    duration = em.size(0) * spf
    feats = [merge.features(r, cap, wh, segs, em, spf, duration) for r in regions]
    sides = merge.resolve_moves(regions, {k: merge.decide(f) for k, f in enumerate(feats)}, cap, wh)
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
    res, realigned = align(em, spf, duration, [s['text'] for s in sents], anchor)

    review = []
    for k, (s, a) in enumerate(zip(sents, res)):
        an = anchor[k]
        off = None if not an else round(max(abs(a['spokenStart'] - an[0]), abs(a['spokenEnd'] - an[1])), 2)
        flags = [f for f, bad in (('low score', a['meanScore'] < 0.5), ('off whisper', off is not None and off > OFF),
                                  ('not heard', heard[k] < 0.5)) if bad]
        review.append({'i': k, **a, 'anchor': an and [round(an[0], 2), round(an[1], 2)], 'off': off,
                       'heard': round(heard[k], 2), 'realigned': k in realigned, 'flags': flags, 'text': s['text']})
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
        'low_score_share': round(sum('low score' in r['flags'] for r in review) / n, 3),
        'off_share': round(sum('off whisper' in r['flags'] for r in review) / n, 3),
        'realigned': len(realigned),
    }
    quality['publish'] = quality['agreement'] >= GATE['agreement'] and \
        quality['low_score_share'] <= GATE['low_score_share']
    if whisper_redone is not None:
        quality['whisper_redone'] = whisper_redone  # the problems left after transcribing again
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
