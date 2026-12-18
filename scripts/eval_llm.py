"""P1-2 / P1-3 on the evaluation set: the review marks v5 leaves after the Parakeet vote (missing, dropped,
changed, added: the text disagreements; text marks are not sent), each judged by llm_judge (audio + texts),
against the truth (the hand-refined transcript, eval_votes.truth_of, overridden by eval/truth_listened.json).
Long passages (6+ Whisper words, P1-3) are counted on their own too. Writes eval/llm_judge.json and prints,
per kind and confidence, how often the LLM agrees with the truth, and the cost in tokens.
Local only; calls the paid DashScope API (key from env DASHSCOPE_API_KEY), cached in eval/llm_cache.
--v2: llm_judge.judge_v2 (its own transcript first, the rules, no Parakeet text), to eval/llm_judge_v2.json
and eval/llm_cache_v2.
Usage: venv/bin/python -I scripts/eval_llm.py [--v2] [--report] [--limit N]"""
import collections
import concurrent.futures
import difflib
import json
import os
import sys

import soundfile as sf

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import auto_resolve as ar  # noqa: E402
import eval_votes as ev  # noqa: E402
import llm_judge  # noqa: E402
import vote_parakeet as vp  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'
KINDS = ('missing', 'dropped', 'changed', 'added')
LONG = 6
# the truth in llm_judge's terms: the side whose wording is right
RIGHT = {'missing': {'caption': 'caption', 'whisper': 'whisper'},
         'added': {'caption': 'caption', 'whisper': 'whisper'},
         'dropped': {'caption': 'caption', 'whisper': 'whisper'},
         'changed': {'caption': 'caption', 'whisper': 'whisper', 'other': 'other'}}


def places():
    dump = json.load(open(f'{EVAL}/refined_dump.json'))
    over = json.load(open(f'{EVAL}/truth_listened.json'))
    out = []
    for f in sorted(os.listdir(f'{EVAL}/out_v5')):
        o = json.load(open(f'{EVAL}/out_v5/{f}'))
        key = o['key']
        vid = key.split(':', 1)[1]
        if key not in dump or not os.path.exists(f'{EVAL}/parakeet/{vid}.json'):
            continue
        words = json.load(open(f'{EVAL}/parakeet/{vid}.json'))['words']
        auto = o['transcript']
        gold = [g for g in dump[key]['transcript'] if str(g.get('transcript', '')).strip()]
        a_toks, a_row, a_first = ev.flat(auto)
        g_toks, g_row, g_first = ev.flat(gold)
        sm = difflib.SequenceMatcher(None, a_toks, g_toks, autojunk=False)
        to_gold = {i + k: j + k for i, j, n in sm.get_matching_blocks() for k in range(n)}
        for v in vp.votes_of(o, words):
            if v['kind'] not in KINDS or ar.settled(v):
                continue
            t = ev.truth_of(v, auto, a_toks, a_row, a_first, g_toks, g_row, g_first, gold, to_gold)
            heard = over.get(f"{key}@{v['start']}")
            if heard:
                t['truth'], t['listened'] = heard['truth'], heard['heard']
            t0, t1 = v['start'], max(v['end'], v['start'] + 0.05)
            rows = [k for k, r in enumerate(auto) if r['end'] > t0 - 0.5 and r['start'] < t1 + 0.5] or \
                [max([k for k, r in enumerate(auto) if r['start'] <= t0] or [0])]
            a, b = max(0.0, t0 - llm_judge.PAD), min(o['duration'], t1 + llm_judge.PAD)
            out.append({'key': key, 'vid': vid, 'kind': v['kind'], 't0': t0, 't1': t1, 'duration': o['duration'],
                        'caption': v.get('caption', ''), 'whisper': v.get('whisper', ''),
                        'parakeet': ' '.join(w['word'] for w in words if w['end'] > a and w['start'] < b),
                        'before': auto[rows[0] - 1]['transcript'] if rows[0] > 0 else '',
                        'here': ' '.join(auto[k]['transcript'] for k in rows),
                        'after': auto[rows[-1] + 1]['transcript'] if rows[-1] + 1 < len(auto) else '',
                        'long': len(str(v.get('whisper', '')).split()) >= LONG and v['kind'] in ('missing', 'added'),
                        'parakeet_verdict': v['verdict'], **t})
    return out


WORKERS = 4  # calls at once: each takes 30-60 s (the model thinks first)


def run(limit=None, version=1):
    ps = places()[:limit] if limit else places()
    judge = llm_judge.judge if version == 1 else llm_judge.judge_v2
    cache = f'{EVAL}/llm_cache' if version == 1 else f'{EVAL}/llm_cache_v2'
    out_path = f'{EVAL}/llm_judge.json' if version == 1 else f'{EVAL}/llm_judge_v2.json'
    by_vid = collections.defaultdict(list)
    for p in ps:
        by_vid[p['vid']].append(p)
    done = []

    def one_video(group):
        wave, sr = sf.read(f"{EVAL}/audio/{group[0]['vid']}.wav")
        for p in group:
            p['llm'] = judge({x: p[x] for x in ('key', 'kind', 't0', 't1', 'duration', 'caption', 'whisper',
                                                 'parakeet', 'before', 'here', 'after')}, wave, sr, cache)
            done.append(p)
            print(len(done), len(ps), p['key'], p['kind'], p['truth'], p['llm'].get('choice'),
                  p['llm'].get('confidence'), p['llm'].get('error', ''), flush=True)

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one_video, by_vid.values()))
    json.dump(ps, open(out_path, 'w'), ensure_ascii=False, indent=0)
    report(ps)


# each kind's current text in llm_judge's choice terms: the LLM choosing it says the text is right as it is
AUTO = {'missing': 'caption', 'added': 'whisper', 'dropped': 'whisper', 'changed': 'whisper'}


def right(p):
    return p['llm'].get('choice') == RIGHT[p['kind']].get(p['truth'], p['truth'])


def report(ps):
    ok = [p for p in ps if 'choice' in p['llm']]
    print(f'\nplaces {len(ps)}, answered {len(ok)}')
    for name, sel in [(k, [p for p in ok if p['kind'] == k]) for k in KINDS] + \
            [('long (P1-3)', [p for p in ok if p['long']])]:
        if not sel:
            continue
        auto = sum(p['truth'] == {'missing': 'caption', 'added': 'whisper', 'dropped': 'whisper',
                                  'changed': 'whisper'}[p['kind']] for p in sel)
        print(f'\n{name}: {len(sel)}, truth {dict(collections.Counter(p["truth"] for p in sel))}, '
              f'auto-refine right {auto}, LLM right {sum(map(right, sel))}')
        for lo in (0.9, 0.8, 0.0):
            s = [p for p in sel if (p['llm'].get('confidence') or 0) >= lo]
            if s:
                print(f'  confidence >= {lo}: {len(s)}, right {sum(map(right, s))} ({100 * sum(map(right, s)) / len(s):.0f}%)')
        t = collections.Counter((p['llm'].get('choice'), p['truth']) for p in sel)
        print('  (LLM, truth):', dict(sorted(t.items(), key=str)))
        if name.startswith('long'):
            print('  type:', dict(collections.Counter((p['llm'].get('type'), p['truth']) for p in sel)))
    print('\nThe LLM says the current text is right (the mark could go): right / said, of all, by half of the videos')
    keys = sorted({p['key'] for p in ok})
    halves = {'A': set(keys[0::2]), 'B': set(keys[1::2])}
    for name, sel in [(k, [p for p in ok if p['kind'] == k]) for k in KINDS] + \
            [('long (P1-3)', [p for p in ok if p['long']])]:
        if not sel:
            continue
        row = []
        for lo in (0.9, 0.0):
            said = [p for p in sel if p['llm'].get('choice') == AUTO[p['kind']]
                    and (p['llm'].get('confidence') or 0) >= lo]
            good = sum(p['truth'] == AUTO[p['kind']] for p in said)
            per = [f"{h} {sum(p['truth'] == AUTO[p['kind']] for p in said if p['key'] in ks)}/"
                   f"{sum(p['key'] in ks for p in said)}" for h, ks in halves.items()]
            row.append(f"conf>={lo}: {good}/{len(said)} of {len(sel)} ({', '.join(per)})")
        print(f'  {name:12}', ' | '.join(row))
    u = [p['llm']['usage'] for p in ok if p['llm'].get('usage')]
    if u:
        tot = collections.Counter()
        for x in u + [p['llm']['usage_transcribe'] for p in ok if p['llm'].get('usage_transcribe')]:
            tot['prompt'] += x.get('prompt_tokens', 0)
            tot['audio'] += (x.get('prompt_tokens_details') or {}).get('audio_tokens', 0)
            tot['completion'] += x.get('completion_tokens', 0)
        print('\ntokens', dict(tot), 'per place', {k: round(v / len(u)) for k, v in tot.items()})


if __name__ == '__main__':
    v = 2 if '--v2' in sys.argv else 1
    if '--report' in sys.argv:
        report(json.load(open(f"{EVAL}/llm_judge{'_v2' if v == 2 else ''}.json")))
    else:
        run(int(sys.argv[sys.argv.index('--limit') + 1]) if '--limit' in sys.argv else None, v)
