"""Detail for eval_time_fix: the rows a variant changes, by half of the videos, and the rows it makes worse.
Usage: venv/bin/python -I scripts/eval_time_fix_detail.py [variant]"""
import difflib
import json
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_time_fix as tf  # noqa: E402
import eval_votes as ev  # noqa: E402

name = sys.argv[1] if len(sys.argv) > 1 else 'both_1.0'
rule = tf.VARIANTS[name]
rows = []
for key, o, d in tf.videos():
    rev = o['review']
    gold = [g for g in d['transcript'] if str(g.get('transcript', '')).strip()]
    a = ev.flat(o['transcript'])
    g = ev.flat(gold)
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
        g0, g1 = float(gold[gi]['start']), float(gold[gi]['end'])
        rows.append({'key': key, 'i': i, 'b': max(abs(st1[i] - g0), abs(en1[i] - g1)),
                     'f': max(abs(st2[i] - g0), abs(en2[i] - g1)), 'an': r['anchor'],
                     'q': [r['spokenStart'], r['spokenEnd']], 'g': [g0, g1],
                     'bs': abs(st1[i] - g0), 'fs': abs(st2[i] - g0), 'be': abs(en1[i] - g1), 'fe': abs(en2[i] - g1),
                     'changed': abs(st1[i] - st2[i]) > 0.05 or abs(en1[i] - en2[i]) > 0.05})

ch = [x for x in rows if x['changed']]
ks = sorted({x['key'] for x in ch})
for h, S in (('A', set(ks[0::2])), ('B', set(ks[1::2]))):
    s = [x for x in ch if x['key'] in S]
    if s:
        print(f'半 {h}: 改动 {len(s)} 句, 变好 {sum(x["f"] < x["b"] - 0.05 for x in s)}, '
              f'变差 {sum(x["f"] > x["b"] + 0.05 for x in s)}, >1s {sum(x["b"] > 1 for x in s)} -> '
              f'{sum(x["f"] > 1 for x in s)}')
print()
print('变差的句子:')
for x in sorted([x for x in ch if x['f'] > x['b'] + 0.05], key=lambda x: x['b'] - x['f'])[:12]:
    print(f"{x['key'].split(':')[1]} {x['i']}: Qwen {x['q'][0]:.2f}-{x['q'][1]:.2f} "
          f"锚点 {x['an'][0]:.2f}-{x['an'][1]:.2f} 人工 {x['g'][0]:.2f}-{x['g'][1]:.2f} | "
          f"起点差 {x['bs']:.2f}->{x['fs']:.2f} 终点差 {x['be']:.2f}->{x['fe']:.2f}")
