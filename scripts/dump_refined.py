"""Run inside the service container (read only): every English video marked refined that still has its
original captions, for the evaluation set. Writes {key: {original_transcript, transcript, auto_transcript,
review_log, visibility, refined_at, updated_at}} to the path given."""
import json
import sys

from content import repository

out = {}
for key in repository.redis_resource_client.scan_iter('video:*'):
    _, cid, vid = key.split(':', 2)
    v = repository.redis_resource_client.hgetall(key)
    if str(v.get('is_refined')).lower() != 'true' or not v.get('original_transcript'):
        continue
    out[f'{cid}:{vid}'] = {
        'original_transcript': json.loads(v['original_transcript']),
        'transcript': json.loads(v.get('transcript') or '[]'),
        'auto_transcript': json.loads(v['auto_transcript']) if v.get('auto_transcript') else None,
        'review_log': json.loads(v.get('review_log') or '[]'),
        **{f: v.get(f) for f in ('visibility', 'refined_at', 'updated_at', 'language', 'created_at')}}
json.dump(out, open(sys.argv[1], 'w'), ensure_ascii=False)
print(len(out))
