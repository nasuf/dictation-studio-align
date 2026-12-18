"""Forced alignment of sentences to audio with MMS (torchaudio), and dictation sentence times from it."""
import re
import statistics

import torch
import torchaudio
from num2words import num2words

SR, HOP = 16000, 320
PAD = 0.15       # a sentence ends this long after its last word, where the next one starts: end to end
MAX_INNER_GAP = 0.4  # a word's letters further apart than this were stretched over a pause: keep the larger part
MAX_WORD, PER_LETTER = 0.6, 0.12  # longest a word may last (seconds, plus per letter)

_bundle = torchaudio.pipelines.MMS_FA
VOCAB = set(_bundle.get_dict())
DEVICE = 'mps' if torch.backends.mps.is_available() else 'cpu'
# The star token absorbs what isn't in the text (music, untranscribed speech) between sentences
_model = _bundle.get_model(with_star=True).to(DEVICE)
STAR = '*'
_tokenizer, _aligner = _bundle.get_tokenizer(), _bundle.get_aligner()


def spell(n):
    if n >= 10 ** 15:
        # Past what num2words can say ("999..."): digit by digit
        return ' '.join(num2words(int(d)) for d in str(n))
    return num2words(n, to='year') if 1100 <= n <= 2099 else num2words(n)


def words_of(text):
    """The words as spoken, in the aligner's alphabet."""
    # Roman numerals in names ("Rover II") are said as numbers
    text = re.sub(r'\bIII\b', ' three ', re.sub(r'\bII\b', ' two ', text))
    text = text.replace('’', "'").replace('‘', "'").lower()
    text = re.sub(r'(?<=\d),(?=\d{3})', '', text).replace('%', ' percent')
    text = re.sub(r'\d+', lambda m: ' ' + spell(int(m.group())) + ' ', text)
    text = re.sub(r"[^a-z']", ' ', text)
    words = [''.join(c for c in w if c in VOCAB).strip("'") for w in text.split()]
    return [w for w in words if w]


def _emissions(wave, chunk_s=20, ctx_s=1):
    """Emission frames for the whole audio, in chunks with context on both sides."""
    n, step, ctx, out = wave.size(1), SR * chunk_s, SR * ctx_s, []
    with torch.inference_mode():
        for s in range(0, n, step):
            a, b = max(0, s - ctx), min(n, s + step + ctx)
            e, _ = _model(wave[:, a:b].to(DEVICE))
            fa = (s - a) // HOP
            out.append(e[0].cpu()[fa:fa + (min(s + step, n) - s) // HOP])
    return torch.cat(out)


def _compact(sp, spf):
    """A word's letters split by a long pause (its first letter put before music, say): the larger part."""
    while len(sp) > 1:
        gaps = [(sp[j + 1].start - sp[j].end) * spf for j in range(len(sp) - 1)]
        j = max(range(len(gaps)), key=gaps.__getitem__)
        if gaps[j] <= MAX_INNER_GAP:
            break
        left, right = sp[:j + 1], sp[j + 1:]
        weight = lambda part: (len(part), sum(t.score for t in part))
        sp = left if weight(left) >= weight(right) else right
    return sp


def align(wav_path, texts, star=True, end_limit=None):
    """{'duration', 'sentences': [{start, end, spokenStart, spokenEnd, score, meanScore, weakWords, rate}]}"""
    wave, sr = torchaudio.load(wav_path)
    assert sr == SR, sr
    if wave.size(0) > 1:
        wave = wave.mean(0, keepdim=True)
    full = wave.size(1) / SR
    if end_limit and end_limit < full:
        # Speech of the text ends here (an outro follows): keep the last sentences out of it
        wave = wave[:, :int(end_limit * SR)]
    duration = wave.size(1) / SR
    gap = [STAR] if star else []
    flat, owner = list(gap), [-1] * len(gap)
    for i, text in enumerate(texts):
        ws = words_of(text)
        if not ws:
            raise ValueError(f'nothing to align in sentence {i}: {text!r}')
        flat += ws + gap
        owner += [i] * len(ws) + [-1] * len(gap)
    em = _emissions(wave)
    spf = duration / em.size(0)
    spans = _aligner(em, _tokenizer(flat))
    per = [[] for _ in texts]
    for w, i, sp in zip(flat, owner, spans):
        if i < 0:
            continue
        sp = _compact(list(sp), spf)
        frames = sum(t.end - t.start for t in sp)
        score = sum(t.score * (t.end - t.start) for t in sp) / frames
        per[i].append((w, sp[0].start * spf, sp[-1].end * spf, score))
    for p in per:
        for j, (w, s, e, sc) in enumerate(p):
            limit = MAX_WORD + PER_LETTER * len(w)
            if e - s > limit:
                # A sentence's first word keeps its end, the others their start
                p[j] = (w, e - limit, e, sc) if j == 0 else (w, s, s + limit, sc)

    n = len(texts)
    starts = [p[0][1] for p in per]
    ends = [p[-1][2] for p in per]
    seg_start = [max(0.0, starts[0] - PAD)] + [min(ends[k - 1] + PAD, starts[k]) for k in range(1, n)]
    seg_end = seg_start[1:] + [min(duration, ends[-1] + PAD)]
    out = []
    for k in range(n):
        scores = [x[3] for x in per[k]]
        out.append({'start': round(seg_start[k], 3), 'end': round(seg_end[k], 3),
                    'spokenStart': round(starts[k], 3), 'spokenEnd': round(ends[k], 3),
                    'score': round(min(scores), 3), 'meanScore': round(statistics.mean(scores), 3),
                    'weakWords': [x[0] for x in per[k] if x[3] < 0.3],
                    'rate': round(len(per[k]) / max(ends[k] - starts[k], 0.01), 2)})
    return {'duration': full, 'sentences': out}
