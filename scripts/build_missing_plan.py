"""Missing marks the LLM judged right to leave out (judge_missing_prod.py: choice 'caption', any confidence:
the evaluation set had 30 / 30 right), local: build the plan that removes them from prod, from the prod state
the judgment was made on (DIR/state.json) and the judgment (DIR/judged.json).
Nothing else changes: no transcript, no other mark, no refined flag, no review_log. A mark is in the plan only
when the prod mark is byte for byte the one judged (start, end, kinds, detail) and the video may be changed
(private, nobody reviewed, not refined). The plan has the shape apply_dropped.py / verify_dropped.py read
({key: {prev_marks, marks, transcript_sha1, auto_transcript, removed, removed_count}}), they don't look at kinds.
Also writes DIR/listen.md, a fixed random sample of the removed marks with links, to check by ear.
Usage: venv/bin/python -I scripts/build_missing_plan.py DIR"""
import collections
import hashlib
import json
import random
import sys

ROOT = '/Users/songtao/Projects/dictation-studio-align'
DIR = sys.argv[1]
OLD_KEYS = set(json.load(open(f'{ROOT}/old/keys_v5.json')))
SAMPLE = 10
SEED = 20261218


def sha1_of(transcript):
    return hashlib.sha1(json.dumps(transcript, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def same(a, b):
    return (round(float(a['start']), 3), round(float(a['end']), 3), a['kinds'], a.get('detail') or '') == \
        (round(float(b['start']), 3), round(float(b['end']), 3), b['kinds'], b.get('detail') or '')


def main():
    state = json.load(open(f'{DIR}/state.json'))
    judged = json.load(open(f'{DIR}/judged.json'))
    plan, skipped, gone_all = {}, collections.Counter(), []
    for key, xs in sorted(judged.items()):
        v = state.get(key)
        gone = [x for x in xs if x['llm'].get('choice') == 'caption']
        if not gone:
            continue
        why = ('not found' if not v else 'not private' if v.get('visibility') != 'private'
               else 'reviewed' if v.get('review_log') else 'refined' if str(v.get('is_refined')).lower() == 'true'
               else None)
        if why:
            skipped[why] += len(gone)
            continue
        prev = v.get('marks') or []
        keep, removed = [], []
        for m in prev:
            hit = m['kinds'] == ['missing'] and any(same(m, x['mark']) for x in gone)
            (removed if hit else keep).append(m)
        if len(removed) != len(gone):
            skipped['judged mark not on prod as judged'] += len(gone) - len(removed)
        if not removed:
            continue
        batch = 'old' if key in OLD_KEYS else 'new'
        o = json.load(open(f"{ROOT}/{batch}/batch/out_v5/{key.replace(':', '__')}.json"))
        plan[key] = {'prev_marks': prev, 'marks': keep, 'transcript_sha1': sha1_of(v['transcript']),
                     'auto_transcript': v.get('auto_transcript'), 'removed': removed, 'removed_count': len(removed),
                     'batch': batch, 'publish': o['quality']['publish']}
        gone_all += [(key, x) for x in gone if any(same(x['mark'], m) for m in removed)]
    json.dump(plan, open(f'{DIR}/plan.json', 'w'), ensure_ascii=False)

    left = collections.Counter(k for p in plan.values() for m in p['marks'] for k in m['kinds'])
    clean = [k for k, p in plan.items() if not p['marks']]
    print(f'videos in plan {len(plan)}, marks removed {sum(p["removed_count"] for p in plan.values())}, '
          f'marks left {sum(len(p["marks"]) for p in plan.values())} {dict(left)}')
    print('skipped:', dict(skipped))
    print(f'videos left with no marks: {len(clean)}, of them passing the quality gate: '
          f'{sum(plan[k]["publish"] for k in clean)}')
    print('removed by type:', dict(collections.Counter(x['llm'].get('type') for _, x in gone_all)))

    sample = sorted(random.Random(SEED).sample(gone_all, min(SAMPLE, len(gone_all))), key=lambda kx: (kx[0], kx[1]['t0']))
    lines = ['# 旧批次 `missing` 标记：大模型判“不补”、计划删除的（抽样）', '',
             f'从计划删除的 {len(gone_all)} 处里随机抽 {len(sample)} 处（随机种子 {SEED}）。每处从标记前 2 秒开始听。'
             '要判断的是：Whisper 听到的这几个词，**不收进**听写稿对不对。每处回“对”或“错”。', '']
    for i, (key, x) in enumerate(sample, 1):
        vid = key.split(':', 1)[1]
        l = x['llm']
        lines += [f"{i}. `{key}` {x['t0']:.1f}s：https://youtu.be/{vid}?t={max(0, int(x['t0']) - 2)}",
                  f"   - Whisper 听到：{x['whisper']}",
                  f"   - 现在这句：{x['here'][:200]}",
                  f"   - 大模型：{l.get('type')}，置信度 {l.get('confidence')}，{l.get('reason')}", '']
    open(f'{DIR}/listen.md', 'w').write('\n'.join(lines))
    print('->', f'{DIR}/plan.json', f'{DIR}/listen.md')


if __name__ == '__main__':
    main()
