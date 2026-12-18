"""How far each caption line's start is from when its first word is spoken (Whisper's word time),
for the original captions and the auto-refined sentences. Writes difficulty/start_offsets.json."""
import difflib
import json
import os
import statistics as st
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align/new/batch'


def offsets(lines, heard):
    toks, first = [], []
    for item in lines:
        words = cc.spoken(str(item.get('transcript', '')))
        first.append(len(toks) if words else None)
        toks += words
    sm = difflib.SequenceMatcher(None, toks, [h['word'] for h in heard], autojunk=False)
    where = {}
    for a, b, n in sm.get_matching_blocks():
        if n >= 3:
            for k in range(n):
                where[a + k] = b + k
    return [float(item['start']) - heard[where[i]]['start']
            for item, i in zip(lines, first) if i is not None and i in where]



if __name__ == '__main__':
    all_videos = json.load(open(f'{ROOT}/all.json'))
    result = {}
    for f in sorted(os.listdir(f'{ROOT}/out')):
        out = json.load(open(f'{ROOT}/out/{f}'))
        key = out['key']
        vid = key.split(':', 1)[1]
        v = all_videos.get(key)
        if not v or not os.path.exists(f'{ROOT}/whisper/{vid}.json'):
            continue
        heard = cc.heard_words(vid)
        orig = json.loads(v.get('original_transcript') or v.get('transcript') or '[]')
        o, n = offsets(orig, heard), offsets(out['transcript'], heard)
        if len(o) >= 10:
            result[key] = {'orig': o, 'new': n, 'title': v.get('title')}
    json.dump(result, open('/tmp/align/difficulty/start_offsets.json', 'w'))
    print('videos', len(result))
