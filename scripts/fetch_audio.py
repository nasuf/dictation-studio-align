"""Download the audio of every video in difficulty/en_keys.json that has none (resumable)."""
import json
import sys
import time

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import batch  # noqa: E402

keys = json.load(open('/tmp/align/difficulty/en_keys.json'))
for n, key in enumerate(keys, 1):
    vid = key.split(':', 1)[1]
    t0 = time.time()
    try:
        batch.download(vid)
        print(n, key, 'ok', f'{time.time() - t0:.0f}s', flush=True)
    except Exception as e:
        print(n, key, 'FAILED', str(e)[:200], flush=True)
    if time.time() - t0 > 3:
        time.sleep(2)
print('FETCH_DONE', flush=True)
