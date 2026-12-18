"""Run inside the service container: remove the review marks Parakeet settled (scripts/auto_resolve.py) and
mark refined the videos left with none that passed the quality gate (still private).
Reads /tmp/settled.json {settled: {key: [marks]}, clean: [key]}. Only private, unrefined videos are touched,
and only marks still there as written (start, kinds, detail all the same); a video whose marks no longer
match is skipped. Backs up the touched fields first. Not logged in review_log (no admin did it).
With --dry-run after the backup path, writes nothing and prints what it would do. Prints a JSON summary."""
import json
import sys
import time

from content import repository, transcript_service

plan = json.load(open('/tmp/settled.json'))
clean = set(plan['clean'])
backup_path = sys.argv[1]
# (save_review_marks keeps the first 500 characters of a detail)
same = lambda a, b: a['kinds'] == b['kinds'] and a['detail'][:500] == b['detail'][:500] \
    and abs(a['start'] - b['start']) < 1e-6
dry = len(sys.argv) > 2 and sys.argv[2] == '--dry-run'
backup, result = {}, {'videos': 0, 'removed': 0, 'refined': [], 'skipped': []}
for key, gone in plan['settled'].items():
    channel, video = key.split(':', 1)
    v = repository.get_video(channel, video)
    if not v:
        result['skipped'].append([key, 'not found']); continue
    if v.get('visibility') != 'private' or str(v.get('is_refined')).lower() == 'true':
        result['skipped'].append([key, f"visibility {v.get('visibility')} refined {v.get('is_refined')}"]); continue
    marks = json.loads(v.get('review_marks') or '[]')
    if not all(any(same(g, m) for m in marks) for g in gone):
        result['skipped'].append([key, 'marks changed since']); continue
    left = [m for m in marks if not any(same(g, m) for g in gone)]
    if dry:
        result['videos'] += 1
        result['removed'] += len(marks) - len(left)
        if not left and key in clean:
            result['refined'].append(key)
        continue
    backup[key] = {f: v.get(f) for f in ('is_refined', 'refined_at', 'review_marks', 'updated_at', 'visibility')}
    if not left and key in clean:
        transcript_service.mark_refined(channel, video, True)
        result['refined'].append(key)
    else:
        transcript_service.save_review_marks(channel, video, left)
    result['videos'] += 1
    result['removed'] += len(marks) - len(left)
    after = repository.get_video(channel, video)
    assert after.get('visibility') == 'private', key
    if len(backup) % 20 == 0:
        json.dump(backup, open(backup_path, 'w'), ensure_ascii=False)
json.dump(backup, open(backup_path, 'w'), ensure_ascii=False)
result['backup'] = backup_path
result['refined_count'] = len(result['refined'])
result['at'] = time.strftime('%Y-%m-%d %H:%M:%S')
print(json.dumps(result, ensure_ascii=False))
