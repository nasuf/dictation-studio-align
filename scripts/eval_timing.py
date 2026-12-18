"""P2 trial: sentence times from MMS_FA (eval/out_v4) and from Qwen3-ForcedAligner (eval/qwen, qwen_align.py)
against the hand-refined transcript. Both get row times by the same end-to-end rule as batch2.align (PAD),
then each auto row whose words are exactly one hand-refined row's words is compared: start and end off by
more than 0.3 s and 1 s. Also per row, how far apart the two aligners put the spoken range, and how that
goes with being off (P2-2). Prints the tables.
Usage: venv/bin/python -I scripts/eval_timing.py"""
import collections
import difflib
import json
import os
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_votes as ev  # noqa: E402
import review_marks as rm  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'
PAD = 0.15
AGREE = 0.15


def rows_of(spoken, duration):
    """(start, end) per sentence from spoken ranges, end to end as batch2.align does."""
    s = [x[0] for x in spoken]
    e = [x[1] for x in spoken]
    for k in range(1, len(s)):
        if s[k] < e[k - 1]:
            s[k] = e[k - 1]
            e[k] = max(e[k], s[k] + 0.05)
    start = [max(0.0, s[0] - PAD)] + [min(e[k - 1] + PAD, s[k]) for k in range(1, len(s))]
    end = start[1:] + [min(duration, e[-1] + PAD)]
    return list(zip(start, end))


def main():
    dump = json.load(open(f'{EVAL}/refined_dump.json'))
    c = collections.Counter()
    for f in sorted(os.listdir(f'{EVAL}/qwen')):
        key = f[:-5].replace('__', ':', 1)
        o = json.load(open(f'{EVAL}/out_v4/{f}'))
        q = json.load(open(f'{EVAL}/qwen/{f}'))['sentences']
        review = o['review']
        mms = [(r['spokenStart'], r['spokenEnd']) for r in review]
        qw = [(x['spokenStart'], x['spokenEnd']) if x else m for x, m in zip(q, mms)]
        rows = {'mms': rows_of(mms, o['duration']), 'qwen': rows_of(qw, o['duration'])}
        marked = {r['i'] for r in review if 'low score' in r['flags'] and len(r['text'].split()) >= rm.ROW_WORDS
                  and r['meanScore'] < rm.LOW and not rm.on_anchor(r)}
        gold = [g for g in dump[key]['transcript'] if str(g.get('transcript', '')).strip()]
        auto = [{'transcript': r['text']} for r in review]
        a, ar, af = ev.flat(auto)
        g, gr, gf = ev.flat(gold)
        sm = difflib.SequenceMatcher(None, a, g, autojunk=False)
        tg = {i + d: j + d for i, j, n in sm.get_matching_blocks() for d in range(n)}
        for k in range(len(review)):
            s0 = af[k]
            s1 = (af[k + 1] if k + 1 < len(af) else len(a)) - 1
            if s1 < s0 or s0 not in tg or s1 not in tg:
                continue
            g0, g1 = tg[s0], tg[s1]
            r = gr[g0]
            last = (gf[r + 1] - 1) if r + 1 < len(gf) else len(g) - 1
            if gr[g1] != r or gf[r] != g0 or g1 != last:
                continue
            gs, ge = float(gold[r]['start']), float(gold[r]['end'])
            group = 'text-marked' if k in marked else 'unmarked'
            apart = max(abs(mms[k][0] - qw[k][0]), abs(mms[k][1] - qw[k][1]))
            agree = 'agree' if apart <= AGREE else 'differ'
            for name, rs in rows.items():
                off = max(abs(rs[k][0] - gs), abs(rs[k][1] - ge))
                for tol in (0.3, 1.0):
                    c[name, group, tol, off > tol] += 1
                    c[name, agree, tol, off > tol] += 1
            c['rows', group] += 1
            c['rows', agree] += 1
    print('rows compared', c['rows', 'unmarked'] + c['rows', 'text-marked'],
          '(text-marked', c['rows', 'text-marked'], ')', 'aligners agree within', AGREE, 's:', c['rows', 'agree'],
          'differ:', c['rows', 'differ'])
    for group in ('unmarked', 'text-marked', 'agree', 'differ'):
        for name in ('mms', 'qwen'):
            n = c[name, group, 0.3, True] + c[name, group, 0.3, False]
            if n:
                print(f'{group:12} {name:5} rows {n:6}  off >0.3s {100 * c[name, group, 0.3, True] / n:5.1f}%'
                      f'  off >1s {100 * c[name, group, 1.0, True] / n:5.1f}%')


if __name__ == '__main__':
    main()
