"""Run inside the service container: apply auto-refine v4c to private videos nobody has touched since it
was last written. Reads /tmp/v4c_plan.json {payload, previous, safe, marks, refine, my_refined, old_marks}.
A video is skipped if its transcript differs from what was last written, its review marks differ from what
was written (someone pressed Checked), or someone else marked it refined. Then: the new transcript, the new
review marks, and refined for the videos with nothing left to check. Backs up the touched fields first."""
import json
import sys
import time

from content import repository, transcript_service

plan = json.load(open('/tmp/v4c_plan.json'))
my_refined = set(plan['my_refined'])
backup_path = sys.argv[1]
backup = {}
result = {'transcripts': 0, 'marked': 0, 'marks': 0, 'refined': 0, 'skipped': []}
for key in plan['safe']:
    channel, video = key.split(':', 1)
    v = repository.get_video(channel, video)
    if not v or v.get('visibility') != 'private':
        result['skipped'].append([key, 'missing or not private']); continue
    refined = str(v.get('is_refined')).lower() == 'true'
    current = json.loads(v.get('transcript') or '[]')
    marks = json.loads(v.get('review_marks') or '[]')
    written = plan['previous'].get(key)
    if refined and key not in my_refined:
        result['skipped'].append([key, 'refined by someone']); continue
    if written is not None and current != written:
        result['skipped'].append([key, 'transcript edited']); continue
    if not refined and marks != plan['old_marks'][key]:
        result['skipped'].append([key, 'marks changed']); continue
    backup[key] = {f: v.get(f) for f in ('transcript', 'is_refined', 'refined_at', 'review_marks', 'updated_at')}
    if key in plan['payload']:
        ok, message, _ = transcript_service.update_video_transcript(channel, video, plan['payload'][key])
        if not ok:
            result['skipped'].append([key, message]); continue
        result['transcripts'] += 1
    if key in plan['refine']:
        if not refined:
            transcript_service.mark_refined(channel, video, True)
            result['refined'] += 1
    else:
        if refined:
            transcript_service.mark_refined(channel, video, False)
        transcript_service.save_review_marks(channel, video, plan['marks'][key])
        result['marked'] += 1
        result['marks'] += len(plan['marks'][key])
    assert repository.get_video(channel, video).get('visibility') == 'private', key
    if len(backup) % 25 == 0:
        json.dump(backup, open(backup_path, 'w'), ensure_ascii=False)
json.dump(backup, open(backup_path, 'w'), ensure_ascii=False)
result['backup'] = backup_path
result['at'] = time.strftime('%Y-%m-%d %H:%M:%S')
print(json.dumps(result, ensure_ascii=False))
