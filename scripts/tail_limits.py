"""Videos whose last sentences were aligned past where Whisper last heard the captions' words: an audio
end limit for them (batch/end_limits.json), Whisper's last matched word plus 1.5 s."""
import difflib
import glob
import json
import os
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align/new/batch'
limits = {}
for f in sorted(glob.glob(f'{ROOT}/out/*.json')):
    out = json.load(open(f))
    key = out['key']
    vid = key.split(':', 1)[1]
    if not os.path.exists(f'{ROOT}/whisper/{vid}.json'):
        continue
    heard = cc.heard_words(vid)
    toks = [w for r in out['review'] for w in cc.spoken(r['text'])]
    blocks = [b for b in difflib.SequenceMatcher(None, toks, [h['word'] for h in heard], autojunk=False).get_matching_blocks() if b.size]
    if not blocks:
        continue
    last = blocks[-1]
    heard_end = heard[last.b + last.size - 1]['end']
    ours = out['review'][-1]['spokenEnd']
    unmatched = len(toks) - (last.a + last.size)
    if ours - heard_end > 3:
        ok = unmatched <= 12
        print(key, 'ours', ours, 'heard', heard_end, 'unmatched tail words', unmatched, 'LIMIT' if ok else 'SKIP')
        if ok:
            limits[key] = round(heard_end + 1.5, 2)
json.dump(limits, open(f'{ROOT}/end_limits.json', 'w'), indent=1)
print(json.dumps(limits))
