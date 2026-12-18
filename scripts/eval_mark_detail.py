"""P2-1 (text marks), how the time-judging rule relates to the hand-refined boundary. For the text-marked rows
the LLM confirmed the words of (eval/text_llm_eval.json), under the boundaries of eval_boundary (cur = what v5
has, anchor_1.0 = a marked row's spoken range replaced by its Whisper anchor when the anchor is more than 1 s
inside it):
- sound: the row's window covers the words Whisper heard for it and none of its neighbours' words
- gold error: max(|start - gold start|, |end - gold end|) on rows whose first and last word are one gold row's
- pause: the gold boundary lies inside the same pause as the automatic boundary (the automatic boundary sits
  within 0.3 s of the gold one and no word of either row is between them) => the difference is where in the
  pause the cut falls, which is a convention
Local only, no API. Usage: venv/bin/python -I scripts/eval_mark_detail.py"""
import collections
import difflib
import json
import sys

import numpy as np

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_boundary as eb  # noqa: E402
import eval_text_time as tt  # noqa: E402
import eval_time_fix as tf  # noqa: E402
import eval_votes as ev  # noqa: E402
import review_marks as rm  # noqa: E402

EVAL = tf.EVAL


def times(rev, duration, name):
    if name == 'anchor_1.0':
        return tf.times(rev, duration, tf.VARIANTS['both_1.0'])
    return eb.boundaries(rev, duration, name)


def in_same_pause(a, g, lo, hi):
    """The automatic boundary a and the gold boundary g are both inside the gap lo..hi between the two rows'
    speech (no word of either row between them)."""
    if lo is None or hi is None or lo > hi:
        return False
    return lo - 0.3 <= min(a, g) and max(a, g) <= hi + 0.3


def main():
    llm = {(x['key'], x['i']): x['llm'].get('matches') for x in json.load(open(f'{EVAL}/text_llm_eval.json'))}
    out = []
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
        for name in ('cur', 'anchor_1.0'):
            s, e = times(rev, o['duration'], name)
            js = tt.judge(rev, s, e)
            for i, r in enumerate(rev):
                if not rm.text_marked(r) or i not in exact or llm.get((key, i)) is None:
                    continue
                g0, g1 = exact[i]
                p = rev[i - 1] if i > 0 else None
                n = rev[i + 1] if i + 1 < len(rev) else None
                lo0, hi0 = (p['spokenEnd'], r['spokenStart']) if p else (None, None)
                lo1, hi1 = (r['spokenEnd'], n['spokenStart']) if n else (None, None)
                out.append({'key': key, 'i': i, 'variant': name, 'llm': llm[(key, i)], 'sound': js[i][0],
                            'why': js[i][1], 'ds': abs(s[i] - g0), 'de': abs(e[i] - g1),
                            'pause0': in_same_pause(s[i], g0, lo0, hi0), 'pause1': in_same_pause(e[i], g1, lo1, hi1)})
    for name in ('cur', 'anchor_1.0'):
        print(f'== {name}')
        for lbl, sel in (('LLM says words match', [x for x in out if x['variant'] == name and x['llm']]),
                         ('LLM says words differ', [x for x in out if x['variant'] == name and not x['llm']])):
            so = [x for x in sel if x['sound'] is True]
            ns = [x for x in sel if x['sound'] is False]
            print(f'  {lbl}: {len(sel)} marked rows; boundary sound {len(so)}, not sound {len(ns)}')
            for tag, part in (('sound', so), ('not sound', ns)):
                if not part:
                    continue
                err = np.array([max(x['ds'], x['de']) for x in part])
                conv = sum(x['pause0'] and x['pause1'] for x in part)
                rest = np.array([max(x['ds'], x['de']) for x in part if not (x['pause0'] and x['pause1'])])
                print(f'    {tag:9} {len(part):3} rows: gold err >0.3s {100 * (err > 0.3).mean():4.0f}%  >1s '
                      f'{100 * (err > 1).mean():4.0f}%  median {np.median(err):.2f} | both boundaries differ only by '
                      f'where the cut falls in the pause: {conv}; the rest ({len(rest)}): >1s '
                      f'{100 * (rest > 1).mean() if len(rest) else 0:4.0f}%  median {np.median(rest) if len(rest) else 0:.2f}')
            if ns:
                print('    not sound, why:', dict(collections.Counter(x['why'].split(' ')[0] + ' ' + x['why'].split(' ')[1] for x in ns)))


if __name__ == '__main__':
    main()
