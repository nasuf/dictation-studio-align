"""Run inside the service container: switch the new batch to auto-refine v5. Reads /tmp/v5_plan.json
{key: {prev, prev_auto, prev_marks, prev_refined, new, marks, refine}}. A video is written only when it is
private, its transcript and auto_transcript are still prev / prev_auto (what v4 wrote), no review is logged,
its refined flag is still prev_refined and, if unrefined, its review marks are still prev_marks. Then:
transcript (original_transcript is kept) and auto_transcript to new; refined when refine (marks removed),
else unrefined with the new marks (not logged: no admin did it). Backs up the touched fields first and
checks each video after writing. Usage: python /tmp/apply_v5_prod.py BACKUP_PATH [--dry-run]"""
import json
import sys
import time

from content import repository, transcript_service


def norm(marks):
    return sorted((round(float(m['start']), 3), round(float(m['end']), 3), tuple(m['kinds']), (m.get('detail') or '')[:500])
                  for m in marks)


dry = '--dry-run' in sys.argv
backup_path = sys.argv[1]
plan = json.load(open('/tmp/v5_plan.json'))
backup, done, skipped, failed = {}, [], [], []
counts = {'refined_now': 0, 'unrefined_now': 0, 'kept_refined': 0, 'marked': 0, 'marks': 0}
for key, d in plan.items():
    ch, vid = key.split(':', 1)
    v = repository.get_video(ch, vid)
    refined = str((v or {}).get('is_refined')).lower() == 'true'
    why = ('not found' if not v else f"visibility {v.get('visibility')}" if v.get('visibility') != 'private'
           else 'transcript edited' if json.loads(v['transcript']) != d['prev']
           else 'auto_transcript differs' if json.loads(v.get('auto_transcript') or 'null') != d['prev_auto']
           else 'no original_transcript' if not v.get('original_transcript')
           else 'review logged' if v.get('review_log')
           else 'refined flag changed' if refined != d['prev_refined']
           else 'marks changed' if not refined and norm(json.loads(v.get('review_marks') or '[]')) != norm(d['prev_marks'])
           else None)
    if why:
        skipped.append([key, why])
        continue
    if d['refine']:
        counts['kept_refined' if refined else 'refined_now'] += 1
    else:
        counts['unrefined_now'] += refined
        counts['marked'] += bool(d['marks'])
        counts['marks'] += len(d['marks'])
    if dry:
        done.append(key)
        continue
    backup[key] = {f: v.get(f) for f in ('transcript', 'auto_transcript', 'review_marks', 'is_refined', 'refined_at',
                                         'updated_at')}
    json.dump(backup, open(backup_path, 'w'), ensure_ascii=False)
    ok, message, _ = transcript_service.update_video_transcript(ch, vid, d['new'])
    if not ok:
        failed.append([key, message])
        continue
    repository.set_video_field(ch, vid, 'auto_transcript', json.dumps(d['new']))
    if d['refine']:
        if not refined:
            transcript_service.mark_refined(ch, vid, True)
    else:
        if refined:
            transcript_service.mark_refined(ch, vid, False)
        transcript_service.save_review_marks(ch, vid, d['marks'])
    after = repository.get_video(ch, vid)
    after_marks = json.loads(after.get('review_marks') or '[]')
    good = (json.loads(after['transcript']) == d['new'] and json.loads(after.get('auto_transcript') or 'null') == d['new']
            and after.get('visibility') == 'private' and after.get('original_transcript') == v.get('original_transcript')
            and (str(after.get('is_refined')).lower() == 'true') == d['refine'] and not after.get('review_log')
            and norm(after_marks) == norm([] if d['refine'] else d['marks']))
    (done if good else failed).append(key if good else [key, 'check after write failed'])
print(json.dumps({'dry_run': dry, 'written' if not dry else 'would_write': len(done), **counts,
                  'skipped': skipped, 'failed': failed, 'backup': None if dry else backup_path,
                  'at': time.strftime('%Y-%m-%d %H:%M:%S')}, ensure_ascii=False))
