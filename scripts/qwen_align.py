"""P2-1 trial: align each evaluation video's auto-refined sentences (eval/out_v4) with Qwen3-ForcedAligner
(mlx-audio, Apache-2.0) instead of MMS_FA, in windows of up to WINDOW seconds whose edges lie between two
sentences' Whisper anchors (Qwen drifts on long audio). Qwen's words are matched back to each sentence's
words by text (it drops lone dashes, so counting would shift). Writes eval/qwen/<key>.json
{sentences: [{spokenStart, spokenEnd} or None], seconds}. Resumable. Local only.
Usage: venv_qwen/bin/python -I -u scripts/qwen_align.py [KEY ... | @KEYS.json]   (default: every refined eval video)"""
import difflib
import json
import os
import re
import sys
import time

import soundfile as sf

ROOT = '/Users/songtao/Projects/dictation-studio-align'
EVAL = f'{ROOT}/eval'
MODEL = f'{ROOT}/models/qwen3-forcedaligner-0.6b-8bit'
OUT, TMP = f'{EVAL}/qwen', '/tmp/qwen_win'
WINDOW, HARD = 50.0, 240.0   # a window closes past WINDOW at the next gap between two anchored sentences
os.makedirs(OUT, exist_ok=True)
os.makedirs(TMP, exist_ok=True)


def norm(w):
    return re.sub(r"[^\w']", '', w.lower())


def windows(review, duration):
    """[(t0, t1, [sentence index])]: cut between sentences k and k+1 only when both have Whisper anchors."""
    out, start, cur = [], 0.0, []
    for k, r in enumerate(review):
        cur.append(k)
        nxt = review[k + 1] if k + 1 < len(review) else None
        if nxt is None:
            break
        a, b = r.get('anchor'), nxt.get('anchor')
        span = (a[1] if a else r['spokenEnd']) - start
        if a and b and (span >= WINDOW or span >= HARD):
            cut = (a[1] + b[0]) / 2
            out.append((start, cut, cur))
            start, cur = cut, []
    out.append((start, duration, cur))
    return out


def main():
    from mlx_audio.stt import load
    model = load(MODEL)
    keys = sys.argv[1:] or [json.loads(l)['key'] for l in open(f'{EVAL}/log_v4.jsonl') if '"ok"' in l]
    if len(keys) == 1 and keys[0].startswith('@'):
        keys = json.load(open(keys[0][1:]))
    for n, key in enumerate(keys, 1):
        path = f"{OUT}/{key.replace(':', '__')}.json"
        if os.path.exists(path):
            continue
        t_start = time.time()
        o = json.load(open(f"{EVAL}/out_v4/{key.replace(':', '__')}.json"))
        review = o['review']
        wave, sr = sf.read(f"{EVAL}/audio/{key.split(':', 1)[1]}.wav")
        result = [None] * len(review)
        for t0, t1, ids in windows(review, o['duration']):
            words, owner = [], []
            for k in ids:
                for w in review[k]['text'].split():
                    if norm(w):
                        words.append(w)
                        owner.append(k)
            if not words:
                continue
            sf.write(f'{TMP}/w.wav', wave[int(t0 * sr):int(t1 * sr)], sr)
            items = list(model.generate(audio=f'{TMP}/w.wav', text=' '.join(words), language='English'))
            sm = difflib.SequenceMatcher(None, [norm(w) for w in words], [norm(i.text) for i in items], autojunk=False)
            at = {a + d: items[b + d] for a, b, m in sm.get_matching_blocks() for d in range(m)}
            for k in ids:
                got = [at[i] for i in range(len(words)) if owner[i] == k and i in at]
                if got:
                    result[k] = {'spokenStart': round(t0 + got[0].start_time, 3), 'spokenEnd': round(t0 + got[-1].end_time, 3),
                                 'matched': round(len(got) / sum(1 for x in owner if x == k), 2)}
        json.dump({'sentences': result, 'seconds': round(time.time() - t_start, 1)}, open(path, 'w'))
        print(n, key, 'sentences', len(review), 'missing', sum(r is None for r in result),
              f'{time.time() - t_start:.0f}s for {o["duration"]:.0f}s', flush=True)
    print('QWEN_DONE', flush=True)


if __name__ == '__main__':
    main()
