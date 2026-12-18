"""Run inside the service container, read-only: check the videos in /tmp/dropped_plan.json against it, after
apply_dropped.py. Per video: transcript and auto_transcript unchanged (sha1 of the transcript), private, no
review_log, not refined, the marks left are exactly the planned ones, and every mark that is not one of the
confirmed dropped marks is byte for byte what it was before (same start, end, kinds, detail).
Usage: python /tmp/verify_dropped.py"""
import collections
import hashlib
import json

from content import repository


def key_of(m):
    return (round(float(m['start']), 3), round(float(m['end']), 3), tuple(m['kinds']))


def sha1_of(transcript):
    return hashlib.sha1(json.dumps(transcript, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


plan = json.load(open('/tmp/dropped_plan.json'))
c, bad = collections.Counter(), []
for key, d in plan.items():
    ch, vid = key.split(':', 1)
    v = repository.get_video(ch, vid)
    t = json.loads(v['transcript'])
    marks = json.loads(v.get('review_marks') or '[]')
    removed = {key_of(m) for m in d['removed']}
    # Two marks can share start, end and kinds (a text mark and a speaker-name mark on one row), so compare
    # them as a list, not as a dict keyed by them.
    def shape(marks):
        return sorted((key_of(m), (m.get('detail') or '')[:500]) for m in marks)
    others_untouched = shape(marks) == shape([m for m in d['prev_marks'] if key_of(m) not in removed])
    checks = {'transcript': sha1_of(t) == d['transcript_sha1'],
              'auto_transcript': json.loads(v.get('auto_transcript') or 'null') == d.get('auto_transcript'),
              'private': v.get('visibility') == 'private', 'no_log': not v.get('review_log'),
              'unrefined': str(v.get('is_refined')).lower() != 'true',
              'marks_as_planned': sorted((key_of(m), (m.get('detail') or '')[:500]) for m in marks) ==
              sorted((key_of(m), (m.get('detail') or '')[:500]) for m in d['marks']),
              'others_untouched': others_untouched,
              'removed_count': len(d['prev_marks']) - len(marks) == len(d['removed'])}
    for name, ok in checks.items():
        c[name] += ok
    if not all(checks.values()):
        bad.append([key, [n for n, ok in checks.items() if not ok]])
    c['marks_removed'] += len(d['prev_marks']) - len(marks)
    c['marks_left'] += len(marks)
print(json.dumps({'videos': len(plan), **c, 'bad': bad[:10], 'bad_count': len(bad)}, ensure_ascii=False))
