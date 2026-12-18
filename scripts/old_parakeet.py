"""Old batch: Parakeet (as parakeet_words.py) for each audio eval_fetch.py downloads into old/audio, as it
arrives, into old/parakeet. Whisper isn't needed: the old batch's auto-refine output (old/batch/out_v4) is
kept. Stops once fetch.out says FETCH_DONE and every audio is done.
Usage: venv/bin/python -I -u scripts/old_parakeet.py > old/asr.out"""
import json
import os
import sys
import time

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import parakeet_words as pw  # noqa: E402

OLD = '/Users/songtao/Projects/dictation-studio-align/old'
AUDIO, OUT = f'{OLD}/audio', f'{OLD}/parakeet'
os.makedirs(OUT, exist_ok=True)


def main():
    from parakeet_mlx import from_pretrained
    model = from_pretrained(pw.MODEL)
    done, failed = set(), set()
    while True:
        finished = 'FETCH_DONE' in open(f'{OLD}/fetch.out').read()
        todo = [f[:-4] for f in sorted(os.listdir(AUDIO)) if f.endswith('.wav') and f[:-4] not in done | failed]
        for vid in todo:
            t0 = time.time()
            path = f'{OUT}/{vid}.json'
            try:
                if not os.path.exists(path):
                    result = model.transcribe(f'{AUDIO}/{vid}.wav', chunk_duration=pw.CHUNK, overlap_duration=pw.OVERLAP)
                    words = pw.words_of(result.tokens)
                    json.dump({'words': words, 'seconds': round(time.time() - t0, 1)}, open(path + '.tmp', 'w'),
                              ensure_ascii=False)
                    os.replace(path + '.tmp', path)
                done.add(vid)
                print(len(done), vid, f'parakeet {time.time() - t0:.0f}s', flush=True)
            except Exception as e:
                failed.add(vid)
                print('ERROR', vid, type(e).__name__, str(e)[:200], flush=True)
        if finished and not todo:
            break
        time.sleep(30)
    print('ASR_DONE', len(done), 'failed', len(failed), flush=True)


if __name__ == '__main__':
    main()
