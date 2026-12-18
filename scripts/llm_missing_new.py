"""P1-2 on the new batch, read-only: each missing mark v5 leaves after the Parakeet vote (new/review_marks_v5.json,
long Whisper-only passages included) judged by llm_judge.judge_v2. A mark could go when the LLM says the text is
right as it is (choice 'caption': nothing to add). Prints how many marks and videos that is, and writes
new/llm_missing_v5.json {key: [{mark, whisper, llm}]} and new/llm_missing_listen.md (a sample of the marks that
would go, with links at the time, to check by ear). Writes nothing to prod.
Calls the paid DashScope API (key from env DASHSCOPE_API_KEY), cached in new/llm_cache_v2.
Usage: venv/bin/python -I -u scripts/llm_missing_new.py [--report]"""
import collections
import concurrent.futures
import json
import random
import sys

import soundfile as sf

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import llm_judge  # noqa: E402
import vote_parakeet as vp  # noqa: E402

NEW = '/Users/songtao/Projects/dictation-studio-align/new'
WORKERS = 4
SAMPLE = 20


def places():
    marks = json.load(open(f'{NEW}/review_marks_v5.json'))
    out = []
    for key, ms in sorted(marks.items()):
        miss = [m for m in ms if m['kinds'] == ['missing']]
        if not miss:
            continue
        vid = key.split(':', 1)[1]
        o = json.load(open(f"{NEW}/batch/out_v5/{key.replace(':', '__')}.json"))
        words = json.load(open(f'{NEW}/batch/parakeet/{vid}.json'))['words']
        votes = [v for v in vp.votes_of(o, words) if v['kind'] == 'missing']
        auto = o['transcript']
        for m in miss:
            hit = [v for v in votes if abs(v['start'] - m['start']) < 0.01]
            if not hit:
                print('no vote for', key, m['start'], flush=True)
                continue
            v = hit[0]
            t0, t1 = v['start'], max(v['end'], v['start'] + 0.05)
            rows = [k for k, r in enumerate(auto) if r['end'] > t0 - 0.5 and r['start'] < t1 + 0.5] or \
                [max([k for k, r in enumerate(auto) if r['start'] <= t0] or [0])]
            out.append({'key': key, 'vid': vid, 'kind': 'missing', 't0': t0, 't1': t1, 'duration': o['duration'],
                        'caption': '', 'whisper': v['whisper'], 'parakeet': '',
                        'before': auto[rows[0] - 1]['transcript'] if rows[0] > 0 else '',
                        'here': ' '.join(auto[k]['transcript'] for k in rows),
                        'after': auto[rows[-1] + 1]['transcript'] if rows[-1] + 1 < len(auto) else '',
                        'mark': m, 'publish': o['quality']['publish']})
    return out


def run():
    ps = places()
    by_vid = collections.defaultdict(list)
    for p in ps:
        by_vid[p['vid']].append(p)
    done = []

    def one_video(group):
        wave, sr = sf.read(f"{NEW}/audio/{group[0]['vid']}.wav")
        for p in group:
            p['llm'] = llm_judge.judge_v2({x: p[x] for x in ('key', 'kind', 't0', 't1', 'duration', 'caption', 'whisper',
                                                              'parakeet', 'before', 'here', 'after')}, wave, sr,
                                          f'{NEW}/llm_cache_v2')
            done.append(p)
            print(len(done), len(ps), p['key'], round(p['t0'], 1), p['llm'].get('choice'), p['llm'].get('confidence'),
                  p['llm'].get('error', ''), flush=True)

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one_video, by_vid.values()))
    out = collections.defaultdict(list)
    for p in sorted(ps, key=lambda p: (p['key'], p['t0'])):
        out[p['key']].append({k: p[k] for k in ('mark', 'whisper', 't0', 't1', 'here', 'publish', 'llm')})
    json.dump(out, open(f'{NEW}/llm_missing_v5.json', 'w'), ensure_ascii=False, indent=0)
    report(out)


def goes(x):
    return x['llm'].get('choice') == 'caption'


def report(out):
    marks = json.load(open(f'{NEW}/review_marks_v5.json'))
    xs = [x for v in out.values() for x in v]
    ok = [x for x in xs if 'choice' in x['llm']]
    gone = [x for x in ok if goes(x)]
    print(f'\nmissing marks {len(xs)}, answered {len(ok)}, errors {len(xs) - len(ok)}')
    print('LLM choice:', dict(collections.Counter(x['llm'].get('choice') for x in ok)))
    print(f'could go: {len(gone)} ({len(gone) * 100 // max(1, len(xs))}%), of them confidence >= 0.9:',
          sum((x['llm'].get('confidence') or 0) >= 0.9 for x in gone))
    print('could go by type:', dict(collections.Counter(x['llm'].get('type') for x in gone)))
    long = [x for x in xs if len(x['whisper'].split()) >= 6]
    print(f'long (6+ words) {len(long)}, could go {sum(goes(x) for x in long if "choice" in x["llm"])}')
    # videos left with no marks at all, and passing the gate: could be refined
    clean = []
    for key, ms in marks.items():
        if not ms:
            continue
        left = [m for m in ms if not (m['kinds'] == ['missing'] and any(
            goes(x) and x['mark'] == m for x in out.get(key, []) if 'choice' in x['llm']))]
        if not left and all(x['publish'] for x in out.get(key, [])):
            clean.append(key)
    print('videos with marks', sum(1 for ms in marks.values() if ms), '-> left with none and passing the gate:', len(clean))
    tot = collections.Counter()
    for x in ok:
        for u in (x['llm'].get('usage') or {}, x['llm'].get('usage_transcribe') or {}):
            tot['prompt'] += u.get('prompt_tokens', 0)
            tot['completion'] += u.get('completion_tokens', 0)
    print('tokens', dict(tot))
    rnd = random.Random(20261216)
    sample = rnd.sample(gone, min(SAMPLE, len(gone)))
    lines = ['# 新批次：大模型判“不补”、可以去掉的 missing 标记（抽样）', '',
             '每条点链接从标记前 2 秒开始听。要判断的是：Whisper 听到的这几个词，是否应该收进听写稿。', '']
    for i, x in enumerate(sorted(sample, key=lambda x: x['mark']['start']), 1):
        key = next(k for k, v in out.items() if x in v)
        vid = key.split(':', 1)[1]
        lines += [f"{i}. `{key}` {x['t0']:.1f}s：https://youtu.be/{vid}?t={max(0, int(x['t0']) - 2)}",
                  f"   - Whisper 听到：{x['whisper']}",
                  f"   - 现在这句：{x['here'][:200]}",
                  f"   - 大模型：{x['llm'].get('type')}，置信度 {x['llm'].get('confidence')}，{x['llm'].get('reason')}", '']
    open(f'{NEW}/llm_missing_listen.md', 'w').write('\n'.join(lines))
    print('sample', len(sample), '->', f'{NEW}/llm_missing_listen.md')


if __name__ == '__main__':
    if '--report' in sys.argv:
        report(json.load(open(f'{NEW}/llm_missing_v5.json')))
    else:
        run()
