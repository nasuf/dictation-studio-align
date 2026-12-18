"""P2-1 (text marks), judging the time without the hand-refined boundary. Rows are end to end, so a row's time is
one boundary per gap. Where both neighbours were heard by Whisper (anchor, heard >= 0.8) the gap between them is
known: the boundary must lie after the previous row's last word and before the next row's first word (lo..hi).
Where inside a pause it falls is a convention, and the hand-refined transcripts are not consistent about it, so
it is not counted as an error here (eval_text_time.judge: a row is sound when its window covers the words
Whisper heard for it and none of its neighbours' words).
Variants:
  cur             what v5 has
  first           only the first row of a video: don't start more than a second before its first word
  clamp           every boundary moved into lo..hi when it is outside
  clamp_marked    the same, only where a text-marked row is involved
  first_clamp     first + clamp_marked
  anchor_1.0      eval_time_fix.both_1.0: a marked row's spoken range replaced by its anchor when the anchor is
                  more than 1 s inside it
Soundness per row (eval_text_time.judge), and the error against the gold row on rows whose first and last word
are those of one gold row. Per-video halves show whether a variant's better/worse ratio holds.
Local only, no API. Usage: venv/bin/python -I scripts/eval_boundary.py"""
import collections
import difflib
import json
import sys

import numpy as np

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_text_time as tt  # noqa: E402
import eval_time_fix as tf  # noqa: E402
import eval_votes as ev  # noqa: E402
import review_marks as rm  # noqa: E402

HEARD = 0.8
CLAMPS = ('clamp', 'clamp_marked', 'first_clamp')


def usable(r):
    return bool(r.get('anchor')) and r['heard'] >= HEARD


def boundaries(rev, duration, mode):
    """start/end per row."""
    n = len(rev)
    s = [r['spokenStart'] for r in rev]
    e = [r['spokenEnd'] for r in rev]
    start = [max(0.0, s[0] - tf.qa.PAD)] + [min(e[k - 1] + tf.qa.PAD, s[k]) for k in range(1, n)]
    end = start[1:] + [min(duration, e[-1] + tf.qa.PAD)]
    if mode in ('first', 'first_clamp') and usable(rev[0]) and start[0] < rev[0]['anchor'][0] - 1.0:
        # music or a logo before the first word: the first row starts just before it
        start[0] = max(0.0, rev[0]['anchor'][0] - tf.qa.PAD)
    if mode in CLAMPS:
        for k in range(1, n):
            if not (usable(rev[k - 1]) and usable(rev[k])):
                continue
            if mode != 'clamp' and not (rm.text_marked(rev[k - 1]) or rm.text_marked(rev[k])):
                continue
            lo, hi = rev[k - 1]['anchor'][1], rev[k]['anchor'][0]
            if lo > hi:
                continue      # Whisper heard the two rows overlapping: no boundary is safe, leave it
            b = min(max(start[k], lo), hi)
            end[k - 1], start[k] = b, b
    return start, end


def main():
    variants = ['cur', 'first', 'clamp_marked', 'first_clamp', 'clamp', 'anchor_1.0']
    st = {name: {'sound': [], 'msound': [], 'err': [], 'merr': [], 'better': 0, 'worse': 0, 'moved': 0,
                 'halves': {'A': [0, 0, 0], 'B': [0, 0, 0]}} for name in variants}
    kinds = collections.Counter()
    rows = []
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
        marked = [rm.text_marked(r) for r in rev]
        base = None
        for name in variants:
            if name == 'anchor_1.0':
                s, e = tf.times(rev, o['duration'], tf.VARIANTS['both_1.0'])
            else:
                s, e = boundaries(rev, o['duration'], name)
            if base is None:
                base = (s, e)
            js = tt.judge(rev, s, e)
            for i, r in enumerate(rev):
                if js[i][0] is not None:
                    st[name]['sound'].append(js[i][0])
                    if marked[i]:
                        st[name]['msound'].append(js[i][0])
                if i in exact:
                    err = max(abs(s[i] - exact[i][0]), abs(e[i] - exact[i][1]))
                    berr = max(abs(base[0][i] - exact[i][0]), abs(base[1][i] - exact[i][1]))
                    st[name]['err'].append(err)
                    if marked[i]:
                        st[name]['merr'].append(err)
                    if name != 'cur' and abs(err - berr) > 0.05:
                        rows.append((key, name, err < berr))
                if abs(s[i] - base[0][i]) > 0.05:
                    st[name]['moved'] += 1
            if name == 'first_clamp':
                for i, r in enumerate(rev):
                    if marked[i] and js[i][0] is False:
                        kinds[js[i][1].split(' ')[0] + ' ' + js[i][1].split(' ')[1]] += 1
    keys = sorted({r[0] for r in rows})
    halves = {'A': set(keys[0::2]), 'B': set(keys[1::2])}
    for key, name, better in rows:
        h = st[name]['halves']['A' if key in halves['A'] else 'B']
        h[0 if better else 1] += 1
        h[2] += 1
    for name in variants:
        s = st[name]
        so, ms = np.array(s['sound']), np.array(s['msound'])
        e, me = np.array(s['err']), np.array(s['merr'])
        print(f'{name:13} sound rows {100 * so.mean():5.1f}% ({len(so)}) | marked sound {100 * ms.mean():5.1f}% ({len(ms)}) '
              f'| gold err >0.3s {100 * (e > 0.3).mean():5.1f}%  >1s {100 * (e > 1).mean():5.1f}%  median {np.median(e):.2f} '
              f'| marked >1s {100 * (me > 1).mean():5.1f}%  median {np.median(me):.2f} | rows moved {s["moved"]}')
        if name != 'cur':
            a, b = s['halves']['A'], s['halves']['B']
            print(f'{"":13} better/worse: A {a[0]}/{a[1]} of {a[2]}, B {b[0]}/{b[1]} of {b[2]}')
    print('marked rows still unsound after first_clamp:', dict(kinds))


if __name__ == '__main__':
    main()
