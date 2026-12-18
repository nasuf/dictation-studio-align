"""Evaluation set: auto-refine each hand-refined video from its original captions, as for new videos
(batch2.process), with the audio, Whisper and output under eval/. Refines a video as soon as eval_asr.py has
its Whisper; stops once asr.out says ASR_DONE and nothing is left. Local only.
Usage: venv/bin/python -I -u scripts/eval_refine.py > eval/refine.out"""
import json
import os
import sys
import time
import traceback

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import batch2_v4 as batch2  # noqa: E402
import crosscheck_batch as cc  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'
cc.WHISPER, cc.AUDIO = f'{EVAL}/whisper', f'{EVAL}/audio'
batch2.OUT, batch2.LOG = f'{EVAL}/out_v4', f'{EVAL}/log_v4.jsonl'
os.makedirs(batch2.OUT, exist_ok=True)


def main():
    dump = json.load(open(f'{EVAL}/refined_dump.json'))
    keys = json.load(open(f'{EVAL}/keys.json'))
    done = {json.loads(l)['key'] for l in open(batch2.LOG)} if os.path.exists(batch2.LOG) else set()
    while True:
        finished = 'ASR_DONE' in open(f'{EVAL}/asr.out').read()
        todo = [k for k in keys if k not in done and os.path.exists(f"{EVAL}/parakeet/{k.split(':', 1)[1]}.json")]
        for key in todo:
            done.add(key)
            v = {'original_transcript': json.dumps(dump[key]['original_transcript'])}
            t0 = time.time()
            try:
                batch2.log(key, 'ok', seconds=round(time.time() - t0), **batch2.process(key, v))
            except batch2.Skip as e:
                batch2.log(key, 'skipped', reason=str(e))
            except Exception as e:
                batch2.log(key, 'error', reason=f'{type(e).__name__}: {e}'[:300], trace=traceback.format_exc()[-800:])
        if finished and not todo:
            break
        time.sleep(30)
    print('REFINE_DONE', flush=True)


if __name__ == '__main__':
    main()
