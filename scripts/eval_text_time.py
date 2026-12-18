"""P2-1 (text marks): is a row's time right, judged without the hand-refined boundary. Rows are end to end, so
the boundary between two rows is right when it lies after the previous row's last word and before the next
row's first word, and a row is right when its window covers the words Whisper heard for it (its anchor) and
swallows none of its neighbours' words. Where in a pause the boundary falls is a convention, and the
hand-refined transcripts do it inconsistently, so it is not counted as an error here. Cross-tabulated with the
LLM's "the words match" (eval/text_llm_eval.json) and with the error against the gold row, before and after the
anchor repair of eval_time_fix. Local only, no API.
Usage: venv/bin/python -I scripts/eval_text_time.py"""
import collections
import difflib
import json
import os
import sys

import numpy as np

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_time_fix as tf  # noqa: E402
import eval_votes as ev  # noqa: E402
import review_marks as rm  # noqa: E402

EVAL = tf.EVAL
TOL = 0.1     # seconds: a boundary this close to a word's edge is not inside it
EARLY = 1.0   # the first row starting more than this before its first word is dead time


def judge(rev, st, en):
    """Per row: (ok, why). ok None when the row has no anchor to judge with."""
    out = []
    for k, r in enumerate(rev):
        a = r.get('anchor')
        if not a or r['heard'] < 0.8:
            out.append((None, 'no anchor'))
            continue
        why = []
        if st[k] > a[0] + TOL:
            why.append('late start %.1f' % (st[k] - a[0]))
        if en[k] < a[1] - TOL:
            why.append('early end %.1f' % (a[1] - en[k]))
        p = rev[k - 1] if k > 0 else None
        n = rev[k + 1] if k + 1 < len(rev) else None
        if p and p.get('anchor') and p['heard'] >= 0.8 and st[k] < p['anchor'][1] - TOL:
            why.append('cuts prev %.1f' % (p['anchor'][1] - st[k]))
        if n and n.get('anchor') and n['heard'] >= 0.8 and en[k] > n['anchor'][0] + TOL:
            why.append('covers next %.1f' % (en[k] - n['anchor'][0]))
        if k == 0 and st[0] < a[0] - EARLY:
            why.append('starts %.1f early' % (a[0] - st[0]))
        out.append((not why, ', '.join(why) or 'ok'))
    return out


def main():
    llm = {(x['key'], x['i']): x['llm'].get('matches') for x in json.load(open(f'{EVAL}/text_llm_eval.json'))}
    all_rows, marked_rows = [], []
    for key, o, d in tf.videos():
        rev = o['review']
        gold = [g for g in d['transcript'] if str(g.get('transcript', '')).strip()]
        a = ev.flat(o['transcript'])
        g = ev.flat(gold)
        sm = difflib.SequenceMatcher(None, a[0], g[0], autojunk=False)
        to = {i + k: j + k for i, j, n in sm.get_matching_blocks() for k in range(n)}
        exact = {}
        for i in range(len(rev)):
            k0 = a[2][i]
            last = a[2][i + 1] - 1 if i + 1 < len(a[2]) else len(a[0]) - 1
            if k0 not in to or last not in to or last < k0:
                continue
            gi = g[1][to[k0]]
            gl = g[2][gi + 1] - 1 if gi + 1 < len(g[2]) else len(g[0]) - 1
            if to[k0] == g[2][gi] and to[last] == gl:
                exact[i] = (float(gold[gi]['start']), float(gold[gi]['end']))
        res = {}
        for name in ('base', 'both_1.0'):
            st, en = tf.times(rev, o['duration'], tf.VARIANTS[name])
            res[name] = (judge(rev, st, en), st, en)
        for i, r in enumerate(rev):
            row = {'key': key, 'i': i, 'marked': rm.text_marked(r), 'pheard': r.get('pheard'),
                   'llm': llm.get((key, i)),
                   'base_ok': res['base'][0][i][0], 'base_why': res['base'][0][i][1],
                   'fix_ok': res['both_1.0'][0][i][0], 'fix_why': res['both_1.0'][0][i][1]}
            if i in exact:
                g0, g1 = exact[i]
                row['base_err'] = max(abs(res['base'][1][i] - g0), abs(res['base'][2][i] - g1))
                row['fix_err'] = max(abs(res['both_1.0'][1][i] - g0), abs(res['both_1.0'][2][i] - g1))
            all_rows.append(row)
            if row['marked']:
                marked_rows.append(row)

    def share(rows, field):
        v = [r[field] for r in rows if r[field] is not None]
        return f'{len(v)} rows, time ok {sum(v)} ({100 * sum(v) / max(1, len(v)):.0f}%)'

    print('all rows        base:', share(all_rows, 'base_ok'), '| after repair:', share(all_rows, 'fix_ok'))
    print('text-marked rows base:', share(marked_rows, 'base_ok'), '| after repair:', share(marked_rows, 'fix_ok'))
    for field in ('base_why', 'fix_why'):
        c = collections.Counter(r[field].split(' ')[0] + ' ' + r[field].split(' ')[1] if r[field] != 'ok' else 'ok'
                                for r in marked_rows if r['base_ok' if field == 'base_why' else 'fix_ok'] is False)
        print(f'  marked, not ok ({field[:-4]}):', dict(c))
    print()
    print('text-marked rows by (LLM says words match, time ok after repair):')
    t = collections.Counter((r['llm'], r['fix_ok']) for r in marked_rows)
    for k in sorted(t, key=str):
        print('  ', k, t[k])
    for label, sel in (('LLM matches & time ok (mark can go)', [r for r in marked_rows if r['llm'] and r['fix_ok']]),
                       ('LLM matches & time not ok', [r for r in marked_rows if r['llm'] and r['fix_ok'] is False]),
                       ('LLM not matches & time ok', [r for r in marked_rows if r['llm'] is False and r['fix_ok']])):
        e = np.array([r['fix_err'] for r in sel if 'fix_err' in r])
        b = np.array([r['base_err'] for r in sel if 'base_err' in r])
        if len(e):
            print(f'{label}: {len(sel)} rows, comparable {len(e)}; error vs gold before repair median '
                  f'{np.median(b):.2f}, >1s {100 * (b > 1).mean():.0f}%; after repair median {np.median(e):.2f}, '
                  f'>1s {100 * (e > 1).mean():.0f}%, p90 {np.percentile(e, 90):.2f}')
        else:
            print(f'{label}: {len(sel)} rows')


if __name__ == '__main__':
    main()
