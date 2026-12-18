"""Evaluation set: download the audio of the hand-refined public videos (eval/keys.json) into eval/audio,
the same way new videos are (batch.download). Resumable; waits an hour when YouTube rate-limits.
Usage: venv/bin/python -I scripts/eval_fetch.py [DIR [KEYS.json]] > DIR/fetch.out"""
import json
import os
import sys
import time

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import batch  # noqa: E402

# The set's directory (with keys.json): eval/ by default, old/ for the old batch
EVAL = sys.argv[1] if len(sys.argv) > 1 else '/Users/songtao/Projects/dictation-studio-align/eval'
batch.AUDIO = f'{EVAL}/audio'
keys = json.load(open(sys.argv[2] if len(sys.argv) > 2 else f'{EVAL}/keys.json'))
todo = list(keys)
while todo:
    key = todo.pop(0)
    vid = key.split(':', 1)[1]
    t0 = time.time()
    try:
        batch.download(vid)
        print(len(keys) - len(todo), key, 'ok', f'{time.time() - t0:.0f}s', flush=True)
    except Exception as e:
        print(len(keys) - len(todo), key, 'FAILED', str(e)[:200], flush=True)
        if 'rate-limited' in str(e) or 'Sign in to confirm' in str(e):
            todo.append(key)
            print('rate-limited, waiting an hour', flush=True)
            time.sleep(3600)
    if time.time() - t0 > 3:
        time.sleep(8)
print('FETCH_DONE', flush=True)
