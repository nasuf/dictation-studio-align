"""P2 trial: does the two aligners disagreeing find the mistakes MMS_FA's low score was marking?
Per evaluation video, the MMS meanScore of each auto-refined sentence against how far Qwen put its spoken
range (eval/qwen) from MMS's, and the sentences' times against the hand-refined transcript (eval_timing.py
compares them). Per sentence: text-marked? (the mark's rule on MMS's score), how far the aligners' spoken
ranges differ, and whether its row time is off by over 0.3 s / 1 s from the hand-refined one. Prints the
tables. Usage: venv/bin/python -I scripts/qwen_score.py"""
import collections
import difflib
import json
import os
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_timing as et  # noqa: E402
import eval_votes as ev  # noqa: E402
import review_marks as rm  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'
AGREE = 0.15


def main():
    dump = json.load(open(f'{EVAL}/refined_dump.json'))
    rows = []
    for f in sorted(os.listdir(f'{EVAL}/qwen')):
        key = f[:-5].replace('__', ':', 1)
        o = json.load(open(f'{EVAL}/out_v4/{f}'))
        q = json.load(open(f'{EVAL}/qwen/{f}'))['sentences']
        review = o['review']
        mms = [(r['spokenStart'], r['spokenEnd']) for r in review]
        times = {n: et.rows_of(x, o['duration'])
                 for n, x in (('mms', mms), ('qwen', [(x['spokenStart'], x['spokenEnd']) if x else m
                                                      for x, m in zip(q, mms)]))}
        gold = [g for g in dump[key]['transcript'] if str(g.get('transcript', '')).strip()]
        a, ar, af = ev.flat([{'transcript': r['text']} for r in review])
        g, gr, gf = ev.flat(gold)
        sm = difflib.SequenceMatcher(None, a, g, autojunk=False)
        tg = {i + d: j + d for i, j, n in sm.get_matching_blocks() for d in range(n)}
        for k, r in enumerate(review):
            s0 = af[k]
            s1 = (af[k + 1] if k + 1 < len(af) else len(a)) - 1
            if s1 < s0 or s0 not in tg or s1 not in tg:
                continue
            g0, g1 = tg[s0], tg[s1]
            p = gr[g0]
            last = (gf[p + 1] - 1) if p + 1 < len(gf) else len(g) - 1
            if gr[g1] != p or gf[p] != g0 or g1 != last:
                continue
            apart = max(abs(mms[k][0] - q[k]['spokenStart']), abs(mms[k][1] - q[k]['spokenEnd'])) if q[k] else None
            gs, ge = float(gold[p]['start']), float(gold[p]['end'])
            rows.append({
                'key': key, 'i': k,
                'marked': 'low score' in r['flags'] and len(r['text'].split()) >= rm.ROW_WORDS
                          and r['meanScore'] < rm.LOW and not rm.on_anchor(r),
                'meanScore': r['meanScore'], 'apart': apart, 'text': r['text'][:80],
                **{f'{n}{tol}': max(abs(times[n][k][0] - gs), abs(times[n][k][1] - ge)) > tol
                   for n in ('mms', 'qwen') for tol in (0.3, 1.0)}})
    report(rows)
    json.dump(rows, open(f'{EVAL}/qwen_score.json', 'w'), ensure_ascii=False)


def report(rows):
    marked = [r for r in rows if r['marked']]
    c = collections.Counter()
    for r in rows:
        band = None if r['apart'] is None else 'agree' if r['apart'] <= AGREE else \
            '0.15-0.5' if r['apart'] <= 0.5 else '0.5-1' if r['apart'] <= 1 else 'over 1'
        c['rows', band] += 1
        for tol in (0.3, 1.0):
            c['mms', band, tol] += r[f'mms{tol}']
            c['qwen', band, tol] += r[f'qwen{tol}']
    print('sentences', len(rows), 'text-marked', len(marked))
    print('band of |mms - qwen| spoken range:  share of rows, and share off by over 0.3 s / 1 s')
    for band in ('agree', '0.15-0.5', '0.5-1', 'over 1', None):
        n = c['rows', band]
        if n:
            print(f'{str(band):10} {n:6} {100 * n / len(rows):5.1f}%  mms off>0.3 {100 * c["mms", band, 0.3] / n:5.1f}%'
                  f'  >1 {100 * c["mms", band, 1.0] / n:5.1f}%   qwen off>0.3 {100 * c["qwen", band, 0.3] / n:5.1f}%'
                  f'  >1 {100 * c["qwen", band, 1.0] / n:5.1f}%')
    for tol in (0.3, 1.0):
        got = [r for r in marked if not r[f'mms{tol}']]
        print(f'\ntext-marked not off by over {tol} s with MMS: {len(got)} of {len(marked)}')
        for r in got[:10]:
            print(f"  {r['key'][:24]:26} row {r['i']:3} apart {r['apart'] and round(r['apart'], 2)} "
                  f"qwen off {r[f'qwen{tol}']} score {r['meanScore']}  {r['text'][:60]}")
    disagree = [r for r in rows if r['apart'] is not None and r['apart'] > 0.5]
    d = [r for r in marked if r['apart'] is not None and r['apart'] > 0.5]
    for tol in (0.3, 1.0):
        if disagree and marked:
            print(f'\n|apart|>0.5: {len(disagree)} rows, off>{tol} by mms {100 * sum(x[f"mms{tol}"] for x in disagree) / len(disagree):.0f}%,'
                  f' qwen {100 * sum(x[f"qwen{tol}"] for x in disagree) / len(disagree):.0f}%'
                  f'; text-marked also apart: {len(d)} of {len(marked)}')


if __name__ == '__main__':
    main()
