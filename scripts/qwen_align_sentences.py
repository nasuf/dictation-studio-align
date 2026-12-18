"""Align a video's sentence texts with Qwen3-ForcedAligner (mlx-audio), the in-pipeline form of
qwen_align.py: align(wave, sr, duration, texts, anchor) -> (per-sentence row dicts like batch2.align's,
indices re-aligned against Whisper anchors). Qwen's items are matched to each sentence's words by text.
The model loads once (lazy), from the verified local path. scores are None: Qwen gives no score, and the
text-mark rule uses the two-aligners difference instead (P2-2)."""
import difflib
import json
import os
import re
import statistics
import sys

import soundfile as sf

MODEL = '/Users/songtao/Projects/dictation-studio-align/models/qwen3-forcedaligner-0.6b-8bit'
TMP = '/tmp/qwen_win'
WINDOW, HARD, PAD = 50.0, 240.0, 0.15
COLLAPSED, COLLAPSED_WORDS = 0.06, 3  # seconds per word under which a 3+-word sentence was squeezed
_model = None


def norm(w):
    return re.sub(r"[^\w']", '', w.lower())


def model():
    global _model
    if _model is None:
        from mlx_audio.stt import load
        _model = load(MODEL)
    return _model


def _windows(texts, anchor, review, duration):
    """[(t0, t1, [sentence index])]: cut between sentences k and k+1 only when both have anchors, past
    WINDOW seconds (or HARD even without both anchors)."""
    out, start, cur = [], 0.0, []
    for k, text in enumerate(texts):
        cur.append(k)
        if k + 1 >= len(texts):
            break
        a, b = anchor[k], anchor[k + 1]
        span = (a[1] if a else review[k]['spokenEnd'] if review else 0) - start
        if a and b and (span >= WINDOW or span >= HARD):
            cut = (a[1] + b[0]) / 2
            out.append((start, cut, cur))
            start, cur = cut, []
    out.append((start, duration, cur))
    return out


def align(wave, sr, duration, texts, anchor):
    """[(per-sentence row: start, end, spokenStart, spokenEnd, meanScore, weakWords)] like batch2.align,
    and indices re-aligned. meanScore is the two-aligners difference isn't available here (MMS isn't
    run), so it's 0.0: the text-mark rule uses qwen_align instead. weakWords: []."""
    m = model()
    os.makedirs(TMP, exist_ok=True)
    per = [None] * len(texts)
    for t0, t1, ids in _windows(texts, anchor, None, duration):
        words, owner = [], []
        for k in ids:
            for w in texts[k].split():
                if norm(w):
                    words.append(w)
                    owner.append(k)
        if not words:
            continue
        sf.write(f'{TMP}/w.wav', wave[int(t0 * sr):int(t1 * sr)], sr)
        items = list(m.generate(audio=f'{TMP}/w.wav', text=' '.join(words), language='English'))
        sm = difflib.SequenceMatcher(None, [norm(w) for w in words], [norm(i.text) for i in items], autojunk=False)
        at = {a + d: items[b + d] for a, b, n in sm.get_matching_blocks() for d in range(n)}
        for k in ids:
            got = [at[i] for i in range(len(words)) if owner[i] == k and i in at]
            if got:
                per[k] = (t0 + got[0].start_time, t0 + got[-1].end_time)
    for k in range(len(texts)):
        if per[k] is None:
            per[k] = (anchor[k] if anchor[k] else (per[k - 1][1], per[k - 1][1] + 1) if k > 0 else (0.0, 1.0))
    # Qwen sometimes squeezes a whole sentence into an instant (all its words at one time, the sentence
    # before stretched over it): take where Whisper heard it, and end the one before by then
    fixed = []
    for k in range(len(texts)):
        n = len(texts[k].split())
        if n >= COLLAPSED_WORDS and per[k][1] - per[k][0] < COLLAPSED * n and anchor[k]:
            per[k] = anchor[k]
            if k > 0 and per[k - 1][1] > anchor[k][0]:
                per[k - 1] = (per[k - 1][0], max(per[k - 1][0] + 0.05, anchor[k][0]))
            fixed.append(k)
    s = [p[0] for p in per]
    e = [p[1] for p in per]
    for k in range(1, len(s)):
        if s[k] < e[k - 1]:
            s[k] = e[k - 1]
            e[k] = max(e[k], s[k] + 0.05)
    start = [max(0.0, s[0] - PAD)] + [min(e[k - 1] + PAD, s[k]) for k in range(1, len(s))]
    end = start[1:] + [min(duration, e[-1] + PAD)]
    out = []
    for k in range(len(texts)):
        out.append({'start': round(start[k], 3), 'end': round(end[k], 3),
                    'spokenStart': round(s[k], 3), 'spokenEnd': round(e[k], 3),
                    'meanScore': None, 'weakWords': []})
    return out, fixed
