"""Run inside the service container, read-only: the state of the videos in /tmp/v5_keys.json, to the path given."""
import json
import sys

from content import repository

out = {}
for k in json.load(open('/tmp/v5_keys.json')):
    ch, vid = k.split(':', 1)
    v = repository.get_video(ch, vid)
    if not v:
        out[k] = None
        continue
    out[k] = {'transcript': json.loads(v.get('transcript') or '[]'),
              'auto_transcript': json.loads(v.get('auto_transcript') or 'null'),
              'marks': json.loads(v.get('review_marks') or '[]'),
              'review_log': v.get('review_log'), 'is_refined': v.get('is_refined'),
              'refined_at': v.get('refined_at'), 'updated_at': v.get('updated_at'),
              'visibility': v.get('visibility'), 'has_original': bool(v.get('original_transcript'))}
json.dump(out, open(sys.argv[1], 'w'), ensure_ascii=False)
print(len(out), sum(x is None for x in out.values()))
