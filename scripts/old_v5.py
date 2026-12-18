"""Old batch: auto-refine v5 (batch2.py) on the videos in old/keys_v5.json, from the original captions
in old/batch/all_v5.json (exported read-only from prod). Each video as soon as eval_fetch.py has its audio
in old/audio: Whisper (cached in old/batch/whisper), Parakeet (old/parakeet, transcribed when missing), then
batch2.process into old/batch/out_v5 and log_v5.jsonl. Skips videos already in the log. Stops once
old/fetch_v5.out says FETCH_DONE and nothing is left. Local only.
Usage: venv/bin/python -I -u -W ignore scripts/old_v5.py > old/v5_run.out"""
import json
import os
import sys
import time

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import batch2  # noqa: E402
import crosscheck_batch as cc  # noqa: E402

OLD = '/Users/songtao/Projects/dictation-studio-align/old'
cc.WHISPER, cc.AUDIO = f'{OLD}/batch/whisper', f'{OLD}/audio'
batch2.OUT, batch2.LOG, batch2.PARAKEET = f'{OLD}/batch/out_v5', f'{OLD}/batch/log_v5.jsonl', f'{OLD}/parakeet'
os.makedirs(cc.WHISPER, exist_ok=True)


def main():
    keys = json.load(open(f'{OLD}/keys_v5.json'))
    data = json.load(open(f'{OLD}/batch/all_v5.json'))
    while True:
        finished = 'FETCH_DONE' in open(f'{OLD}/fetch_v5.out').read()
        done = {json.loads(l)['key'] for l in open(batch2.LOG)} if os.path.exists(batch2.LOG) else set()
        todo = [k for k in keys if k not in done and os.path.exists(f"{cc.AUDIO}/{k.split(':', 1)[1]}.wav")]
        for key in todo:
            t0 = time.time()
            try:
                cc.heard_words(key.split(':', 1)[1])
                batch2.log(key, 'ok', seconds=round(time.time() - t0), **batch2.process(key, data[key]))
            except batch2.Skip as e:
                batch2.log(key, 'skipped', reason=str(e))
            except Exception as e:
                batch2.log(key, 'error', reason=f'{type(e).__name__}: {e}'[:300])
        if finished and not todo:
            break
        time.sleep(30)
    print('V5_DONE', flush=True)


if __name__ == '__main__':
    main()
