"""Judge the 22 missing marks that are actually on prod right now (/tmp/ds_scripts/missingprod/state.json),
with llm_judge.judge_v2, so we can drop the ones the LLM says are right as they are (choice 'caption',
confidence >= 0.9). The mark's start/end/detail come from the PROD state (that is what would be removed);
the Whisper words and audio come from the local out_v5/parakeet/wav (the same recording prod was aligned on).
Context rows (before/here/after) come from the PROD transcript, the text the user sees.
Read-only: writes /tmp/ds_scripts/missingprod/judged.json, touches nothing on prod.
Calls the paid DashScope API (key from env DASHSCOPE_API_KEY), cached in /tmp/ds_scripts/missingprod/llm_cache.
Usage: venv/bin/python -I -u scripts/judge_missing_prod.py"""
import collections
import concurrent.futures
import json
import sys

import soundfile as sf

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import llm_judge  # noqa: E402
import vote_parakeet as vp  # noqa: E402

NEW = '/Users/songtao/Projects/dictation-studio-align/new'
DIR = '/tmp/ds_scripts/missingprod'
WORKERS = 4


def places(state):
    out = []
    for key, v in sorted(state.items()):
        if not v:
            continue
        miss = [m for m in (v.get('marks') or []) if m['kinds'] == ['missing']]
        if not miss:
            continue
        vid = key.split(':', 1)[1]
        o = json.load(open(f"{NEW}/batch/out_v5/{key.replace(':', '__')}.json"))
        words = json.load(open(f'{NEW}/batch/parakeet/{vid}.json'))['words']
        votes = [x for x in vp.votes_of(o, words) if x['kind'] == 'missing']
        auto = v['transcript']  # prod transcript: the text the user sees
        for m in miss:
            t0, t1 = float(m['start']), float(m['end'])
            hit = [x for x in votes if abs(x['start'] - t0) < 0.01]
            whisper = hit[0]['whisper'] if hit else ''
            if not hit:
                print('no local vote for', key, t0, '(whisper words taken as empty)', flush=True)
            t1 = max(t1, t0 + 0.05)
            rows = [k for k, r in enumerate(auto) if r['end'] > t0 - 0.5 and r['start'] < t1 + 0.5] or \
                [max([k for k, r in enumerate(auto) if r['start'] <= t0] or [0])]
            out.append({'key': key, 'vid': vid, 'kind': 'missing', 't0': t0, 't1': t1,
                        'duration': o['duration'], 'caption': '', 'whisper': whisper, 'parakeet': '',
                        'before': auto[rows[0] - 1]['transcript'] if rows[0] > 0 else '',
                        'here': ' '.join(auto[k]['transcript'] for k in rows),
                        'after': auto[rows[-1] + 1]['transcript'] if rows[-1] + 1 < len(auto) else '',
                        'mark': m})
    return out


def run():
    state = json.load(open(f'{DIR}/state.json'))
    ps = places(state)
    print('missing marks on prod:', len(ps), flush=True)
    by_vid = collections.defaultdict(list)
    for p in ps:
        by_vid[p['vid']].append(p)
    done = []

    def one_video(group):
        wave, sr = sf.read(f"{NEW}/audio/{group[0]['vid']}.wav")
        for p in group:
            p['llm'] = llm_judge.judge_v2({x: p[x] for x in ('key', 'kind', 't0', 't1', 'duration', 'caption',
                                                              'whisper', 'parakeet', 'before', 'here', 'after')},
                                          wave, sr, f'{DIR}/llm_cache')
            done.append(p)
            print(len(done), len(ps), p['key'], round(p['t0'], 1), p['llm'].get('choice'),
                  p['llm'].get('confidence'), p['llm'].get('error', ''), flush=True)

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one_video, by_vid.values()))
    out = collections.defaultdict(list)
    for p in sorted(ps, key=lambda p: (p['key'], p['t0'])):
        out[p['key']].append({k: p[k] for k in ('mark', 'whisper', 't0', 't1', 'here', 'llm')})
    json.dump(out, open(f'{DIR}/judged.json', 'w'), ensure_ascii=False, indent=0)

    xs = [x for v in out.values() for x in v]
    ok = [x for x in xs if 'choice' in x['llm']]
    gone = [x for x in ok if x['llm'].get('choice') == 'caption']
    print(f'\nprod missing {len(xs)}, answered {len(ok)}, errors {len(xs) - len(ok)}')
    print('LLM choice:', dict(collections.Counter(x['llm'].get('choice') for x in ok)))
    print('could go (caption):', len(gone), 'of them confidence >= 0.9:',
          sum((x['llm'].get('confidence') or 0) >= 0.9 for x in gone))
    tot = collections.Counter()
    for x in ok:
        for u in (x['llm'].get('usage') or {}, x['llm'].get('usage_transcribe') or {}):
            tot['prompt'] += u.get('prompt_tokens', 0)
            tot['completion'] += u.get('completion_tokens', 0)
    print('tokens', dict(tot))
    print('->', f'{DIR}/judged.json')


if __name__ == '__main__':
    run()
