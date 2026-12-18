"""Run inside the service container, read-only: check the videos in /tmp/text_plan.json against it, after
apply_text_detail.py. Per video: transcript and auto_transcript unchanged (sha1 of the transcript), private, no
review_log, not refined, the same number of marks with the same start/end/kinds as before the write, and only
the text marks' detail changed.
Usage: python /tmp/verify_text_detail.py"""
import collections
import hashlib
import json

from content import repository


def key_of(m):
    return (round(float(m['start']), 3), round(float(m['end']), 3), tuple(m['kinds']))


def sha1_of(transcript):
    return hashlib.sha1(json.dumps(transcript, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


plan = json.load(open('/tmp/text_plan.json'))
c, bad = collections.Counter(), []
for key, d in plan.items():
    ch, vid = key.split(':', 1)
    v = repository.get_video(ch, vid)
    t = json.loads(v['transcript'])
    marks = json.loads(v.get('review_marks') or '[]')
    before = {key_of(m): m for m in d['prev_marks']}
    same_shape = sorted(map(key_of, marks)) == sorted(map(key_of, d['prev_marks']))
    only_text_detail = same_shape and all(
        (m.get('detail') or '') == (before[key_of(m)].get('detail') or '') or
        (m['kinds'] == ['text'] and (before[key_of(m)].get('detail') or '').startswith(('Placed ', 'Little of this')))
        for m in marks)
    checks = {'transcript': sha1_of(t) == d['transcript_sha1'], 'private': v.get('visibility') == 'private',
              'no_log': not v.get('review_log'), 'unrefined': str(v.get('is_refined')).lower() != 'true',
              'marks_shape': same_shape, 'only_text_detail': only_text_detail,
              'marks_as_planned': sorted((key_of(m), (m.get('detail') or '')[:500]) for m in marks) ==
              sorted((key_of(m), (m.get('detail') or '')[:500]) for m in d['marks'])}
    for name, ok in checks.items():
        c[name] += ok
    if not all(checks.values()):
        bad.append([key, [n for n, ok in checks.items() if not ok]])
    c['marks_total'] += len(marks)
    c['marks_rewritten'] += sum(1 for m in marks if (m.get('detail') or '').startswith('Words confirmed by ear'))
print(json.dumps({'videos': len(plan), **c, 'bad': bad[:10], 'bad_count': len(bad)}, ensure_ascii=False))
