"""The rows the time repair (eval_time_fix.both_inside_1.0) would move by more than 5 seconds on prod, with
links to listen at the old and the new start, and what Parakeet hears in the part it would cut off. To decide
whether the repair is right. Local only, writes /tmp/ds_scripts/time_fix_listen.md.
Usage: venv/bin/python -I scripts/time_fix_listen.py"""
import json
import os
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_time_fix as tf  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align'
OUT = '/tmp/ds_scripts/time_fix_listen.md'
LIMIT = 5.0


def pdir(b, vid):
    for d in (f'{ROOT}/{b}/batch/parakeet', f'{ROOT}/{b}/parakeet'):
        if os.path.exists(f'{d}/{vid}.json'):
            return d
    return None


def main():
    new_keys = set(json.load(open('/tmp/ds_scripts/v5prod/keys.json')))
    old_keys = set(json.load(open(f'{ROOT}/old/keys_v5.json')))
    rows = []
    for key in sorted(new_keys | old_keys):
        b = 'new' if key in new_keys else 'old'
        vid = key.split(':', 1)[1]
        path = f'{ROOT}/{b}/batch/out_v5/{key.replace(":", "__")}.json'
        if not os.path.exists(path):
            continue
        o = json.load(open(path))
        rev = o.get('review') or []
        if not rev:
            continue
        bs, be = tf.times(rev, o['duration'], tf.base)
        ns, ne = tf.times(rev, o['duration'], tf.VARIANTS['both_inside_1.0'])
        pd = pdir(b, vid)
        words = json.load(open(f'{pd}/{vid}.json'))['words'] if pd else []
        for i in range(len(rev)):
            sh = max(abs(ns[i] - bs[i]), abs(ne[i] - be[i]))
            if sh <= LIMIT:
                continue
            cut = ([w['word'] for w in words if w['end'] > bs[i] and w['start'] < ns[i]] if ns[i] > bs[i]
                   else [w['word'] for w in words if w['end'] > ne[i] and w['start'] < be[i]])
            rows.append({'key': key, 'vid': vid, 'i': i, 'sh': sh, 'b0': bs[i], 'b1': be[i],
                         'n0': ns[i], 'n1': ne[i], 'text': rev[i]['text'], 'cut': ' '.join(cut)})
    rows.sort(key=lambda x: -x['sh'])
    lines = ['# 时间修复试听：改动超过 5 秒的句子', '',
             f'共 {len(rows)} 句。每句给两条链接，一条从现在的时间听，一条从修复后的时间听，',
             '要判断的是：修复后的这一句，是不是正好从这段话的开头开始（没有把开头的话藏掉）。', '']
    for k, x in enumerate(rows, 1):
        lines += [
            f"{k}. `{x['key']}` 第 {x['i']} 句，改动 {x['sh']:.1f} 秒",
            f"   - 这一句：{x['text'][:160]}",
            f"   - 现在 {x['b0']:.1f}–{x['b1']:.1f}s：https://youtu.be/{x['vid']}?t={max(0, int(x['b0']))}",
            f"   - 修复后 {x['n0']:.1f}–{x['n1']:.1f}s：https://youtu.be/{x['vid']}?t={max(0, int(x['n0']))}",
            f"   - 被砍掉的那一段里，Parakeet 听到：{x['cut'][:200] if x['cut'] else '（没有词）'}", '']
    open(OUT, 'w').write('\n'.join(lines))
    print(len(rows), 'rows ->', OUT)


if __name__ == '__main__':
    main()
