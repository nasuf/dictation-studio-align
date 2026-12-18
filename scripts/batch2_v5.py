"""The v5 pipeline (batch2.py) on the evaluation set: audio, Whisper, Parakeet and output under eval/.
Local only. Usage: venv/bin/python -I scripts/batch2_v5.py [KEY ... | @keys.json]   (default: eval/log_v4.jsonl's ok)"""
import json
import os
import sys
import time

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import batch2  # noqa: E402
import crosscheck_batch as cc  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'
cc.WHISPER, cc.AUDIO = f'{EVAL}/whisper', f'{EVAL}/audio'
batch2.OUT, batch2.LOG, batch2.PARAKEET = f'{EVAL}/out_v5', f'{EVAL}/log_v5.jsonl', f'{EVAL}/parakeet'


def main():
    keys = sys.argv[1:] or [json.loads(l)['key'] for l in open(f'{EVAL}/log_v4.jsonl') if '"ok"' in l]
    if len(keys) == 1 and keys[0].startswith('@'):
        keys = json.load(open(keys[0][1:]))
    dump = json.load(open(f'{EVAL}/refined_dump.json'))
    os.makedirs(batch2.OUT, exist_ok=True)
    done = {f[:-5].replace('__', ':', 1) for f in os.listdir(batch2.OUT)} if not sys.argv[1:] else set()
    for key in keys:
        if key in done:
            continue
        v = {'original_transcript': json.dumps(dump[key]['original_transcript'])}
        t0 = time.time()
        try:
            batch2.log(key, 'ok', seconds=round(time.time() - t0), **batch2.process(key, v))
        except batch2.Skip as e:
            batch2.log(key, 'skipped', reason=str(e))
        except Exception as e:
            batch2.log(key, 'error', reason=f'{type(e).__name__}: {e}'[:300])
    print('V5_DONE', flush=True)


if __name__ == '__main__':
    main()
