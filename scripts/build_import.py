"""From the batch results: the import payload (batch/auto_import.json) and the manual review list
(batch/review.json). Videos in EXCLUDE stay as they are in prod."""
import json
import os

ROOT = '/Users/songtao/Projects/dictation-studio-align/new/batch'
EXCLUDE = {
    'bbc_learning_english:vP3VOKBcloo': 'captions are from another episode (Whisper hears 14% of them)',
    'bbc_ideas:Dn0qDmpgh8M': 'mostly sign language: no voice to align, the caption times are better',
}

log = {}
for line in open(f'{ROOT}/log.jsonl'):
    e = json.loads(line)
    log[e['key']] = e
payload, videos = {}, []
for key, e in sorted(log.items()):
    if e['status'] != 'ok' or key in EXCLUDE:
        continue
    out = json.load(open(f"{ROOT}/out/{key.replace(':', '__')}.json"))
    payload[key] = out['transcript']
    cc = f"{ROOT}/crosscheck/{key.replace(':', '__')}.json"
    cc = json.load(open(cc)) if os.path.exists(cc) else None
    flagged = [{'i': r['i'], 'start': r['start'], 'flags': r['flags'], 'text': r['text']} for r in out['review'] if r['flags']]
    videos.append({'key': key, 'sentences': len(out['review']), 'flagged': len(flagged),
                   'share': round(len(flagged) / len(out['review']), 3), 'flaggedSentences': flagged,
                   'whisper': cc and {'matched': cc['matched'], 'disagree': cc['disagree']}})
videos.sort(key=lambda v: -v['share'])
review = {'skipped': {k: e.get('reason') for k, e in log.items() if e['status'] != 'ok'},
          'excluded': EXCLUDE, 'videos': videos}
json.dump(payload, open(f'{ROOT}/auto_import.json', 'w'), ensure_ascii=False)
json.dump(review, open(f'{ROOT}/review.json', 'w'), ensure_ascii=False, indent=1)
print(json.dumps({'import': len(payload), 'sentences': sum(map(len, payload.values())),
                  'skipped': review['skipped'], 'excluded': list(EXCLUDE),
                  'over30': [v['key'] for v in videos if v['share'] > 0.3]}, ensure_ascii=False, indent=1))
