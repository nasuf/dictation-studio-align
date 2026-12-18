"""P2-1 (text marks): the final time rule, on the evaluation set's 273 text marks with the LLM's verdict
(eval/text_llm_eval.json). A text mark can go only if both hold:
  words: the LLM heard the row's words in the clip (matches)
  time:  the row's window covers the words Whisper heard for it, takes none of its neighbours' words, and is
         not opened/closed more than DEAD seconds away from them (dead time before the first word or after
         the last one is where the wrong rows hide)
Both are judged from the review rows (Whisper anchor, heard), no gold. Then the gold error (rows whose first
and last word are one gold row's) shows what the rule lets through, with the boundaries of eval_boundary.cur.
Local only, no API. Usage: venv/bin/python -I scripts/eval_text_rule.py [DEAD]"""
import collections
import difflib
import json
import sys

import numpy as np

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_boundary as eb  # noqa: E402
import eval_time_fix as tf  # noqa: E402
import eval_votes as ev  # noqa: E402
import review_marks as rm  # noqa: E402

EVAL = tf.EVAL
TOL = 0.1
DEAD = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0


def time_ok(rev, st, en, i, dead=DEAD):
    """(ok, why) for row i, from Whisper anchors only."""
    r = rev[i]
    a = r.get('anchor')
    if not a or r['heard'] < 0.8:
        return None, 'no anchor'
    why = []
    if st[i] > a[0] + TOL:
        why.append('starts after its first word')
    if en[i] < a[1] - TOL:
        why.append('ends before its last word')
    p = rev[i - 1] if i > 0 else None
    n = rev[i + 1] if i + 1 < len(rev) else None
    if p and eb.usable(p) and st[i] < p['anchor'][1] - TOL:
        why.append('cuts the previous row')
    if n and eb.usable(n) and en[i] > n['anchor'][0] + TOL:
        why.append('covers the next row')
    if a[0] - st[i] > dead + TOL:
        why.append(f'opens {a[0] - st[i]:.1f}s before its first word')
    if en[i] - a[1] > dead + TOL:
        why.append(f'closes {en[i] - a[1]:.1f}s after its last word')
    return not why, ', '.join(why) or 'ok'


def main():
    llm = {(x['key'], x['i']): x['llm'].get('matches') for x in json.load(open(f'{EVAL}/text_llm_eval.json'))}
    rows = []
    for key, o, d in tf.videos():
        rev = o['review']
        gold = [g for g in d['transcript'] if str(g.get('transcript', '')).strip()]
        a = ev.flat(o['transcript'])
        g = ev.flat(gold)
        sm = difflib.SequenceMatcher(None, a[0], g[0], autojunk=False)
        to = {i + k: j + k for i, j, n in sm.get_matching_blocks() for k in range(n)}
        s, e = eb.boundaries(rev, o['duration'], 'cur')
        for i, r in enumerate(rev):
            if not rm.text_marked(r):
                continue
            ok, why = time_ok(rev, s, e, i)
            k0 = a[2][i]
            last = a[2][i + 1] - 1 if i + 1 < len(a[2]) else len(a[0]) - 1
            err = None
            if k0 in to and last in to and last >= k0:
                gi = g[1][to[k0]]
                gl = g[2][gi + 1] - 1 if gi + 1 < len(g[2]) else len(g[0]) - 1
                if to[k0] == g[2][gi] and to[last] == gl:
                    err = max(abs(s[i] - float(gold[gi]['start'])), abs(e[i] - float(gold[gi]['end'])))
            rows.append({'llm': llm.get((key, i)), 'ok': ok, 'why': why, 'err': err, 'truth': None})
    print(f'text marks {len(rows)}, DEAD {DEAD}s')
    t = collections.Counter((r['llm'], r['ok']) for r in rows)
    for k in sorted(t, key=str):
        print(f'  LLM matches={k[0]}, time ok={k[1]}: {t[k]}')
    for lbl, sel in (('both ok (mark can go)', [r for r in rows if r['llm'] and r['ok'] is True]),
                     ('words ok, time not ok', [r for r in rows if r['llm'] and r['ok'] is False]),
                     ('words ok, time unknown', [r for r in rows if r['llm'] and r['ok'] is None]),
                     ('words not ok', [r for r in rows if r['llm'] is False])):
        e = np.array([r['err'] for r in sel if r['err'] is not None])
        if len(e):
            print(f'{lbl:28} {len(sel):3} marks, comparable {len(e):3}: gold err >0.3s {100 * (e > 0.3).mean():4.0f}%  '
                  f'>1s {100 * (e > 1).mean():4.0f}%  median {np.median(e):.2f}')
        else:
            print(f'{lbl:28} {len(sel):3} marks')
    sel = [r for r in rows if r['llm'] and r['ok'] is True]
    if sel:
        e = np.array([r['err'] for r in sel if r['err'] is not None])
        print(f'\nmarks removed by the rule: {len(sel)} of {len(rows)} ({100 * len(sel) / len(rows):.0f}%); '
              f'of the comparable ones, {int((e > 1).sum())} still differ from gold by more than 1 s')
    print('why time not ok:', dict(collections.Counter(r['why'].split(' ')[0] + ' ' + r['why'].split(' ')[1]
                                                       for r in rows if r['ok'] is False)))


if __name__ == '__main__':
    main()
