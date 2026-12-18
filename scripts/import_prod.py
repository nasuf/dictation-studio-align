"""Run inside the service container: write the auto-refined transcripts of private, unrefined videos.
Reads /tmp/auto_import.json ({key: transcript}; with a second argument also
/tmp/auto_import_previous.json, the previous import, and keeps videos edited since); backs up each current transcript first; changes only
transcript and updated_at (the same call the admin editor's save makes), and keeps the transcript in
auto_transcript, to compare the review with later (see transcript_service._log_review). Prints a JSON summary."""
import json
import sys
import time

from content import repository, transcript_service

payload = json.load(open('/tmp/auto_import.json'))
# What the previous import wrote: a video whose transcript differs from it was edited since, and is kept
previous = json.load(open('/tmp/auto_import_previous.json')) if len(sys.argv) > 2 else {}
backup_path = sys.argv[1]
backup: dict = {}
result: dict = {'imported': [], 'skipped': [], 'failed': []}
for key, transcript in payload.items():
    channel, video = key.split(':', 1)
    v = repository.get_video(channel, video)
    if not v:
        result['skipped'].append([key, 'not found'])
    elif v.get('visibility') != 'private':
        result['skipped'].append([key, f"visibility is {v.get('visibility')}"])
    elif str(v.get('is_refined')).lower() == 'true':
        result['skipped'].append([key, 'already marked refined'])
    elif key in previous and json.loads(v.get('transcript') or '[]') != previous[key]:
        result['skipped'].append([key, 'edited since the previous import'])
    else:
        backup[key] = {f: v.get(f) for f in ('transcript', 'original_transcript', 'auto_transcript', 'updated_at',
                                             'visibility')}
        ok, message, _ = transcript_service.update_video_transcript(channel, video, transcript)
        if ok:
            repository.set_video_field(channel, video, 'auto_transcript', json.dumps(transcript))
        after = repository.get_video(channel, video)
        if ok and after.get('visibility') == 'private' and len(json.loads(after['transcript'])) == len(transcript):
            result['imported'].append(key)
        else:
            result['failed'].append([key, message])
    # Written as it goes, so a stop midway still leaves the backup of what changed
    if len(backup) % 20 == 0:
        json.dump(backup, open(backup_path, 'w'), ensure_ascii=False)
json.dump(backup, open(backup_path, 'w'), ensure_ascii=False)
result['backup'] = backup_path
result['at'] = time.strftime('%Y-%m-%d %H:%M:%S')
print(json.dumps(result, ensure_ascii=False))
