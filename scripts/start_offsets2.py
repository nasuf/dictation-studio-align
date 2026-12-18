"""Like start_offsets.py, but the refined side uses each sentence's spokenStart (where the aligner put
its first spoken word), since refined sentences start where the previous one ends."""
import json, os, sys
sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402
from start_offsets import offsets  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align/new/batch'
d = json.load(open('/tmp/align/difficulty/start_offsets.json'))
for key in d:
    out = json.load(open(f"{ROOT}/out/{key.replace(':', '__')}.json"))
    spoken = [{'start': r['spokenStart'], 'transcript': r['text']} for r in out['review'] if r.get('spokenStart') is not None]
    d[key]['new_spoken'] = offsets(spoken, cc.heard_words(key.split(':', 1)[1]))
json.dump(d, open('/tmp/align/difficulty/start_offsets.json', 'w'))
print('done', len(d))
