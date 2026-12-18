"""Caption text checked against what Whisper heard: the words actually spoken, with the captions'
spelling, names and punctuation wherever the two agree.

Anchors are runs of at least ANCHOR tokens both have. Between two anchors is a region where they
differ, and decide() picks a side, from how well each fits the region's audio (forced alignment
score) and how sure Whisper was. Thresholds from the regions of 225 videos refined by hand
(scripts/merge_features.py):
- spelled alike (names, British spelling, "re-imagining"): the captions
- a different wording the audio clearly supports: Whisper ("whole" in the captions, "entire" said)
- caption words Whisper didn't hear: dropped if they don't fit the audio either (cut from the video,
  sung, sound words), scored over at least the time they'd take to say, since Whisper skips speech
  and stretches its next words over it
- words only Whisper heard: added inside the video when Whisper and the audio are sure and they
  aren't only fillers; before the captions start and after they end (ads, outros, made up over
  music) never
"""
import difflib
import json
import re
import statistics
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402

ANCHOR = 3
ALIKE = 0.7          # letter similarity above which two wordings are one spelled two ways
REPLACE_WORDS = 3    # a different wording replaces the captions' only over at least this many words
SURE, FITS, BETTER = 0.8, 0.8, 0.4  # Whisper's confidence, its fit to the audio, and by how much over the captions'
MISSING = 0.2        # caption words fitting the audio worse than this weren't said
DROP_WORDS = 2       # (a single unheard caption word is kept: Whisper drops small words)
SECONDS_PER_WORD = 0.3
INSERT_SURE = 0.85
REPEAT = 0.4         # (a run of Whisper words with fewer distinct words than this share is made up)
# A sponsor read the captions left out: not the video's content
SPONSOR = re.compile(r"\b(?:thanks? (?:to )?\w+ for (?:sponsoring|supporting)|sponsored by|this (?:video|episode) is "
                     r"(?:sponsored|brought to you)|supporting PBS|promo code|free trial|limited trial|"
                     r"link (?:down )?in the description)", re.I)
# Hesitation sounds: not dictation
FILLERS = {'uh', 'um', 'er', 'erm', 'mm', 'hmm', 'mhm'}
# Discourse phrases ("you know", "I mean"): said and worth dictating, but captions often leave them out.
# Whisper hears them right even where the audio score can't tell (they're short and quick), so they're
# added when Whisper was reasonably sure, on its own or around caption words it agrees with
DISCOURSE = {('you', 'know'), ('i', 'mean'), ('sort', 'of'), ('kind', 'of'), ('i', 'think'), ('you', 'see'),
             ('i', 'guess'), ('or', 'whatever')}
DISCOURSE_WORDS = {w for p in DISCOURSE for w in p} | {'and', 'so', 'but', 'like', 'yeah', 'well', 'just'}
DISCOURSE_SURE = 0.5
SLACK = 0.3  # seconds of audio either side of a region, for Whisper's timing error
END = re.compile(r'[.?!…]["\'”’)\]]*$')
TRAIL = re.compile(r'[.,;:?!…]+(?=["\'”’)\]]*$)')


def whisper_words(vid):
    """Whisper's words: {text, toks, start, end, prob, seg}, and its segments."""
    result = json.load(open(f'{cc.WHISPER}/{vid}.json'))
    words = []
    for si, seg in enumerate(result['segments']):
        for w in seg.get('words', []):
            text = w['word'].strip()
            # Whisper splits "90,000" into "90" and ",000"
            if words and re.fullmatch(r',\d{3}\S*', text) and re.search(r'\d$', words[-1]['text']):
                words[-1]['text'] += text
                words[-1]['end'] = w['end']
                continue
            words.append({'text': text, 'start': w['start'], 'end': w['end'],
                          'prob': w.get('probability', 1.0), 'seg': si})
    for w in words:
        w['toks'] = cc.spoken(w['text'])
    return [w for w in words if w['text']], result['segments']


def caption_words(cleaned):
    """The cleaned caption lines' words: {line, text, toks}. Speaker changes and dashes have no toks."""
    out = []
    for li, text in enumerate(cleaned):
        for w in (text or '').split():
            out.append({'line': li, 'text': w, 'toks': cc.spoken(w)})
    return out


def _flat(words):
    """The words' tokens in one list, and each word's token range."""
    toks, ranges = [], []
    for w in words:
        ranges.append((len(toks), len(toks) + len(w['toks'])))
        toks += w['toks']
    return toks, ranges


def _inside(ranges, t1, t2):
    """Words with tokens wholly in [t1, t2) (a word only partly in a region stays as it is)."""
    return [i for i, (a, b) in enumerate(ranges) if b > a and t1 <= a and b <= t2]


def regions(cap, wh):
    """Where captions and Whisper differ, between anchors: [{c, w, ct, wt, t0, t1, at}]: caption and
    Whisper word indices wholly inside, the token ranges, the anchors' Whisper times around it (t1 None
    at the end), and for a region without caption words the caption word it comes before.
    Also each anchored caption token's Whisper token."""
    ct, cr = _flat(cap)
    wt, wr = _flat(wh)
    sm = difflib.SequenceMatcher(None, ct, wt, autojunk=False)
    blocks = [b for b in sm.get_matching_blocks() if b.size >= ANCHOR]
    link = {a + k: b + k for a, b, n in blocks for k in range(n)}
    wtok_word = [i for i, (a, b) in enumerate(wr) for _ in range(a, b)]
    ctok_word = [i for i, (a, b) in enumerate(cr) for _ in range(a, b)]
    out, pa, pb = [], 0, 0
    for a, b, n in blocks + [difflib.Match(len(ct), len(wt), 0)]:
        if a > pa or b > pb:
            ci, wi = _inside(cr, pa, a), _inside(wr, pb, b)
            if ci or wi:
                t0 = wh[wtok_word[pb - 1]]['end'] if pb > 0 else 0.0
                t1 = wh[wtok_word[b]]['start'] if b < len(wt) else None
                at = ci[0] if ci else (ctok_word[a] if a < len(ct) else len(cap))
                out.append({'c': ci, 'w': wi, 'ct': (pa, a), 'wt': (pb, b), 't0': t0, 't1': t1, 'at': at,
                            'lead': pa == 0 and pb == 0, 'trail': a == len(ct) and b == len(wt)})
        pa, pb = a + n, b + n
    anchored = {ctok_word[k]: wtok_word[v] for k, v in link.items()}
    return out, anchored, {'caption_tokens': len(ct), 'whisper_tokens': len(wt), 'anchored': len(link)}


def emissions(vid):
    """The aligner's emission frames for the video's audio, and seconds per frame (v4 only: MMS_FA)."""
    import aligner
    import torchaudio
    wave, sr = torchaudio.load(f'{cc.AUDIO}/{vid}.wav')
    assert sr == aligner.SR, sr
    if wave.size(0) > 1:
        wave = wave.mean(0, keepdim=True)
    em = aligner._emissions(wave)
    return em, wave.size(1) / aligner.SR / em.size(0)


def confidence(wh, segs, ids):
    """How sure Whisper was of these words: mean word probability, 0 if its segments look made up."""
    if not ids:
        return 0.0
    for si in {wh[i]['seg'] for i in ids}:
        s = segs[si]
        if s.get('compression_ratio', 0) > 2.4 or s.get('no_speech_prob', 0) > 0.6:
            return 0.0
    return statistics.mean(wh[i]['prob'] for i in ids)


def score(em, spf, t0, t1, text):
    """How well this text fits the audio between t0 and t1: mean word score of a forced alignment,
    0 if it can't fit. (v4 only: MMS_FA. v5 sets merge.score = qwen_merge.score)"""
    import aligner
    ws = aligner.words_of(text)
    if not ws:
        return None
    a, b = max(0, int((t0 - SLACK) / spf)), min(em.size(0), int((t1 + SLACK) / spf) + 1)
    flat = [aligner.STAR] + ws + [aligner.STAR]
    tokens = aligner._tokenizer(flat)
    if b - a < sum(len(t) for t in tokens) * 2:
        return 0.0
    try:
        spans = aligner._aligner(em[a:b], tokens)
    except Exception:
        return 0.0
    scores = []
    for sp in spans[1:-1]:
        sp = aligner._compact(list(sp), spf)
        frames = sum(t.end - t.start for t in sp)
        scores.append(sum(t.score * (t.end - t.start) for t in sp) / max(1, frames))
    return statistics.mean(scores)


def _trail(text):
    m = TRAIL.search(text)
    return m.group() if m else ''


def _with_trail(text, punct):
    """The word with punct in place of its trailing punctuation (closing quotes stay)."""
    m = TRAIL.search(text)
    if m:
        return text[:m.start()] + punct + text[m.end():]
    m = re.search(r'["\'”’)\]]*$', text)
    return text[:m.start()] + punct + text[m.start():]


def _case_like(text, model):
    """The word with the first letter's case of model."""
    i = next((k for k, c in enumerate(text) if c.isalpha()), None)
    j = next((c for c in model if c.isalpha()), None)
    if i is None or j is None:
        return text
    return text[:i] + (text[i].upper() if j.isupper() else text[i].lower()) + text[i + 1:]


def _respelled(whisper, caption):
    """Whisper's words, each one spelled alike to a caption word (in order) in the captions' spelling."""
    out, j = [], 0
    for w in whisper:
        for k in range(j, len(caption)):
            a, b = _letters(w), _letters(caption[k])
            # Another spelling of the word, not another form of it ("that's" isn't "that",
            # "elephants" isn't "elephant")
            other_form = a != b and (a.startswith(b) or b.startswith(a) or a.endswith(b) or b.endswith(a))
            if a and b and not other_form and difflib.SequenceMatcher(None, a, b).ratio() >= 0.8:
                text = _with_trail(caption[k], _trail(w))
                out.append(_case_like(text, w))
                j = k + 1
                break
        else:
            out.append(w)
    return out


def merged_lines(cleaned, cap, wh, regions, anchored, take):
    """The cleaned caption lines with each region in take (region index -> True) replaced by Whisper's
    words: what was spoken. Words next to a replaced region take Whisper's punctuation and case there,
    so sentences still end where the speaker ended them. Returns (lines, source per output word)."""
    drop, before, after_end = set(), {}, []
    edges_prev, edges_next = set(), set()
    for k, r in enumerate(regions):
        if not take.get(k):
            continue
        drop.update(r['c'])
        words = _normalize(' '.join(_respelled([wh[i]['text'] for i in r['w']], [cap[i]['text'] for i in r['c']]))).split()
        if r['c']:
            before.setdefault(r['c'][0], []).extend(words)
            first, last = r['c'][0], r['c'][-1]
        else:
            if r['at'] < len(cap):
                before.setdefault(r['at'], []).extend(words)
            else:
                after_end.extend(words)
            first, last = r['at'], r['at'] - 1
        if first - 1 >= 0:
            edges_prev.add(first - 1)
        if last + 1 < len(cap):
            edges_next.add(last + 1)
    # Whisper word index -> caption word (anchored), for the words next to a replaced region
    out_lines = [[] for _ in cleaned]
    source = []
    text_of = {}
    for i, w in enumerate(cap):
        text = w['text']
        if i in edges_prev and i in anchored:
            text = _with_trail(text, _trail(wh[anchored[i]]['text']))
        if i in edges_next and i in anchored:
            text = _case_like(text, wh[anchored[i]]['text'])
        text_of[i] = text
    last = ''
    for i, w in enumerate(cap):
        for t in before.get(i, []):
            # (after a sentence end, an added word starts the next one)
            if (not last or END.search(last)) and t[:1].islower():
                t = t[0].upper() + t[1:]
            out_lines[w['line']].append(t)
            source.append('whisper')
            last = t
        if i not in drop:
            out_lines[w['line']].append(text_of[i])
            source.append('caption')
            last = text_of[i]
    if after_end:
        out_lines.append(after_end)
        source += ['whisper'] * len(after_end)
    lines = [' '.join(ws) for ws in out_lines]
    for li, text in enumerate(cleaned):
        # A credit line stays skipped, and a line emptied by the merge is not a break (an empty line,
        # a sound or a title card, is one)
        if text is None or (text.strip() and not lines[li].strip()):
            lines[li] = None
    return [l for l in lines if l is not None], source


def features(r, cap, wh, segs, em, spf, duration):
    """What decide() looks at for one region."""
    (a1, a2), (b1, b2) = r['ct'], r['wt']
    t1 = r['t1'] if r['t1'] is not None else duration
    ctext = ' '.join(cap[i]['text'] for i in r['c'])
    wtext = ' '.join(wh[i]['text'] for i in r['w'])
    # Caption words alone: give them at least the time they'd take (Whisper may have skipped them)
    tc = max(t1, r['t0'] + SECONDS_PER_WORD * (a2 - a1)) if not wtext else t1
    return {'nc': a2 - a1, 'nw': b2 - b1, 't0': round(r['t0'], 2), 't1': round(t1, 2),
            'lead': r['lead'], 'trail': r['trail'], 'conf': round(confidence(wh, segs, r['w']), 3),
            'sc': score(em, spf, r['t0'], min(duration, tc), ctext) if ctext else None,
            'sw': score(em, spf, r['t0'], t1, wtext) if wtext else None,
            'ctext': ctext, 'wtext': wtext,
            # the captions' words around the region (a unit it hears may already be there, as a sign)
            'near': ' '.join(cap[i]['text'] for i in range(max(0, r['at'] - 12), min(len(cap), r['at'] + 12)))}


def _letters(text):
    return ''.join(c for c in text.lower() if c.isalpha())


def _normalize(text):
    """Fix Whisper's word spacing: "trade -offs" -> "trade-offs", "p .m." -> "p.m.", "U .S." -> "U.S.", "ma 'am" -> "ma'am"."""
    text = re.sub(r'(?<=[A-Za-z0-9]) -(?=[A-Za-z0-9])', '-', text)          # compound words, not "-- " dashes
    text = re.sub(r'(?<=\b[A-Za-z]) (?=\.[A-Za-z]\.)', '', text)               # a.m., p.m., U.S., U.K.
    text = re.sub(r"(?<=[A-Za-z]) '(?=(?:s|m|re|ve|ll|d|t|am|clock)\b)", "'", text)  # split contractions
    return text


def tidy(sentence):
    """A caption "8pm" followed by Whisper's "p.m." (often on the next caption line) is the time said once."""
    return re.sub(r'\b(\d{1,2})([ap])m \2\.m\.', r'\1 \2.m.', sentence, flags=re.I)


def decide(f):
    """'caption', 'whisper' (replace the caption words with Whisper's) or 'drop' (caption words only,
    not said), for a region's features."""
    sc, sw, conf = f['sc'] or 0.0, f['sw'] or 0.0, f['conf']
    if f['lead'] or f['trail']:
        # Before the captions start and after they end, Whisper's words are an ad, an outro or made up
        # over music: never take them, only drop caption words the audio doesn't support
        return 'drop' if f['nc'] >= DROP_WORDS and not f['nw'] and sc < MISSING else 'caption'
    if f['nw'] and SPONSOR.search(f['wtext']) and not SPONSOR.search(f['ctext']):
        return 'caption'
    if f['nc'] and f['nw']:
        a, b = _letters(f['ctext']), _letters(f['wtext'])
        # (only when about as long: "elephant" isn't "of the two elephants")
        if 0.75 <= len(a) / max(1, len(b)) <= 1.33 and difflib.SequenceMatcher(None, a, b).ratio() >= ALIKE:
            return 'caption'
        if conf >= INSERT_SURE and sw >= FITS and f['nw'] > f['nc'] and not _repeats(f['wtext']):
            # Captions condensed from what was said ("I wanna" for "if you want a refresher. But
            # today, I want to"): the caption words still fit the stretched audio, so don't compare
            return 'whisper'
        return 'whisper' if max(f['nc'], f['nw']) >= REPLACE_WORDS and conf >= SURE and sw >= FITS \
            and sw - sc >= BETTER else 'caption'
    if f['nc']:
        return 'drop' if f['nc'] >= DROP_WORDS and sc < MISSING else 'caption'
    if conf >= DISCOURSE_SURE and discourse(f['wtext'].split()):
        return 'whisper'
    words = [w.strip('.,;:?!"“”').lower() for w in f['wtext'].split()]
    if conf >= INSERT_SURE and sw >= FITS and not all(w in FILLERS for w in words) \
            and not _repeats(f['wtext']):
        return 'whisper'
    return 'caption'


def _repeats(text):
    words = [w.strip('.,;:?!"“”').lower() for w in text.split()]
    return len(words) >= 6 and len(set(words)) / len(words) < REPEAT


MOVE_WINDOW = 15.0  # seconds: caption words said elsewhere nearby were only moved


def resolve_moves(regions, sides, cap, wh):
    """Captions that put words in another order than they were said: a kept caption-only region whose
    words are mostly in a nearby region taken from Whisper is the same speech twice. Drop the caption
    copy; Whisper's is where it was said. sides: region index -> side, changed in place."""
    taken = [(r, [t for i in r['w'] for t in wh[i]['toks']]) for k, r in enumerate(regions) if sides[k] == 'whisper']
    for k, r in enumerate(regions):
        if sides[k] != 'caption' or r['w'] or len(r['c']) < 3:
            continue
        toks = [t for i in r['c'] for t in cap[i]['toks']]
        for w, wtoks in taken:
            if abs(w['t0'] - r['t0']) > MOVE_WINDOW:
                continue
            sm = difflib.SequenceMatcher(None, toks, wtoks, autojunk=False)
            if sum(b.size for b in sm.get_matching_blocks()) >= 0.8 * len(toks):
                sides[k] = 'drop'
                break
    return sides


def discourse(texts):
    """A short run of words that is a discourse phrase ("you know", "and I mean", "sort of")."""
    words = [_letters(t) for t in texts]
    if not words or len(words) > 6 or any(w not in DISCOURSE_WORDS for w in words):
        return False
    return any(tuple(words[i:i + 2]) in DISCOURSE for i in range(len(words) - 1))


def inside_inserts(r, cap, wh, segs):
    """For a region kept as captioned: runs of Whisper words with no caption counterpart, found by lining
    up the two sides' words. Returns (discourse phrases as regions of their own to add, the caption words
    matching Whisper's {cap word: wh word}, the other runs [wh word ids])."""
    a = [_letters(cap[i]['text']) for i in r['c']]
    b = [_letters(wh[i]['text']) for i in r['w']]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    subs, link, others = [], {}, []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal':
            link.update({r['c'][i1 + d]: r['w'][j1 + d] for d in range(i2 - i1)})
        elif tag == 'insert':
            ids = r['w'][j1:j2]
            if discourse([wh[i]['text'] for i in ids]) and confidence(wh, segs, ids) >= DISCOURSE_SURE:
                at = r['c'][i1] if i1 < len(r['c']) else r['c'][-1] + 1
                subs.append({'c': [], 'w': ids, 'at': at, 't0': wh[ids[0]]['start'], 't1': wh[ids[-1]]['end'],
                             'lead': False, 'trail': False})
            else:
                others.append(ids)
        elif tag == 'replace' and j2 - j1 > i2 - i1 + 1:
            # Whisper has clearly more here: kept for review
            others.append(r['w'][j1:j2])
    return subs, link, others
