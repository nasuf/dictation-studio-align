"""Whisper word timings for every video in difficulty/en_keys.json once its audio exists; waits for
the downloader (fetch_audio.out) to finish."""
import json
import os
import sys
import time

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402

keys = json.load(open('/tmp/align/difficulty/en_keys.json'))
done, failed = set(), set()
while True:
    todo = [k for k in keys if k not in done | failed and os.path.exists(f"/tmp/align/audio/{k.split(':', 1)[1]}.wav")]
    for key in todo:
        t0 = time.time()
        try:
            cc.heard_words(key.split(':', 1)[1])
            done.add(key)
            print(len(done), key, f'{time.time() - t0:.0f}s', flush=True)
        except Exception as e:
            failed.add(key)
            print('ERROR', key, type(e).__name__, str(e)[:200], flush=True)
    fetched = 'FETCH_DONE' in open('/tmp/align/difficulty/fetch_audio.out').read()
    if fetched and not [k for k in keys if k not in done | failed and os.path.exists(f"/tmp/align/audio/{k.split(':', 1)[1]}.wav")]:
        break
    time.sleep(30)
print('WHISPER_DONE', len(done), 'failed', len(failed), flush=True)
