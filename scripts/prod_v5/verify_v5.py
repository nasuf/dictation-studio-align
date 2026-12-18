"""Run inside the service container, read-only: check the videos in /tmp/v5_plan.json against it."""
import collections
import json

from content import repository


def norm(marks):
    return sorted((round(float(m['start']), 3), round(float(m['end']), 3), tuple(m['kinds']), (m.get('detail') or '')[:500])
                  for m in marks)


plan = json.load(open('/tmp/v5_plan.json'))
c, bad = collections.Counter(), []
for key, d in plan.items():
    ch, vid = key.split(':', 1)
    v = repository.get_video(ch, vid)
    t = json.loads(v['transcript'])
    refined = str(v.get('is_refined')).lower() == 'true'
    marks = json.loads(v.get('review_marks') or '[]')
    checks = {'transcript': t == d['new'], 'auto': json.loads(v.get('auto_transcript') or 'null') == d['new'],
              'private': v.get('visibility') == 'private', 'original': bool(v.get('original_transcript')),
              'refined': refined == d['refine'], 'refined_at': bool(v.get('refined_at')) == refined,
              'marks': norm(marks) == norm([] if d['refine'] else d['marks']), 'no_log': not v.get('review_log'),
              'times': all(s['end'] > s['start'] for s in t) and all(t[i]['end'] <= t[i + 1]['start'] + 1e-6 for i in range(len(t) - 1))}
    for name, ok in checks.items():
        c[name] += ok
    if not all(checks.values()):
        bad.append([key, [n for n, ok in checks.items() if not ok]])
    c['refined_total'] += refined
    c['with_marks'] += bool(marks)
    c['marks_total'] += len(marks)
print(json.dumps({'videos': len(plan), **c, 'bad': bad[:10], 'bad_count': len(bad)}, ensure_ascii=False))
