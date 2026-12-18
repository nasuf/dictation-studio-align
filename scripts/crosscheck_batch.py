"""Cross-check auto-refined videos against Whisper's own word timings, an independent estimate:
per sentence, are its first and last words where Whisper heard them, and how much of it did Whisper hear.
Usage: venv/bin/python -I scripts/crosscheck_batch.py [KEY ...]   (no keys: videos with over 30% flagged)"""
import difflib
import glob
import json
import os
import re
import sys

from num2words import num2words

ROOT = '/Users/songtao/Projects/dictation-studio-align/new/batch'
OUT, WHISPER, RESULT = f'{ROOT}/out', f'{ROOT}/whisper', f'{ROOT}/crosscheck'
AUDIO = '/Users/songtao/Projects/dictation-studio-align/new/audio'
MODEL = 'mlx-community/whisper-large-v3-turbo'
MAX_GAP = 1.0  # a sentence edge further than this from Whisper's is wrong in one of them
# Whisper going wrong on a whole stretch: it stops this long before the captions end, or it repeats one
# segment this many times over this many caption words (seen on 12 of 816 videos). Transcribed again without
# the previous text as a prompt, which is what feeds the loop.
STOPPED, LOOP_RUN, LOOP_WORDS = 30.0, 3, 15
os.makedirs(WHISPER, exist_ok=True)
os.makedirs(RESULT, exist_ok=True)


def norm(w):
    return re.sub(r"[^a-z']", '', w.lower().replace('’', "'")).strip("'")


def spell(n):
    if n >= 10 ** 15:
        # Past what num2words can say ("999..."): digit by digit
        return ' '.join(num2words(int(d)) for d in str(n))
    return num2words(n, to='year') if 1100 <= n <= 2099 else num2words(n)


def spoken(text):
    text = re.sub(r'\bIII\b', ' three ', re.sub(r'\bII\b', ' two ', text))
    text = re.sub(r'(?<=\d),(?=\d{3})', '', text).replace('%', ' percent')
    text = re.sub(r'\d+', lambda m: ' ' + spell(int(m.group())) + ' ', text)
    return [norm(t) for t in re.split(r'[\s\-–—]+', text) if norm(t)]


def heard_words(vid):
    cache = f'{WHISPER}/{vid}.json'
    if not os.path.exists(cache):
        import mlx_whisper
        result = mlx_whisper.transcribe(f'{AUDIO}/{vid}.wav', path_or_hf_repo=MODEL, language='en',
                                        word_timestamps=True)
        json.dump(result, open(cache, 'w'), ensure_ascii=False)
    result = json.load(open(cache))
    merged = []
    for w in (dict(w) for seg in result['segments'] for w in seg.get('words', [])):
        # Whisper splits "90,000" into "90" and ",000"
        if merged and re.fullmatch(r',\d{3}\S*', w['word'].strip()) and re.search(r'\d$', merged[-1]['word'].strip()):
            merged[-1]['word'] = merged[-1]['word'].rstrip() + w['word'].strip()
            merged[-1]['end'] = w['end']
        else:
            merged.append(w)
    return [{'word': t, 'start': w['start'], 'end': w['end']} for w in merged for t in spoken(w['word'])]


def whisper_problems(vid, lines):
    """Where Whisper's cached transcript went wrong against the caption lines ({start, end, transcript})."""
    result = json.load(open(f'{WHISPER}/{vid}.json'))
    segs = [s for s in result['segments'] if s['text'].strip()]
    problems = []
    last = segs[-1]['end'] if segs else 0.0
    if lines and lines[-1]['end'] - last > STOPPED:
        problems.append(f"stopped at {last:.0f}s, the captions go on to {lines[-1]['end']:.0f}s")
    i = 0
    while i < len(segs):
        j = i
        while j + 1 < len(segs) and segs[j + 1]['text'].strip() == segs[i]['text'].strip():
            j += 1
        if j - i + 1 >= LOOP_RUN:
            a, b = segs[i]['start'], segs[j]['end']
            words = sum(len(str(l['transcript']).split()) for l in lines if a <= l['start'] < b)
            if words >= LOOP_WORDS:
                problems.append(f"repeats {segs[i]['text'].strip()[:40]!r} {j - i + 1} times at {a:.0f}-{b:.0f}s "
                                f"over {words} caption words")
        i = j + 1
    return problems


def redo_whisper(vid, lines):
    """Transcribe again without conditioning on the previous text; keep whichever has fewer problems (the
    other is kept as <vid>.first.json). Done once per video. Returns the problems left."""
    cache = f'{WHISPER}/{vid}.json'
    first = json.load(open(cache))
    if first.get('redone'):
        return whisper_problems(vid, lines)
    before = whisper_problems(vid, lines)
    import mlx_whisper
    again = mlx_whisper.transcribe(f'{AUDIO}/{vid}.wav', path_or_hf_repo=MODEL, language='en',
                                   word_timestamps=True, condition_on_previous_text=False)
    os.replace(cache, f'{WHISPER}/{vid}.first.json')
    json.dump(again, open(cache, 'w'), ensure_ascii=False)
    after = whisper_problems(vid, lines)
    keep, other = (again, first) if len(after) < len(before) else (first, again)
    keep['redone'] = True
    json.dump(keep, open(cache, 'w'), ensure_ascii=False)
    json.dump(other, open(f'{WHISPER}/{vid}.first.json', 'w'), ensure_ascii=False)
    return after if keep is again else before


def check(key):
    out = json.load(open(f"{OUT}/{key.replace(':', '__')}.json"))
    heard = heard_words(key.split(':', 1)[1])
    toks, spans = [], []
    for r in out['review']:
        ws = spoken(r['text'])
        spans.append((len(toks), len(toks) + len(ws)))
        toks += ws
    sm = difflib.SequenceMatcher(None, toks, [h['word'] for h in heard], autojunk=False)
    match = {a + k: b + k for a, b, n in sm.get_matching_blocks() for k in range(n)}
    disagree = []
    for r, (a, b) in zip(out['review'], spans):
        got = sum(1 for k in range(a, b) if k in match)
        ratio = got / max(1, b - a)
        ds = r['spokenStart'] - heard[match[a]]['start'] if a in match else None
        de = r['spokenEnd'] - heard[match[b - 1]]['end'] if b - 1 in match else None
        if ratio < 0.5 or (ds is not None and abs(ds) > MAX_GAP) or (de is not None and abs(de) > MAX_GAP):
            disagree.append({'i': r['i'], 'start': r['start'], 'end': r['end'], 'heard': round(ratio, 2),
                             'startGap': None if ds is None else round(ds, 2),
                             'endGap': None if de is None else round(de, 2), 'text': r['text']})
    edits = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != 'equal':
            t = heard[j1]['start'] if j1 < len(heard) else out['duration']
            edits.append({'at': round(t, 2), 'tag': tag, 'text': ' '.join(toks[i1:i2]),
                          'heard': ' '.join(w['word'] for w in heard[j1:j2])})
    res = {'key': key, 'sentences': len(out['review']), 'matched': round(len(match) / max(1, len(toks)), 3),
           'disagree': disagree, 'edits': edits}
    json.dump(res, open(f"{RESULT}/{key.replace(':', '__')}.json", 'w'), ensure_ascii=False, indent=1)
    return res


def flagged_share(path):
    review = json.load(open(path))['review']
    return sum(bool(x['flags']) for x in review) / len(review)


if __name__ == '__main__':
    keys = sys.argv[1:] or sorted(json.load(open(f))['key'] for f in glob.glob(f'{OUT}/*.json') if flagged_share(f) > 0.3)
    print('checking', len(keys), flush=True)
    for key in keys:
        res = check(key)
        print(json.dumps({'key': key, 'sentences': res['sentences'], 'matched': res['matched'],
                          'disagree': len(res['disagree']), 'edits': len(res['edits']),
                          'where': [d['start'] for d in res['disagree']][:12]}), flush=True)
