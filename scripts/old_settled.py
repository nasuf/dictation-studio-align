"""Old batch: the review marks still on prod (old/prod_marks.json) that Parakeet settles
(auto_resolve.settled on vote_parakeet.votes_of over old/batch/out_v4 and old/parakeet). A mark counts only
when its vote is found (same kind, same start) and every vote at it is settled. Videos left with no marks
are marked refined only when old/batch/log_v4.jsonl says publish. Writes old/p1/settled.json in the shape
apply_settled_prod.py reads, and prints totals. Local only.
Usage: venv/bin/python -I scripts/old_settled.py"""
import collections
import json
import os
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import auto_resolve as ar  # noqa: E402
import vote_parakeet as vp  # noqa: E402

OLD = '/Users/songtao/Projects/dictation-studio-align/old'


def main():
    prod = json.load(open(f'{OLD}/prod_marks.json'))
    keys = set(json.load(open(f'{OLD}/keys.json')))
    publish = {}
    for line in open(f'{OLD}/batch/log_v4.jsonl'):
        x = json.loads(line)
        if x.get('status') == 'ok':
            publish[x['key']] = x.get('publish')
    settled, count, no_vote, no_asr = {}, collections.Counter(), 0, []
    for key in sorted(keys):
        x = prod[key]
        if x['visibility'] != 'private' or str(x['is_refined']).lower() == 'true':
            continue
        path = f"{OLD}/parakeet/{key.split(':', 1)[1]}.json"
        if not os.path.exists(path):
            no_asr.append(key)
            continue
        o = json.load(open(f"{OLD}/batch/out_v4/{key.replace(':', '__')}.json"))
        votes = vp.votes_of(o, json.load(open(path))['words'])
        gone = []
        for m in x['marks']:
            kind = m['kinds'][0]
            count[kind, 'all'] += 1
            if kind not in ('missing', 'changed', 'added'):
                continue
            hit = [v for v in votes if v['kind'] == kind and abs(v['start'] - m['start']) < 0.01]
            if not hit:
                no_vote += 1
                continue
            if all(ar.settled(v) for v in hit):
                gone.append(m)
                count[kind, 'settled'] += 1
        if gone:
            settled[key] = gone
    clean = [k for k, g in settled.items() if len(g) == len(prod[k]['marks']) and publish.get(k)]
    os.makedirs(f'{OLD}/p1', exist_ok=True)
    json.dump({'settled': settled, 'clean': clean}, open(f'{OLD}/p1/settled.json', 'w'), ensure_ascii=False)
    kinds = sorted({k for k, _ in count})
    print('videos with Parakeet', len(keys) - len(no_asr), 'without yet', len(no_asr), 'marks with no vote', no_vote)
    for k in kinds:
        print(f"{k:8} marks {count[k, 'all']:4}  settled {count[k, 'settled']:4}")
    print('marks', sum(count[k, 'all'] for k in kinds), 'settled', sum(map(len, settled.values())),
          'videos touched', len(settled), 'left with none and publish', len(clean))


if __name__ == '__main__':
    main()
