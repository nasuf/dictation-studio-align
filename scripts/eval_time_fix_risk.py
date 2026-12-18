"""How safe is the time repair (eval_time_fix.both_inside_1.0)? Two questions, measured locally, no API:
1. On the evaluation set, for the rows it changes: which end moves, what happens to the error against the
   hand-refined times, and above all whether it ever opens a row after the hand-refined start or closes it
   before the hand-refined end by more than half a second when it was not already off (that would hide words).
2. On all prod videos (local out_v5): how many rows and videos it would touch, and by how much.
Usage: venv/bin/python -I scripts/eval_time_fix_risk.py [variant]"""
import collections
import difflib
import json
import os
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_time_fix as tf  # noqa: E402
import eval_votes as ev  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align'
name = sys.argv[1] if len(sys.argv) > 1 else 'both_inside_1.0'
rule = tf.VARIANTS[name]


def eval_rows():
    for key, o, d in tf.videos():
        rev = o['review']
        gold = [g for g in d['transcript'] if str(g.get('transcript', '')).strip()]
        a, g = ev.flat(o['transcript']), ev.flat(gold)
        sm = difflib.SequenceMatcher(None, a[0], g[0], autojunk=False)
        to = {i + k: j + k for i, j, n in sm.get_matching_blocks() for k in range(n)}
        st1, en1 = tf.times(rev, o['duration'], tf.base)
        st2, en2 = tf.times(rev, o['duration'], rule)
        for i, r in enumerate(rev):
            if not tf.marked(r):
                continue
            k0 = a[2][i]
            last = a[2][i + 1] - 1 if i + 1 < len(a[2]) else len(a[0]) - 1
            if k0 not in to or last not in to or last < k0:
                continue
            gi = g[1][to[k0]]
            gl = g[2][gi + 1] - 1 if gi + 1 < len(g[2]) else len(g[0]) - 1
            if to[k0] != g[2][gi] or to[last] != gl:
                continue
            yield {'key': key, 'i': i, 's1': st1[i], 'e1': en1[i], 's2': st2[i], 'e2': en2[i],
                   'g0': float(gold[gi]['start']), 'g1': float(gold[gi]['end'])}


def main():
    rows = [x for x in eval_rows() if abs(x['s1'] - x['s2']) > 0.05 or abs(x['e1'] - x['e2']) > 0.05]
    print(f'评估集：规则 {name} 改动的可比句子 {len(rows)} 句')
    c = collections.Counter()
    for x in rows:
        s_moved, e_moved = abs(x['s1'] - x['s2']) > 0.05, abs(x['e1'] - x['e2']) > 0.05
        c['start moved' if s_moved else ''] += s_moved
        c['end moved' if e_moved else ''] += e_moved
        for label, b, f, gold, late in (('start', x['s1'], x['s2'], x['g0'], True), ('end', x['e1'], x['e2'], x['g1'], False)):
            eb, ef = abs(b - gold), abs(f - gold)
            if ef < eb - 0.05:
                c[f'{label} better'] += 1
            elif ef > eb + 0.05:
                c[f'{label} worse'] += 1
            # the window now starts after / ends before the hand-refined time by more than 0.5 s, and wasn't
            if late and f > gold + 0.5 and b <= gold + 0.5:
                c[f'{label}: newly opens >0.5s late'] += 1
            if late and f > gold + 1.0 and b <= gold + 1.0:
                c[f'{label}: newly opens >1.0s late'] += 1
            if not late and f < gold - 0.5 and b >= gold - 0.5:
                c[f'{label}: newly closes >0.5s early'] += 1
            if not late and f < gold - 1.0 and b >= gold - 1.0:
                c[f'{label}: newly closes >1.0s early'] += 1
    for k in sorted(c):
        if k:
            print(f'  {k}: {c[k]}')
    print()
    print('  改动最大的 8 句（起点/终点 改动量，误差 改前->改后）:')
    for x in sorted(rows, key=lambda x: -max(abs(x['s2'] - x['s1']), abs(x['e2'] - x['e1'])))[:8]:
        print(f"    {x['key'].split(':')[1]} {x['i']}: 起点 {x['s1']:.2f}->{x['s2']:.2f} (人工 {x['g0']:.2f}, "
              f"差 {abs(x['s1'] - x['g0']):.2f}->{abs(x['s2'] - x['g0']):.2f}) | 终点 {x['e1']:.2f}->{x['e2']:.2f} "
              f"(人工 {x['g1']:.2f}, 差 {abs(x['e1'] - x['g1']):.2f}->{abs(x['e2'] - x['g1']):.2f})")

    # prod scale
    new_keys = set(json.load(open('/tmp/ds_scripts/v5prod/keys.json')))
    old_keys = set(json.load(open(f'{ROOT}/old/keys_v5.json')))
    state = json.load(open('/tmp/ds_scripts/textprod/text_state.json'))
    tot, shifts = collections.Counter(), []
    for key in sorted(new_keys | old_keys):
        b = 'new' if key in new_keys else 'old'
        path = f'{ROOT}/{b}/batch/out_v5/{key.replace(":", "__")}.json'
        if not os.path.exists(path):
            continue
        o = json.load(open(path))
        rev = o.get('review') or []
        if not rev:
            continue
        bs, be = tf.times(rev, o['duration'], tf.base)
        ns, ne = tf.times(rev, o['duration'], rule)
        tot['videos'] += 1
        tot['rows'] += len(rev)
        ch = [i for i in range(len(rev)) if abs(bs[i] - ns[i]) > 1e-6 or abs(be[i] - ne[i]) > 1e-6]
        tot['rows_changed'] += len(ch)
        tot['videos_changed'] += bool(ch)
        if ch:
            v = state.get(key) or {}
            tot['changed_private'] += v.get('visibility') == 'private'
            tot['changed_not_private'] += v.get('visibility') != 'private'
        for i in ch:
            shifts.append(max(abs(ns[i] - bs[i]), abs(ne[i] - be[i])))
    shifts.sort()
    print()
    print('线上全部视频（本地 out_v5）:', dict(tot))
    if shifts:
        q = lambda p: shifts[min(len(shifts) - 1, int(p * len(shifts)))]
        print(f'  改动量：中位 {q(0.5):.2f} 秒，p90 {q(0.9):.2f} 秒，最大 {shifts[-1]:.2f} 秒；'
              f'超过 2 秒的 {sum(s > 2 for s in shifts)} 句，超过 5 秒的 {sum(s > 5 for s in shifts)} 句')


if __name__ == '__main__':
    main()
