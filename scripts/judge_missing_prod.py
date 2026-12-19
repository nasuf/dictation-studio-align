"""Judge the missing marks that are on prod right now (DIR/state.json, from prod_v5/dump_state.py) with
llm_judge.judge_v2, so we can drop the ones the LLM says are right as they are (choice 'caption').
The mark's start/end/detail come from the PROD state (that is what would be removed); the Whisper words and
audio come from the local out_v5/parakeet/wav of the video's batch (new or old, the same recording prod was
aligned on). Context rows (before/here/after) come from the PROD transcript, the text the user sees.
Only videos that may be changed are judged: private, nobody reviewed, not refined, prod transcript == local out_v5.
Read-only: writes DIR/judged.json, touches nothing on prod.
Calls the paid DashScope API (key from env DASHSCOPE_API_KEY), cached in DIR/llm_cache.
Usage: venv/bin/python -I -u scripts/judge_missing_prod.py [DIR]   (default /tmp/ds_scripts/missingprod)"""
import collections
import concurrent.futures
import json
import os
import sys

import soundfile as sf

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import llm_judge  # noqa: E402
import text_confirm_batches as tb  # noqa: E402
import vote_parakeet as vp  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align'
OLD_KEYS = set(json.load(open(f'{ROOT}/old/keys_v5.json')))
DIR = sys.argv[1] if len(sys.argv) > 1 else '/tmp/ds_scripts/missingprod'
WORKERS = 4


def paths(key):
    """out_v5, Parakeet words and wav of the video, in its batch (old/ keeps Parakeet outside batch/)."""
    vid = key.split(':', 1)[1]
    if key in OLD_KEYS:
        return (f"{ROOT}/old/batch/out_v5/{key.replace(':', '__')}.json", f'{ROOT}/old/parakeet/{vid}.json',
                f'{ROOT}/old/audio/{vid}.wav')
    return (f"{ROOT}/new/batch/out_v5/{key.replace(':', '__')}.json", f'{ROOT}/new/batch/parakeet/{vid}.json',
            f'{ROOT}/new/audio/{vid}.wav')


def places(state):
    out, skipped = [], collections.Counter()
    for key, v in sorted(state.items()):
        if not v:
            continue
        miss = [m for m in (v.get('marks') or []) if m['kinds'] == ['missing']]
        if not miss:
            continue
        out_path, words_path, wav = paths(key)
        why = ('not private' if v.get('visibility') != 'private' else 'reviewed' if v.get('review_log') else
               'refined' if str(v.get('is_refined')).lower() == 'true' else
               'no local out_v5' if not os.path.exists(out_path) else
               'no parakeet/audio' if not (os.path.exists(words_path) and os.path.exists(wav)) else None)
        if why is None and tb.rows_of(v['transcript']) != tb.rows_of(json.load(open(out_path))['transcript']):
            why = 'transcript differs from local out_v5'
        if why:
            skipped[why] += len(miss)
            continue
        vid = key.split(':', 1)[1]
        o = json.load(open(out_path))
        words = json.load(open(words_path))['words']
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
    return out, skipped


def run():
    state = json.load(open(f'{DIR}/state.json'))
    ps, skipped = places(state)
    print('missing marks on prod to judge:', len(ps), 'skipped:', dict(skipped), flush=True)
    by_vid = collections.defaultdict(list)
    for p in ps:
        by_vid[p['vid']].append(p)
    done = []

    def one_video(group):
        wave, sr = sf.read(paths(group[0]['key'])[2])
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
