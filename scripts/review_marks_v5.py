"""New batch, v5: the review marks of batch/out_v5 (review_marks.marks_of), less the ones Parakeet settles
(auto_resolve.settled on vote_parakeet.votes_of, as P1 did on prod), and the videos left with none that
pass the quality gate. Writes new/review_marks_v5.json {key: marks} and new/refined_clean_v5.json [key].
Local only. Usage: venv/bin/python -I scripts/review_marks_v5.py"""
import collections
import json
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import auto_resolve as ar  # noqa: E402
import review_marks as rm  # noqa: E402
import vote_parakeet as vp  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align/new'


def main():
    keys = sorted(json.load(open(f'{ROOT}/batch/auto_import.json')))
    out, clean, count = {}, [], collections.Counter()
    for key in keys:
        o = json.load(open(f"{ROOT}/batch/out_v5/{key.replace(':', '__')}.json"))
        words = json.load(open(f"{ROOT}/batch/parakeet/{key.split(':', 1)[1]}.json"))['words']
        votes = vp.votes_of(o, words)
        keep = []
        for m in rm.marks_of(o):
            kind = m['kinds'][0]
            hit = [v for v in votes if v['kind'] == kind and abs(v['start'] - m['start']) < 0.01]
            if kind in ('missing', 'changed', 'added') and hit and all(ar.settled(v) for v in hit):
                count[kind, 'settled'] += 1
                continue
            keep.append(m)
            count[kind, 'left'] += 1
        out[key] = keep
        if not keep and o['quality']['publish']:
            clean.append(key)
    json.dump(out, open(f'{ROOT}/review_marks_v5.json', 'w'), ensure_ascii=False)
    json.dump(clean, open(f'{ROOT}/refined_clean_v5.json', 'w'))
    for kind in sorted({k for k, _ in count}):
        print(f"{kind:8} left {count[kind, 'left']:4} settled {count[kind, 'settled']:4}")
    print('videos', len(keys), 'with marks', sum(1 for v in out.values() if v), 'clean', len(clean),
          'marks', sum(map(len, out.values())))


if __name__ == '__main__':
    main()
