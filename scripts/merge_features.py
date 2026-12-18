"""For calibrating merge.decide(): every region where the captions and Whisper differ in the videos
refined by hand, with its sizes, Whisper's confidence, how well each side fits the audio, and which side
the hand-refined transcript kept. Writes merge/features.jsonl (resumable).
Usage: venv/bin/python -I scripts/merge_features.py [KEY ...]"""
import difflib
import json
import os
import sys
import time

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import clean as cleaner  # noqa: E402
import crosscheck_batch as cc  # noqa: E402
import merge  # noqa: E402

ROOT = '/tmp/align'
OUT = f'{ROOT}/merge/features.jsonl'
FILTERS = json.load(open(f'{ROOT}/batch/filters.json'))


def in_gold(toks, gold):
    sm = difflib.SequenceMatcher(None, toks, gold, autojunk=False)
    return {a + k for a, b, n in sm.get_matching_blocks() for k in range(n)}


def video_features(key, v):
    vid = key.split(':', 1)[1]
    wh, segs = merge.whisper_words(vid)
    lines = [l for l in json.loads(v['original_transcript']) if str(l.get('transcript', '')).strip()]
    cleaned = cleaner.clean(lines, heard=[t for w in wh for t in w['toks']], spoken=cc.spoken,
                            filters=FILTERS.get(key.split(':', 1)[0], []))
    cap = merge.caption_words(cleaned)
    regions, _, stats = merge.regions(cap, wh)
    gold = [t for it in json.loads(v['transcript']) for t in cc.spoken(str(it.get('transcript', '')))]
    ct, _ = merge._flat(cap)
    wt, _ = merge._flat(wh)
    cg, wg = in_gold(ct, gold), in_gold(wt, gold)
    em, spf = merge.emissions(vid)
    duration = em.size(0) * spf
    rows = []
    for r in regions:
        (a1, a2), (b1, b2) = r['ct'], r['wt']
        f = merge.features(r, cap, wh, segs, em, spf, duration)
        f['ctext'], f['wtext'] = f['ctext'][:200], f['wtext'][:200]
        rows.append({'key': key, **f,
                     'gc': round(sum(k in cg for k in range(a1, a2)) / (a2 - a1), 2) if a2 > a1 else None,
                     'gw': round(sum(k in wg for k in range(b1, b2)) / (b2 - b1), 2) if b2 > b1 else None})
    return rows, stats


def main():
    data = json.load(open(f'{ROOT}/batch/all.json'))
    keys = sys.argv[1:] or sorted(
        k for k, v in data.items() if str(v.get('is_refined')).lower() == 'true' and v.get('original_transcript')
        and os.path.exists(f"{ROOT}/batch/whisper/{k.split(':', 1)[1]}.json")
        and os.path.exists(f"{ROOT}/audio/{k.split(':', 1)[1]}.wav"))
    done = {json.loads(l)['key'] for l in open(OUT)} if os.path.exists(OUT) else set()
    for n, key in enumerate(keys):
        if key in done:
            continue
        t = time.time()
        try:
            rows, stats = video_features(key, data[key])
        except Exception as e:
            print('ERROR', key, type(e).__name__, str(e)[:200], flush=True)
            continue
        with open(OUT, 'a') as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
            if not rows:
                f.write(json.dumps({'key': key, 'empty': True}) + '\n')
        print(f'{n + 1}/{len(keys)} {key} regions {len(rows)} {time.time() - t:.0f}s', flush=True)


if __name__ == '__main__':
    main()
