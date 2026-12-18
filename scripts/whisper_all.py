"""Whisper word timings for every video in the import payload (cached in batch/whisper)."""
import json
import sys
import time

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402

keys = list(json.load(open('/tmp/align/batch/auto_import.json')))
first = json.load(open('/tmp/align/batch/whisper_first.json'))
keys = first + [k for k in keys if k not in first]
for n, key in enumerate(keys, 1):
    t0 = time.time()
    try:
        cc.heard_words(key.split(':', 1)[1])
        print(n, key, f'{time.time() - t0:.0f}s', flush=True)
    except Exception as e:
        print(n, key, 'ERROR', type(e).__name__, str(e)[:200], flush=True)
