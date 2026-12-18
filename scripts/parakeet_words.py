"""Parakeet-TDT-0.6B-v3 (MLX, CC-BY-4.0) as the second ASR: what it heard in each video, by word, cached
like Whisper's. Writes new/batch/parakeet/{vid}.json {words: [{word, start, end, conf}], seconds}; conf is
the lowest token confidence in the word. Skips videos already done.
Usage: venv/bin/python -I scripts/parakeet_words.py [KEY ...]   (default: the keys in batch/auto_import.json)"""
import json
import os
import sys
import time

ROOT = '/Users/songtao/Projects/dictation-studio-align/new'
OUT = f'{ROOT}/batch/parakeet'
AUDIO = f'{ROOT}/audio'
MODEL = '/Users/songtao/Projects/dictation-studio-align/models/parakeet-tdt-0.6b-v3'
CHUNK, OVERLAP = 120.0, 15.0


def words_of(tokens):
    """Tokens to words: a token starting with a space starts a word."""
    words = []
    for t in tokens:
        if not words or t.text.startswith(' '):
            words.append({'word': t.text.strip(), 'start': t.start, 'end': t.end, 'conf': t.confidence})
        else:
            w = words[-1]
            w['word'] += t.text
            w['end'] = max(w['end'], t.end)
            w['conf'] = min(w['conf'], t.confidence)
    return [{**w, 'start': round(w['start'], 3), 'end': round(w['end'], 3), 'conf': round(w['conf'], 3)}
            for w in words if w['word']]


_model = None


def words_for(vid, audio=AUDIO, out=OUT):
    """The video's Parakeet words, transcribed now (and cached in out) when not done yet."""
    global _model
    path = f'{out}/{vid}.json'
    if not os.path.exists(path):
        if _model is None:
            from parakeet_mlx import from_pretrained
            _model = from_pretrained(MODEL)
        t0 = time.time()
        result = _model.transcribe(f'{audio}/{vid}.wav', chunk_duration=CHUNK, overlap_duration=OVERLAP)
        os.makedirs(out, exist_ok=True)
        json.dump({'words': words_of(result.tokens), 'seconds': round(time.time() - t0, 1)}, open(path + '.tmp', 'w'),
                  ensure_ascii=False)
        os.replace(path + '.tmp', path)
    return json.load(open(path))['words']


def main():
    from parakeet_mlx import from_pretrained
    keys = sys.argv[1:] or sorted(json.load(open(f'{ROOT}/batch/auto_import.json')))
    os.makedirs(OUT, exist_ok=True)
    model = from_pretrained(MODEL)
    for key in keys:
        vid = key.split(':', 1)[1]
        path = f'{OUT}/{vid}.json'
        if os.path.exists(path):
            continue
        t0 = time.time()
        try:
            result = model.transcribe(f'{AUDIO}/{vid}.wav', chunk_duration=CHUNK, overlap_duration=OVERLAP)
        except Exception as e:
            print(json.dumps({'key': key, 'error': f'{type(e).__name__}: {e}'[:300]}), flush=True)
            continue
        words = words_of(result.tokens)
        json.dump({'words': words, 'seconds': round(time.time() - t0, 1)}, open(path + '.tmp', 'w'),
                  ensure_ascii=False)
        os.replace(path + '.tmp', path)
        print(json.dumps({'key': key, 'words': len(words), 'seconds': round(time.time() - t0, 1)}), flush=True)


if __name__ == '__main__':
    main()
