"""Run inside the service container: the current transcript, review marks and refined flag of the videos in
/tmp/v4c_plan.json, written to the path given."""
import json
import sys

from content import repository

plan = json.load(open('/tmp/v4c_plan.json'))
keys = sorted(set(plan['safe']) | {'be_smart:qdNE4WygyAk', 'ted:ti_i-M3pk5M', 'ted:vVx39Jv6PFM',
                                     'ted:y2yka9lyvMA', 'ted:z7wk53Pt_0E'})
out = {}
for k in keys:
    ch, v = k.split(':', 1)
    x = repository.get_video(ch, v)
    out[k] = {'transcript': json.loads(x['transcript']), 'marks': json.loads(x.get('review_marks') or '[]'),
              'refined': x.get('is_refined'), 'refined_at': x.get('refined_at'), 'updated_at': x.get('updated_at')}
json.dump(out, open(sys.argv[1], 'w'), ensure_ascii=False)
print(len(out))
