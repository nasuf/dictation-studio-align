"""Try Qwen3-ForcedAligner (mlx-audio) on one evaluation video's first minute: the hand-refined text of the
rows in it, aligned to that stretch of audio. Prints the words' times next to the hand-refined row times.
Usage: venv_qwen/bin/python -I scripts/qwen_try.py KEY"""
import json
import sys
import time

import numpy as np
import soundfile as sf

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'
MODEL = '/Users/songtao/Projects/dictation-studio-align/models/qwen3-forcedaligner-0.6b-8bit'
key = sys.argv[1]
vid = key.split(':', 1)[1]
gold = [r for r in json.load(open(f'{EVAL}/refined_dump.json'))[key]['transcript'] if str(r['transcript']).strip()]
rows = [r for r in gold if r['end'] <= 60]
wave, sr = sf.read(f'{EVAL}/audio/{vid}.wav')
clip = wave[:int(rows[-1]['end'] * sr) + sr]
sf.write('/tmp/qwen_try/clip.wav', clip, sr)
from mlx_audio.stt import load
t0 = time.time()
model = load(MODEL)
print('load', round(time.time() - t0, 1), 's')
t0 = time.time()
result = model.generate(audio='/tmp/qwen_try/clip.wav', text=' '.join(r['transcript'] for r in rows), language='English')
print('align', round(time.time() - t0, 1), 's for', round(len(clip) / sr, 1), 's of audio')
items = list(result)
print(len(items), 'items', [(i.text, round(i.start_time, 2), round(i.end_time, 2)) for i in items[:12]])
k = 0
for r in rows:
    n = len(r['transcript'].split())
    got = items[k:k + n]
    k += n
    if got:
        print(f"hand {r['start']:7.2f}-{r['end']:7.2f}  qwen {got[0].start_time:7.2f}-{got[-1].end_time:7.2f}  {r['transcript'][:60]}")
