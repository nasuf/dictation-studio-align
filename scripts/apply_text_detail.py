"""Run inside the service container: rewrite the detail of the text marks whose words the LLM confirmed
(plan /tmp/text_plan.json {key: {prev_marks, marks, transcript_sha1, changed}} from build_text_plan.py).
Nothing else changes: the same marks, same start/end/kinds, the transcript, auto_transcript, refined flag and
review_log are not touched. A video is written only when it is private, nobody reviewed it, it is unrefined,
its transcript is the one the confirmation was made on (sha1) and its marks are still prev_marks. Backs up the
touched field first, checks each video after writing. Not logged (no admin did it): save_review_marks(by=None).
Usage: python /tmp/apply_text_detail.py BACKUP_PATH [--dry-run]"""
import hashlib
import json
import sys
import time

from content import repository, transcript_service


def norm(marks):
    return sorted((round(float(m['start']), 3), round(float(m['end']), 3), tuple(m['kinds']), (m.get('detail') or '')[:500])
                  for m in marks)


def sha1_of(transcript):
    return hashlib.sha1(json.dumps(transcript, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


dry = '--dry-run' in sys.argv
backup_path = sys.argv[1]
plan = json.load(open('/tmp/text_plan.json'))
backup, done, skipped, failed = {}, [], [], []
counts = {'marks_rewritten': 0}
for key, d in plan.items():
    ch, vid = key.split(':', 1)
    v = repository.get_video(ch, vid)
    transcript = json.loads(v['transcript']) if v else []
    marks = json.loads(v.get('review_marks') or '[]') if v else []
    why = ('not found' if not v else f"visibility {v.get('visibility')}" if v.get('visibility') != 'private'
           else 'review logged' if v.get('review_log')
           else 'refined' if str(v.get('is_refined')).lower() == 'true'
           else 'transcript changed' if sha1_of(transcript) != d['transcript_sha1']
           else 'marks changed' if norm(marks) != norm(d['prev_marks'])
           else 'plan changes nothing' if norm(marks) == norm(d['marks']) or len(marks) != len(d['marks'])
           else None)
    if why:
        skipped.append([key, why])
        continue
    # only the detail may differ
    for a, b in zip(sorted(marks, key=lambda m: m['start']), sorted(d['marks'], key=lambda m: m['start'])):
        if (round(float(a['start']), 3), round(float(a['end']), 3), a['kinds']) != \
                (round(float(b['start']), 3), round(float(b['end']), 3), b['kinds']):
            skipped.append([key, 'plan changes more than the detail'])
            break
    else:
        counts['marks_rewritten'] += d['changed']
        if dry:
            done.append(key)
            continue
        backup[key] = {'review_marks': v.get('review_marks')}
        json.dump(backup, open(backup_path, 'w'), ensure_ascii=False)
        transcript_service.save_review_marks(ch, vid, d['marks'])
        after = repository.get_video(ch, vid)
        good = (json.loads(after['transcript']) == transcript
                and json.loads(after.get('auto_transcript') or 'null') == json.loads(v.get('auto_transcript') or 'null')
                and after.get('visibility') == 'private' and not after.get('review_log')
                and str(after.get('is_refined')).lower() != 'true'
                and norm(json.loads(after.get('review_marks') or '[]')) == norm(d['marks']))
        (done if good else failed).append(key if good else [key, 'check after write failed'])
print(json.dumps({'dry_run': dry, 'written' if not dry else 'would_write': len(done), **counts,
                  'skipped': skipped, 'failed': failed, 'backup': None if dry else backup_path,
                  'at': time.strftime('%Y-%m-%d %H:%M:%S')}, ensure_ascii=False))
