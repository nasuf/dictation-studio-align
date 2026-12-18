"""merge.decide for the v5 pipeline, where sc/sw are the share of each side's words Parakeet heard
(qwen_merge.score) instead of MMS_FA's fit. Parakeet hears what Whisper hears more often than MMS's score
let through, so Whisper's wording has to be surer here. Set on the 228 evaluation videos (P2):
- a unit the captions already have as a number and sign ("degrees Celsius" by "460°C") is kept as captioned;
- the same words written another way ("gonna"/"going to", "WWII"/"World War II", "sixties"/"60s") too;
- a different wording replaces the captions' only when Whisper was sure (REPLACE_SURE) and Parakeet heard
  clearly more of it than of the caption words (REPLACE_BETTER, CONDENSED_BETTER);
- a long Whisper-only insert (6+ words) needs LONG_SURE: there these were background speech and clips.
Use: merge.decide = qwen_decide.decide"""
import difflib
import re
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import auto_resolve as ar  # noqa: E402
import crosscheck_batch as cc  # noqa: E402
import merge  # noqa: E402

REPLACE_SURE, REPLACE_BETTER = 0.95, 0.6
CONDENSED_SURE, CONDENSED_BETTER = 0.95, 0.4
LONG_WORDS, LONG_SURE = 6, 0.97
ROMAN = {'wwi': ['world', 'war', 'one'], 'wwii': ['world', 'war', 'two']}
UNIT_WORDS = {'degree', 'degrees', 'celsius', 'fahrenheit', 'km', 'kilometers', 'kilometres', 'per', 'hour',
              'miles', 'mile', 'mph', 'kph', 'kg', 'grams', 'gram', 'percent', 'minus', 'plus', 'an', 'a'}


def unit_again(f):
    """The region's Whisper words are only a unit, and the captions nearby have it as a number + sign."""
    words = re.findall(r"[a-z]+|\d+", f['wtext'].lower())
    if not words or not all(w in UNIT_WORDS or w.isdigit() for w in words):
        return False
    return bool(re.search(r"[°º]|\d\s?(?:[CF]|km/h|kph|mph|kg|km)\b", str(f.get('near', ''))))


def flat(text):
    """The spoken letters of a text, contractions and short forms spelled out ("sixties" = "60s")."""
    toks = [t for w in ar.expanded(cc.spoken(text)) for t in ROMAN.get(w, [w])]
    return re.sub(r'ies$', 'ys', ''.join(toks))


def decide(f):
    sc, sw, conf = f['sc'] or 0.0, f['sw'] or 0.0, f['conf']
    if f['lead'] or f['trail'] or (f['nw'] and merge.SPONSOR.search(f['wtext'])
                                   and not merge.SPONSOR.search(f['ctext'])):
        return merge.decide(f)
    if f['nc'] and f['nw']:
        if unit_again(f) or flat(f['ctext']) == flat(f['wtext']):
            return 'caption'
        a, b = merge._letters(f['ctext']), merge._letters(f['wtext'])
        if 0.75 <= len(a) / max(1, len(b)) <= 1.33 and difflib.SequenceMatcher(None, a, b).ratio() >= merge.ALIKE:
            return 'caption'
        if conf >= CONDENSED_SURE and sw >= merge.FITS and sw - sc >= CONDENSED_BETTER and f['nw'] > f['nc'] \
                and not merge._repeats(f['wtext']):
            return 'whisper'
        return 'whisper' if max(f['nc'], f['nw']) >= merge.REPLACE_WORDS and conf >= REPLACE_SURE \
            and sw >= merge.FITS and sw - sc >= REPLACE_BETTER else 'caption'
    if f['nw'] and not f['nc'] and unit_again(f):
        return 'caption'
    side = merge.decide(f)
    if side == 'whisper' and not f['nc'] and f['nw'] >= LONG_WORDS and conf < LONG_SURE:
        return 'caption'
    return side
