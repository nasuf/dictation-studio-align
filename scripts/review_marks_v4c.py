"""Review marks for the editor's To check list, from batch/out_v4 (v4c rules).
Kept only where checking pays off, measured on 223 hand-refined videos and the videos reviewed in prod:
- text: rows of 4+ words fitting the audio badly (score < 0.4): 10% have wrong words, 23% start > 1 s off
  (unflagged rows: 0.3% and 3.8%)
- missing: Whisper heard 2+ words the text lacks, reasonably sure (single words were added by hand 2 of ~30
  times in the reviewed videos)
- changed / dropped: the merge replaced or removed caption words
- added: only long additions (6+ words), where an ad or a made-up passage could slip in
- speaker: a row starting with what looks like an unspoken speaker name
Not marked any more: 'off Whisper' and 'not heard' times (start > 1 s off 4.5% and 7.8%, vs 3.8% unflagged)
and short additions (the reviewed videos kept every one).
Usage: python3 scripts/review_marks.py   writes merge/review_marks_v4c.json and merge/refined_clean_v4c.json"""
import json
import re

ROOT = '/tmp/align'
SPONSOR = re.compile(r"\b(?:thanks? (?:to )?\w+ for (?:sponsoring|supporting)|sponsored by|this (?:video|episode) is "
                     r"(?:sponsored|brought to you)|supporting PBS|promo code|free trial|limited trial|"
                     r"link (?:down )?in the description)", re.I)
SPEAKER = re.compile(r"^((?:[A-Z][A-Za-z'.]*|[A-Z]+ ?\d*)(?: [A-Z][A-Za-z'.0-9]*){0,2}|[A-Z][a-z]+'s [a-z]+):\s")
NOT_NAME = re.compile(r"^(Is|Was|Or|But|For|And|So|Here|There|Then|This|That|What|Why|How|When)\b")
LOW, ROW_WORDS = 0.4, 4
MISSING_WORDS, MISSING_SURE = 2, 0.6
ADDED_WORDS = 6


def q(t, n=160):
    t = ' '.join(t.split())
    return f"“{t[:n]}{'…' if len(t) > n else ''}”"


def marks_of(o):
    marks = []
    for r in o['review']:
        if 'low score' in r['flags'] and len(r['text'].split()) >= ROW_WORDS and r['meanScore'] < LOW:
            marks.append({'start': r['start'], 'end': r['end'], 'kinds': ['text'],
                          'detail': f"Alignment score {r['meanScore']:.2f}: the words may not be what was said, "
                                    "or the times are off (music or noise may cover the voice)."})
        m = SPEAKER.match(r['text'])
        if m and not NOT_NAME.match(m.group(1)):
            marks.append({'start': r['start'], 'end': r['end'], 'kinds': ['text'],
                          'detail': f"Starts with {q(m.group(1) + ':', 40)}, maybe a speaker name that isn't spoken."})
    for m in o['merge']:
        t1 = m['t1'] if m['t1'] is not None else m['t0'] + 1
        span = {'start': m['t0'], 'end': max(t1, m['t0'] + 0.05)}
        if m['side'] == 'whisper' and m['nc'] == 0:
            if len(m['wtext'].split()) >= ADDED_WORDS:
                marks.append({**span, 'kinds': ['added'], 'detail': f"Added from the audio: {q(m['wtext'])}"})
        elif m['side'] == 'whisper':
            marks.append({**span, 'kinds': ['changed'],
                          'detail': f"Captions had {q(m['ctext'])}; changed to what was heard: {q(m['wtext'])}"})
        elif m['side'] == 'drop':
            marks.append({**span, 'kinds': ['dropped'],
                          'detail': f"Removed caption words the audio doesn't have: {q(m['ctext'])}"})
        else:
            for u in m.get('unmatched') or []:
                if len(u['text'].split()) >= MISSING_WORDS and u['conf'] >= MISSING_SURE \
                        and not SPONSOR.search(u['text']):
                    marks.append({'start': u['t0'], 'end': max(u['t1'], u['t0'] + 0.05), 'kinds': ['missing'],
                                  'detail': f"Whisper heard {q(u['text'])} here, not in the text."})
    for x in marks:
        x['start'], x['end'] = round(x['start'], 3), round(x['end'], 3)
    return sorted(marks, key=lambda x: x['start'])


def main():
    keys = sorted(json.load(open(f'{ROOT}/batch/auto_import.json')))
    out, clean = {}, []
    for k in keys:
        o = json.load(open(f"{ROOT}/batch/out_v4/{k.replace(':', '__')}.json"))
        out[k] = marks_of(o)
        if not out[k] and o['quality']['publish']:
            clean.append(k)
    json.dump(out, open(f'{ROOT}/merge/review_marks_v4c.json', 'w'), ensure_ascii=False)
    json.dump(clean, open(f'{ROOT}/merge/refined_clean_v4c.json', 'w'))
    return out, clean


if __name__ == '__main__':
    import collections
    out, clean = main()
    c = collections.Counter(x['kinds'][0] for ms in out.values() for x in ms)
    print(dict(c), 'total', sum(c.values()), 'videos with marks', sum(1 for v in out.values() if v), 'clean', len(clean))
