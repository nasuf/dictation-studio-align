import json, collections, sys, os
sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
A = '/Users/songtao/Projects/dictation-studio-align/new'
state = json.load(open('/tmp/ds_scripts/v5prod/state.json'))
v4marks = json.load(open(f'{A}/review_marks.json'))
p1 = json.load(open(f'{A}/p1/settled.json'))
marks5 = json.load(open(f'{A}/review_marks_v5.json'))
clean5 = set(json.load(open(f'{A}/refined_clean_v5.json')))
def norm(ms):
    return sorted((round(float(m['start']), 3), round(float(m['end']), 3), tuple(m['kinds']), (m.get('detail') or '')[:500]) for m in ms)
def mk(m): return (round(float(m['start']), 3), tuple(m['kinds']), (m.get('detail') or '')[:500])
groups = collections.defaultdict(list)
for k, v in state.items():
    o4 = json.load(open(f"{A}/batch/out_v4/{k.replace(':', '__')}.json"))['transcript']
    refined = str(v['is_refined']).lower() == 'true'
    my_refined = k in set(p1['clean'])
    gone = {mk(m) for m in p1['settled'].get(k, [])}
    expect = [m for m in v4marks.get(k, []) if mk(m) not in gone]
    why = []
    if v['visibility'] != 'private': why.append('not private')
    if v['transcript'] != o4: why.append('transcript differs from v4')
    if v['auto_transcript'] != o4: why.append('auto_transcript differs')
    if v['review_log']: why.append('review logged')
    if refined and not my_refined and not (not v4marks.get(k) and k in json.load(open(f'{A}/refined_clean.json'))): why.append('refined by someone')
    if not refined and norm(v['marks']) != norm(expect): why.append('marks differ')
    groups['|'.join(why) or ('safe-refined' if refined else 'safe-unrefined')].append(k)
for g, ks in sorted(groups.items()): print(f'{len(ks):4}  {g}')
json.dump(groups, open('/tmp/ds_scripts/v5prod/groups.json', 'w'))
