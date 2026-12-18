"""P2 trial: replace MMS_FA's per-region audio scores (sc, sw in merge.features) with Parakeet's words at
the region's time (eval/parakeet), and check each side of the decision on the evaluation videos:
- side 'whisper' (the captions' words replaced): does Parakeet hear the Whisper words (fw) more than the
  caption ones (fc)? on the places the hand-refined transcript agrees with the decision (truth 'whisper')
  and the ones it doesn't (listened truth)
- side 'drop' (caption words removed): does Parakeet not hear them (fc low)? truth 'whisper' = removed
  rightly, 'caption' = they came back
- side 'caption' with only Whisper words: do the words the merge kept out show in Parakeet (it would have
  missed them)?
Writes eval/qwen_merge_score.json and prints the tables.
Usage: venv/bin/python -I scripts/qwen_merge_score.py"""
import collections
import json
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402
import eval_votes as ev  # noqa: E402
import vote_parakeet as vp  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'


def main():
    out, c = {}, collections.Counter()
    listened = ev.listened(json.load(open(f'{EVAL}/votes_eval.json')))
    for key, x in listened.items():
        o = json.load(open(f"{EVAL}/out_v4/{key.replace(':', '__')}.json"))
        words = json.load(open(f"{EVAL}/parakeet/{key.split(':', 1)[1]}.json"))['words']
        votes = {v['start']: v for v in x['votes'] if v['kind'] in ('changed', 'dropped')}
        rows = []
        for m in o['merge']:
            if m['side'] == 'drop':
                v = next((v for v in votes.values() if v['kind'] == 'dropped' and abs(v['start'] - m['t0']) < 0.01), None)
                heard = vp.window(words, m['t0'], m['t1'] if m['t1'] is not None else m['t0'] + 1)
                fc = vp.found(cc.spoken(m['ctext']), heard)
                rows.append({'side': 'drop', 'start': m['t0'], 'fc': fc, 'truth': v and v['truth'],
                             'ctext': m['ctext'][:60]})
                if v:
                    c['drop', v['truth'], 'heard' if fc is not None and fc >= 0.34 else 'not heard'] += 1
            if m['side'] == 'whisper' and m['nc'] > 0:
                v = next((v for v in votes.values() if v['kind'] == 'changed' and abs(v['start'] - m['t0']) < 0.01), None)
                if not v or v['start'] not in votes or 'fc' not in v:
                    continue
                rows.append({'side': 'changed', 'start': m['t0'], 'fc': v['fc'], 'fw': v['fw'],
                             'truth': v['truth'], 'ctext': m['ctext'][:50], 'wtext': m['wtext'][:50]})
                c['changed', v['truth'], v['verdict']] += 1
        if rows:
            out[key] = rows
    json.dump(out, open(f'{EVAL}/qwen_merge_score.json', 'w'), ensure_ascii=False, indent=0)
    print('changed (Parakeet fw/fc at the region vs truth):')
    for (side, truth, verdict), n in sorted(c.items(), key=str):
        if side == 'changed':
            print(f'  truth {truth:8} parakeet {verdict:8} {n}')
    print('drop (Parakeet hears the caption words? vs truth):')
    for (side, truth, heard), n in sorted(c.items(), key=str):
        if side == 'drop':
            print(f'  truth {truth:8} {heard:10} {n}')


if __name__ == '__main__':
    main()
