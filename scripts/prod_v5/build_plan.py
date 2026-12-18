import json, re
A = '/Users/songtao/Projects/dictation-studio-align/new'
state = json.load(open('/tmp/ds_scripts/v5prod/state.json'))
groups = json.load(open('/tmp/ds_scripts/v5prod/groups.json'))
marks5 = json.load(open(f'{A}/review_marks_v5.json'))
clean5 = set(json.load(open(f'{A}/refined_clean_v5.json')))
KINDS = {'text', 'missing', 'changed', 'dropped', 'added', 'time', 'speaker'}
plan = {}
problems = []
for k in groups['safe-refined'] + groups['safe-unrefined']:
    v = state[k]
    new = json.load(open(f"{A}/batch/out_v5/{k.replace(':', '__')}.json"))['transcript']
    bad = [i for i in range(len(new)) if new[i]['end'] <= new[i]['start']] + \
          [i for i in range(len(new) - 1) if new[i]['end'] > new[i + 1]['start'] + 1e-6]
    if bad or not new or any(not str(s['transcript']).strip() for s in new): problems.append((k, 'times/empty', bad[:3]))
    ms = marks5[k]
    if any(not set(m['kinds']) <= KINDS or float(m['end']) < float(m['start']) for m in ms): problems.append((k, 'marks'))
    refine = k in clean5
    if refine and ms: problems.append((k, 'refine with marks'))
    plan[k] = {'prev': v['transcript'], 'prev_auto': v['auto_transcript'], 'prev_marks': v['marks'],
               'prev_refined': str(v['is_refined']).lower() == 'true',
               'new': new, 'marks': ms, 'refine': refine}
json.dump(plan, open('/tmp/ds_scripts/v5prod/v5_plan.json', 'w'), ensure_ascii=False)
print('plan', len(plan), 'problems', problems[:5], len(problems))
import collections
c = collections.Counter((p['prev_refined'], p['refine']) for p in plan.values())
print({f'原已精校={a} 新已精校={b}': n for (a, b), n in c.items()}, '新标记', sum(len(p['marks']) for p in plan.values()))
