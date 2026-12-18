"""Run inside the service container: write review marks and mark the clean videos refined (still private).
Reads /tmp/review_marks.json ({key: marks}) and /tmp/refined_clean.json ([key]); backs up the touched fields
first. Only private, unrefined videos are touched. Prints a JSON summary."""
import json
import sys
import time

from content import repository, transcript_service

marks = json.load(open('/tmp/review_marks.json'))
clean = set(json.load(open('/tmp/refined_clean.json')))
backup_path = sys.argv[1]
backup, result = {}, {'marked': 0, 'marks': 0, 'refined': [], 'skipped': []}
for key, ms in marks.items():
    channel, video = key.split(':', 1)
    v = repository.get_video(channel, video)
    if not v:
        result['skipped'].append([key, 'not found']); continue
    if v.get('visibility') != 'private' or str(v.get('is_refined')).lower() == 'true':
        result['skipped'].append([key, f"visibility {v.get('visibility')} refined {v.get('is_refined')}"]); continue
    backup[key] = {f: v.get(f) for f in ('is_refined', 'refined_at', 'review_marks', 'updated_at', 'visibility')}
    if key in clean and not ms:
        transcript_service.mark_refined(channel, video, True)
        result['refined'].append(key)
    elif ms:
        transcript_service.save_review_marks(channel, video, ms)
        result['marked'] += 1
        result['marks'] += len(ms)
    after = repository.get_video(channel, video)
    assert after.get('visibility') == 'private', key
json.dump(backup, open(backup_path, 'w'), ensure_ascii=False)
result['backup'] = backup_path
result['refined_count'] = len(result['refined'])
result['at'] = time.strftime('%Y-%m-%d %H:%M:%S')
print(json.dumps(result, ensure_ascii=False))
