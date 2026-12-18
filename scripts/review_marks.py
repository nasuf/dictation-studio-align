"""Review marks for the editor's To check list, from batch/out_v5 (v4d rules; text marks of v5 rows from
qwen_review_marks: Qwen placed the row far from Whisper, or Parakeet and Whisper heard little of it).
Kept only where checking pays off, measured on 223 hand-refined videos and the videos reviewed in prod:
- text: rows of 4+ words fitting the audio badly (score < 0.4): 10% have wrong words, 23% start > 1 s off
  (unflagged rows: 0.3% and 3.8%)
- missing: Whisper heard 2+ words the text lacks, reasonably sure (single words were added by hand 2 of ~30
  times in the reviewed videos). Not where the text has them written another way: a web address
  ("brilliant .org slash minutephysics" for "brilliant.org/minutephysics") or a unit ("degrees Celsius" for
  "37ºC"); those were 13% of the marks and all false
- changed / dropped: the merge replaced or removed caption words
- added: only long additions (6+ words), where an ad or a made-up passage could slip in
- speaker: a row starting with what looks like an unspoken speaker name
Not marked any more: 'off Whisper' and 'not heard' times (start > 1 s off 4.5% and 7.8%, vs 3.8% unflagged)
and short additions (the reviewed videos kept every one).
Usage: venv/bin/python -I scripts/review_marks.py   writes new/review_marks.json and new/refined_clean.json"""
import difflib
import json
import re
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import qwen_review_marks as qr  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align/new'
SPONSOR = re.compile(r"\b(?:thanks? (?:to )?\w+ for (?:sponsoring|supporting)|sponsored by|this (?:video|episode) is "
                     r"(?:sponsored|brought to you)|supporting PBS|promo code|free trial|limited trial|"
                     r"link (?:down )?in the description|"
                     # a web address read out ("helixsleep .com slash ragusea") is an ad's
                     r"\w ?\.(?:com|org|net|tv|io|co|store|news) slash)", re.I)
# How the text writes what is said otherwise
URL = re.compile(r"[\w.@-]+\.(?:com|org|net|tv|io|co|store|news|uk)\b(?:/[\w-]+)?", re.I)
URL_READ = re.compile(r"\b(?:slash|dot|at)\b|\W", re.I)
UNIT_WORDS = {'degree', 'degrees', 'celsius', 'fahrenheit', 'km', 'kilometers', 'kilometres', 'per', 'hour', 'miles',
              'mph', 'kg', 'to'}
UNIT_SIGN = re.compile(r"[°º]|\d ?(?:[CF]|km/h|kph|mph|kg|km)\b")
SPEAKER = re.compile(r"^((?:[A-Z][A-Za-z'.]*|[A-Z]+ ?\d*)(?: [A-Z][A-Za-z'.0-9]*){0,2}|[A-Z][a-z]+'s [a-z]+):\s")
NOT_NAME = re.compile(r"^(Is|Was|Or|But|For|And|So|Here|There|Then|This|That|What|Why|How|When)\b")
LOW, ROW_WORDS = 0.4, 4
# A low-score row is still fine when Whisper heard its words where it was placed (on the hand-refined
# videos this skips 21% of text marks and none of the rows that had a real problem)
HEARD, NEAR_START, NEAR_END, FLOOR = 0.8, 0.3, 0.5, 0.2


def on_anchor(r):
    an = r.get('anchor')
    return bool(an) and r['heard'] >= HEARD and r['meanScore'] >= FLOOR \
        and abs(r['spokenStart'] - an[0]) <= NEAR_START and abs(r['spokenEnd'] - an[1]) <= NEAR_END
MISSING_WORDS, MISSING_SURE = 2, 0.6
ADDED_WORDS = 6


def written_otherwise(u, rows):
    """Whisper's words are in the text, written another way: a web address or a unit."""
    near = ' '.join(r['text'] for r in rows if r['end'] > u['t0'] - 1 and r['start'] < u['t1'] + 1)
    words = re.findall(r"[a-z]+|\d+", u['text'].lower())
    if words and all(w in UNIT_WORDS or w.isdigit() for w in words) and UNIT_SIGN.search(near):
        return True
    said = URL_READ.sub('', u['text'].lower())
    for url in URL.findall(near):
        url = URL_READ.sub('', url.lower())
        sm = difflib.SequenceMatcher(None, said, url, autojunk=False)
        if sum(n for _, _, n in sm.get_matching_blocks()) >= 0.85 * len(url) and len(url) >= 0.6 * len(said):
            return True
    return False


def q(t, n=160):
    t = ' '.join(t.split())
    return f"“{t[:n]}{'…' if len(t) > n else ''}”"


def text_marked(r):
    """v5 rows (Qwen times, meanScore None) use qwen_review_marks' rule; v4 rows MMS's low score."""
    if r.get('meanScore') is None:
        return qr.text_marked(r)
    return 'low score' in r['flags'] and len(r['text'].split()) >= ROW_WORDS and r['meanScore'] < LOW \
        and not on_anchor(r)


def text_detail(r):
    if r.get('meanScore') is not None:
        return (f"Alignment score {r['meanScore']:.2f}: the words may not be what was said, "
                "or the times are off (music or noise may cover the voice).")
    if r['off'] is not None and r['off'] > qr.OFF:
        return (f"Placed {r['off']:.1f} s from where the words were heard: the times may be off, "
                "or the words may not be what was said.")
    return "Little of this was heard here: the words may not be what was said (music or noise may cover the voice)."


def marks_of(o):
    marks = []
    for r in o['review']:
        if text_marked(r):
            marks.append({'start': r['start'], 'end': r['end'], 'kinds': ['text'], 'detail': text_detail(r)})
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
                        and not SPONSOR.search(u['text']) and not written_otherwise(u, o['review']):
                    marks.append({'start': u['t0'], 'end': max(u['t1'], u['t0'] + 0.05), 'kinds': ['missing'],
                                  'detail': f"Whisper heard {q(u['text'])} here, not in the text."})
    for x in marks:
        x['start'], x['end'] = round(x['start'], 3), round(x['end'], 3)
    # The same mark twice over the same time (two rows of one region) is one
    out = []
    for x in sorted(marks, key=lambda x: x['start']):
        if not any(p['kinds'] == x['kinds'] and p['detail'] == x['detail'] and x['start'] <= p['end']
                   and p['start'] <= x['end'] for p in out):
            out.append(x)
    return out


def main():
    keys = sorted(json.load(open(f'{ROOT}/batch/auto_import.json')))
    out, clean = {}, []
    for k in keys:
        o = json.load(open(f"{ROOT}/batch/out_v5/{k.replace(':', '__')}.json"))
        out[k] = marks_of(o)
        if not out[k] and o['quality']['publish']:
            clean.append(k)
    json.dump(out, open(f'{ROOT}/review_marks.json', 'w'), ensure_ascii=False)
    json.dump(clean, open(f'{ROOT}/refined_clean.json', 'w'))
    return out, clean


if __name__ == '__main__':
    import collections
    out, clean = main()
    c = collections.Counter(x['kinds'][0] for ms in out.values() for x in ms)
    print(dict(c), 'total', sum(c.values()), 'videos with marks', sum(1 for v in out.values() if v), 'clean', len(clean))
