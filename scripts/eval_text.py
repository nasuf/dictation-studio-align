"""P2-1 (text marks) on the evaluation set: at each text mark in out_v5, what the hand-refined transcript
has (eval_votes.truth_of: 'same' + timed => nothing wrong; 'edited' or not timed => a real problem), and how
Parakeet's agreement (heard / pheard) splits the two. Local only; writes eval/text_eval.json and prints
how many marks each threshold would resolve and how often it would be wrong.
Usage: venv/bin/python -I scripts/eval_text.py"""
import collections
import difflib
import json
import os
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_votes as ev  # noqa: E402
import qwen_review_marks as qr  # noqa: E402
import review_marks as rm  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'
RESULT = f'{EVAL}/text_eval.json'


def build():
    dump = json.load(open(f'{EVAL}/refined_dump.json'))
    out = []
    for key in json.load(open(f'{EVAL}/keys.json')):
        vid = key.split(':', 1)[1]
        path = f"{EVAL}/out_v5/{key.replace(':', '__')}.json"
        if not os.path.exists(path) or not os.path.exists(f'{EVAL}/parakeet/{vid}.json') or key not in dump:
            continue
        o = json.load(open(path))
        auto = o['transcript']
        gold = [g for g in dump[key]['transcript'] if str(g.get('transcript', '')).strip()]
        a_toks, a_row, a_first = ev.flat(auto)
        g_toks, g_row, g_first = ev.flat(gold)
        sm = difflib.SequenceMatcher(None, a_toks, g_toks, autojunk=False)
        to_gold = {i + k: j + k for i, j, n in sm.get_matching_blocks() for k in range(n)}
        for r in o['review']:
            if not rm.text_marked(r):
                continue
            # the vote shape truth_of expects for a text mark
            v = {'kind': 'text', 'start': r['start'], 'end': r['end'], 'text': r['text']}
            t = ev.truth_of(v, auto, a_toks, a_row, a_first, g_toks, g_row, g_first, gold, to_gold)
            which = 'off' if r['off'] is not None and r['off'] > qr.OFF else 'low_heard'
            ok = t['truth'] == 'same' and t['timed'] is True
            out.append({'key': key, 'i': r['i'], 'which': which, 'off': r['off'], 'heard': r['heard'],
                        'pheard': r['pheard'], 'ok': ok, 'truth': t['truth'], 'timed': t['timed'],
                        'text': r['text']})
    json.dump(out, open(RESULT, 'w'), ensure_ascii=False, indent=0)
    return out


def table(xs):
    ok = sum(x['ok'] for x in xs)
    print(f'  {len(xs)} marks, {ok} fine as is ({100 * ok / max(1, len(xs)):.0f}%), '
          f'{len(xs) - ok} real: edited {sum(x["truth"] == "edited" for x in xs)}, '
          f'wrong time {sum(x["truth"] == "same" and not x["timed"] for x in xs)}')


def main():
    rows = build() if not os.path.exists(RESULT) else json.load(open(RESULT))
    print('text marks', len(rows))
    for which in ('off', 'low_heard'):
        xs = [x for x in rows if x['which'] == which]
        print(f'\n== {which}')
        table(xs)
    # how Parakeet's agreement splits fine as is vs real problem
    print('\n== resolve by Parakeet agreement (pheard): threshold -> fine-marks auto-resolved / real ones wrongly cleared')
    for th in (0.95, 0.9, 0.8, 0.7, 0.5, 0.3):
        sel = [x for x in rows if x['pheard'] is not None and x['pheard'] >= th]
        fine = sum(x['ok'] for x in sel)
        print(f'  pheard >= {th}: {len(sel)} cleared, of them fine {fine}, real cleared {len(sel) - fine}')
    # off marks by how far Qwen is from Whisper: is a near-off mostly fine?
    print('\n== off marks by distance from the Whisper anchor')
    xs = [x for x in rows if x['which'] == 'off']
    for lo, hi in ((1.5, 2), (2, 3), (3, 5), (5, 99)):
        s = [x for x in xs if lo <= x['off'] < hi]
        if s:
            print(f'  off {lo}-{hi}s: {len(s)}, fine {sum(x["ok"] for x in s)}, real {sum(not x["ok"] for x in s)}')
    # Parakeet vs the two kinds
    print('\n== pheard histogram, fine vs real')
    for lo, hi in ((0, .3), (.3, .6), (.6, .8), (.8, .95), (.95, 1.01)):
        s = [x for x in rows if x['pheard'] is not None and lo <= x['pheard'] < hi]
        if s:
            print(f'  pheard {lo}-{hi}: {len(s)}, fine {sum(x["ok"] for x in s)}')


if __name__ == '__main__':
    main()
