"""Auto-refine v4 against the videos refined by hand: how close its text and sentence start times
are to the hand-refined transcript, next to the cleaned captions alone.
- text: word edits (insert, delete, replace) to turn it into the hand-refined text, per 100 words
- time: for each hand-refined sentence whose start is also a v4 sentence start (same word), the
  difference between the two start times
Usage: venv/bin/python -I scripts/eval_v4.py [KEY ...]   writes merge/eval_v4.json"""
import difflib
import json
import os
import statistics
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import batch  # noqa: E402
import batch2_v4 as batch2  # noqa: E402
import clean as cleaner  # noqa: E402
import crosscheck_batch as cc  # noqa: E402
import merge  # noqa: E402

ROOT = '/tmp/align'
batch2.OUT = f'{ROOT}/batch/out_v4_refined'
batch.OUT = f'{ROOT}/batch/out_v3_refined'
os.makedirs(batch2.OUT, exist_ok=True)
os.makedirs(batch.OUT, exist_ok=True)


def edits(a, b):
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != 'equal')


def start_diffs(transcript, gold):
    """For each gold sentence starting at the same word as one of transcript's, the start difference."""
    m, g = tokens(transcript), tokens(gold)
    sm = difflib.SequenceMatcher(None, m, g, autojunk=False)
    to_gold = {a + k: b + k for a, b, size in sm.get_matching_blocks() for k in range(size)}
    at = {to_gold[p]: t for p, t in starts(transcript) if p in to_gold}
    return [at[p] - t for p, t in starts(gold) if p in at]


def starts(transcript):
    """(token index, start time) of each sentence."""
    out, pos = [], 0
    for it in transcript:
        toks = cc.spoken(str(it.get('transcript', '')))
        if toks:
            out.append((pos, float(it['start'])))
            pos += len(toks)
    return out


def tokens(transcript):
    return [t for it in transcript for t in cc.spoken(str(it.get('transcript', '')))]


def main():
    data = json.load(open(f'{ROOT}/batch/all.json'))
    keys = sys.argv[1:] or sorted(
        k for k, v in data.items() if str(v.get('is_refined')).lower() == 'true' and v.get('original_transcript')
        and os.path.exists(f"{ROOT}/batch/whisper/{k.split(':', 1)[1]}.json")
        and os.path.exists(f"{ROOT}/audio/{k.split(':', 1)[1]}.wav"))
    results = {}
    for n, key in enumerate(keys):
        v = data[key]
        gold = [g for g in json.loads(v['transcript']) if str(g.get('transcript', '')).strip()]
        try:
            batch2.process(key, v)
        except Exception as e:
            print('SKIP', key, type(e).__name__, str(e)[:120], flush=True)
            continue
        out = json.load(open(f"{batch2.OUT}/{key.replace(':', '__')}.json"))
        vid = key.split(':', 1)[1]
        wh, _ = merge.whisper_words(vid)
        lines = [l for l in json.loads(v['original_transcript']) if str(l.get('transcript', '')).strip()]
        cleaned = cleaner.clean(lines, heard=[t for w in wh for t in w['toks']], spoken=cc.spoken,
                                filters=batch2.FILTERS.get(key.split(':', 1)[0], []))
        g, m = tokens(gold), tokens(out['transcript'])
        c = [t for text in cleaned if text for t in cc.spoken(text)]
        diffs = start_diffs(out['transcript'], gold)
        old = f"{batch.OUT}/{key.replace(':', '__')}.json"
        if not os.path.exists(old):
            try:
                batch.process(key, v)
            except Exception as e:
                print('  old pipeline', type(e).__name__, str(e)[:120], flush=True)
        old = json.load(open(old))['transcript'] if os.path.exists(old) else None
        old_diffs = start_diffs(old, gold) if old else []
        results[key] = {'gold_words': len(g), 'caption_edits': edits(c, g), 'v4_edits': edits(m, g),
                        'gold_sentences': len(gold), 'matched_starts': len(diffs),
                        'start_diffs': [round(d, 3) for d in diffs], 'quality': out['quality'],
                        'v3_edits': edits(tokens(old), g) if old else None,
                        'v3_start_diffs': [round(d, 3) for d in old_diffs]}
        r = results[key]
        print(f"{n + 1}/{len(keys)} {key} edits/100 caption {100 * r['caption_edits'] / max(1, r['gold_words']):.2f} "
              f"v4 {100 * r['v4_edits'] / max(1, r['gold_words']):.2f} starts {len(diffs)}/{len(gold)} "
              f"median |d| v4 {statistics.median([abs(d) for d in diffs]) if diffs else 0:.2f} "
              f"v3 {statistics.median([abs(d) for d in old_diffs]) if old_diffs else 0:.2f}", flush=True)
    json.dump(results, open(f'{ROOT}/merge/eval_v4.json', 'w'))


if __name__ == '__main__':
    main()
