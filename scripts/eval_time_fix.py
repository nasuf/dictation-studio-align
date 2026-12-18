"""P2-1 (text marks): can the times of a text-marked row be repaired from the Whisper anchor, for free? The
anchor (where Whisper heard the row's first and last word) is already in the review rows. Each variant is a rule
that rewrites spokenStart/spokenEnd of some rows; start/end are then rebuilt as in qwen_align_sentences
(rows stay end to end, PAD). Compared with the hand-refined transcript on rows whose first and last word are
those of one gold row: error = max(|start - gold start|, |end - gold end|), over all rows (a row that moves
changes its neighbours' ends too). Local only, no API.
Usage: venv/bin/python -I scripts/eval_time_fix.py [variant ...]"""

import difflib
import json
import os
import sys

import numpy as np

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_votes as ev  # noqa: E402
import qwen_align_sentences as qa  # noqa: E402
import review_marks as rm  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'


def marked(r):
    return rm.text_marked(r) and bool(r.get('anchor')) and r['heard'] >= 0.8


def base(r):
    return r['spokenStart'], r['spokenEnd']


def both(r):
    return (r['anchor'][0], r['anchor'][1]) if marked(r) else base(r)


def start_only(r):
    return (r['anchor'][0], r['spokenEnd']) if marked(r) else base(r)


def end_only(r):
    return (r['spokenStart'], r['anchor'][1]) if marked(r) else base(r)


def start_if_early(t):
    def f(r):
        if marked(r) and r['anchor'][0] > r['spokenStart'] + t:
            return r['anchor'][0], r['spokenEnd']
        return base(r)
    return f


def end_if_late(t):
    def f(r):
        if marked(r) and r['anchor'][1] < r['spokenEnd'] - t:
            return r['spokenStart'], r['anchor'][1]
        return base(r)
    return f


def start_if_early_end_if_late(t):
    def f(r):
        if marked(r):
            s = r['anchor'][0] if r['anchor'][0] > r['spokenStart'] + t else r['spokenStart']
            e = r['anchor'][1] if r['anchor'][1] < r['spokenEnd'] - t else r['spokenEnd']
            return s, e
        return base(r)
    return f


def both_inside(t):
    """both_1.0, but only when the anchor lies inside the row's spoken range (shrinking it). An anchor
    entirely outside (Whisper heard the words elsewhere) would turn the row inside out, as it did on 85 of
    the 766 videos on prod, which the 228 evaluation videos didn't show."""
    def f(r):
        if marked(r) and r['spokenStart'] <= r['anchor'][0] and r['anchor'][1] <= r['spokenEnd']:
            return start_if_early_end_if_late(t)(r)
        return base(r)
    return f


VARIANTS = {'base': base, 'both': both, 'start_only': start_only, 'end_only': end_only,
            'start_if_early_0.5': start_if_early(0.5), 'start_if_early_1.0': start_if_early(1.0),
            'start_if_early_2.0': start_if_early(2.0),
            'end_if_late_0.5': end_if_late(0.5), 'end_if_late_1.0': end_if_late(1.0),
            'both_1.0': start_if_early_end_if_late(1.0),
            'both_inside_1.0': both_inside(1.0), 'both_inside_0.5': both_inside(0.5)}


def times(rev, duration, rule):
    s, e = zip(*(rule(r) for r in rev))
    start = [max(0.0, s[0] - qa.PAD)] + [min(e[k - 1] + qa.PAD, s[k]) for k in range(1, len(s))]
    end = start[1:] + [min(duration, e[-1] + qa.PAD)]
    return start, end


def videos():
    dump = json.load(open(f'{EVAL}/refined_dump.json'))
    for f in sorted(os.listdir(f'{EVAL}/out_v5')):
        key = f[:-5].replace('__', ':', 1)
        if key in dump:
            yield key, json.load(open(f'{EVAL}/out_v5/{f}')), dump[key]


def main():
    names = sys.argv[1:] or ['base', 'both', 'start_only', 'end_only', 'start_if_early_0.5',
                             'start_if_early_1.0', 'start_if_early_2.0', 'end_if_late_0.5', 'end_if_late_1.0',
                             'both_1.0']
    rows = []
    for key, o, d in videos():
        rev = o['review']
        gold = [g for g in d['transcript'] if str(g.get('transcript', '')).strip()]
        a_toks, _, a_first = ev.flat(o["transcript"])
        g_toks, g_row, g_first = ev.flat(gold)
        sm = difflib.SequenceMatcher(None, a_toks, g_toks, autojunk=False)
        to_gold = {i + k: j + k for i, j, n in sm.get_matching_blocks() for k in range(n)}
        comparable = {}
        for i in range(len(rev)):
            k0 = a_first[i]
            last = a_first[i + 1] - 1 if i + 1 < len(a_first) else len(a_toks) - 1
            if k0 not in to_gold or last not in to_gold or last < k0:
                continue
            gi = g_row[to_gold[k0]]
            g_last = g_first[gi + 1] - 1 if gi + 1 < len(g_first) else len(g_toks) - 1
            if to_gold[k0] == g_first[gi] and to_gold[last] == g_last:
                comparable[i] = (float(gold[gi]['start']), float(gold[gi]['end']))
        row = {'key': key, 'marked': [i for i, r in enumerate(rev) if marked(r)], 'err': {}}
        for name in dict.fromkeys(['base'] + names):
            st, en = times(rev, o['duration'], VARIANTS[name])
            row['err'][name] = {i: max(abs(st[i] - g[0]), abs(en[i] - g[1])) for i, g in comparable.items()}
        rows.append(row)
    all_marks = [i for r in rows for i in r['marked']]
    print(f'videos {len(rows)}, text-marked rows with an anchor (Whisper heard >= 80%): {len(all_marks)}')
    if 'base' not in names:
        names = ['base'] + names
    for name in names:
        errs, m_errs, changed, better, worse = [], [], 0, 0, 0
        for r in rows:
            b, v = r['err']['base'], r['err'][name]
            for i, e in v.items():
                errs.append(e)
                if i in r['marked']:
                    m_errs.append(e)
                if abs(e - b[i]) > 0.05:
                    changed += 1
                    if e < b[i]:
                        better += 1
                    else:
                        worse += 1
        a = np.array(errs)
        m = np.array(m_errs)
        print(f'{name:22} all {len(a)} rows: >0.3s {100 * (a > 0.3).mean():5.1f}%  >1s {100 * (a > 1).mean():5.1f}%  '
              f'median {np.median(a):.2f}  p90 {np.percentile(a, 90):.2f} | marked rows: >1s {100 * (m > 1).mean():5.1f}%  '
              f'median {np.median(m):.2f} | changed {changed}: better {better}, worse {worse}')


if __name__ == '__main__':
    main()
