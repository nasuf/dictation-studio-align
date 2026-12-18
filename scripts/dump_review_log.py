"""Run inside the service container: every video with a review_log and an auto_transcript, as
{key: {auto_transcript, transcript, review_log}}, for scripts/review_outcomes.py. argv[1]: output path."""
import json
import sys

from content import repository

out = {}
for channel, v in repository.iter_all_videos():
    if v and v.get('review_log') and v.get('auto_transcript'):
        out[f"{channel}:{v['video_id']}"] = {f: json.loads(v[f]) for f in ('auto_transcript', 'transcript', 'review_log')}
json.dump(out, open(sys.argv[1], 'w'), ensure_ascii=False)
print(len(out), 'videos', sum(len(x['review_log']) for x in out.values()), 'marks')
