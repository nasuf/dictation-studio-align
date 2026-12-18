"""Evaluation set: Whisper (cached in eval/whisper, as crosscheck_batch.heard_words does) and Parakeet
(eval/parakeet, as parakeet_words.py does) for each audio eval_fetch.py downloads, as it arrives.
Stops once fetch.out says FETCH_DONE and every audio is done.
Usage: venv/bin/python -I -u scripts/eval_asr.py > eval/asr.out"""
import json
import os
import sys
import time

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402
import parakeet_words as pw  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'
cc.WHISPER, cc.AUDIO = f'{EVAL}/whisper', f'{EVAL}/audio'
OUT = f'{EVAL}/parakeet'
os.makedirs(cc.WHISPER, exist_ok=True)
os.makedirs(OUT, exist_ok=True)


def main():
    from parakeet_mlx import from_pretrained
    model = from_pretrained(pw.MODEL)
    done, failed = set(), set()
    while True:
        finished = 'FETCH_DONE' in open(f'{EVAL}/fetch.out').read()
        todo = [f[:-4] for f in sorted(os.listdir(cc.AUDIO)) if f.endswith('.wav') and f[:-4] not in done | failed]
        for vid in todo:
            t0 = time.time()
            try:
                cc.heard_words(vid)
                tw = time.time() - t0
                path = f'{OUT}/{vid}.json'
                if not os.path.exists(path):
                    result = model.transcribe(f'{cc.AUDIO}/{vid}.wav', chunk_duration=pw.CHUNK,
                                              overlap_duration=pw.OVERLAP)
                    words = pw.words_of(result.tokens)
                    json.dump({'words': words, 'seconds': round(time.time() - t0 - tw, 1)}, open(path + '.tmp', 'w'),
                              ensure_ascii=False)
                    os.replace(path + '.tmp', path)
                done.add(vid)
                print(len(done), vid, f'whisper {tw:.0f}s parakeet {time.time() - t0 - tw:.0f}s', flush=True)
            except Exception as e:
                failed.add(vid)
                print('ERROR', vid, type(e).__name__, str(e)[:200], flush=True)
        if finished and not todo:
            break
        time.sleep(30)
    print('ASR_DONE', len(done), 'failed', len(failed), flush=True)


if __name__ == '__main__':
    main()
