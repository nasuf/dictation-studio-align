"""Dropped marks on both batches, read-only: each dropped mark on prod judged by llm_judge.judge_v2 (the LLM
hears the clip). The current text drops the caption words; the mark can go when the LLM says those words are
not said (choice 'whisper': the removal was right). Against how many the prod has, and a sample with links to
check by ear. Writes nothing to prod.
Calls the paid DashScope API (key from env DASHSCOPE_API_KEY), cached per batch.
Usage: venv/bin/python -I -u scripts/dropped_confirm_batches.py [--report]"""
import collections
import concurrent.futures
import json
import os
import random
import sys

import soundfile as sf

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import llm_judge  # noqa: E402
import text_confirm_batches as tb  # noqa: E402
import vote_parakeet as vp  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align'
WORKERS = 8
SAMPLE = 20


def parakeet_dir(batch, vid):
    for d in (f'{ROOT}/{batch}/batch/parakeet', f'{ROOT}/{batch}/parakeet'):
        if os.path.exists(f'{d}/{vid}.json'):
            return d
    return None


def places():
    """The prod dropped marks that map to a local vote (the removed caption words and what Whisper heard there)."""
    s = json.load(open(tb.STATE))
    new, old = set(json.load(open(tb.NEW_KEYS))), set(json.load(open(tb.OLD_KEYS)))
    out, unmatched = [], []
    for key, v in s.items():
        if v is None or v.get('visibility') != 'private' or v.get('review_log'):
            continue
        batch = 'new' if key in new else 'old'
        vid = key.split(':', 1)[1]
        marks = [m for m in (v.get('marks') or []) if m.get('kinds') == ['dropped']]
        path = f'{ROOT}/{batch}/batch/out_v5/{key.replace(":", "__")}.json'
        pd = parakeet_dir(batch, vid)
        if not marks or not os.path.exists(path) or not pd:
            continue
        o = json.load(open(path))
        votes = [x for x in vp.votes_of(o, json.load(open(f'{pd}/{vid}.json'))['words']) if x['kind'] == 'dropped']
        auto = o['transcript']
        for m in marks:
            hit = [x for x in votes if abs(x['start'] - m['start']) < 0.01]
            if not hit:
                unmatched.append((key, m['start']))
                continue
            x = hit[0]
            t0, t1 = x['start'], max(x['end'], x['start'] + 0.05)
            rows = [k for k, r in enumerate(auto) if r['end'] > t0 - 0.5 and r['start'] < t1 + 0.5] or \
                [max([k for k, r in enumerate(auto) if r['start'] <= t0] or [0])]
            out.append({'key': key, 'batch': batch, 'vid': vid, 'kind': 'dropped', 't0': t0, 't1': t1,
                        'duration': o['duration'], 'caption': x['caption'], 'whisper': x['whisper'], 'parakeet': '',
                        'before': auto[rows[0] - 1]['transcript'] if rows[0] > 0 else '',
                        'here': ' '.join(auto[k]['transcript'] for k in rows),
                        'after': auto[rows[-1] + 1]['transcript'] if rows[-1] + 1 < len(auto) else '',
                        'mark': m})
    if unmatched:
        print('no vote for:', unmatched[:10], f'({len(unmatched)})', flush=True)
    return out


def save(done):
    for batch in ('new', 'old'):
        path = f'{ROOT}/{batch}/dropped_llm.json'
        tmp = f'{path}.tmp'
        json.dump([x for x in done.values() if x['batch'] == batch], open(tmp, 'w'), ensure_ascii=False, indent=0)
        os.replace(tmp, path)


def report(done):
    ok = [x for x in done.values() if 'choice' in x.get('llm', {})]
    err = [x for x in done.values() if 'error' in x.get('llm', {})]
    print(f'places {len(done)}, answered {len(ok)}, errors {len(err)}')
    for batch in ('new', 'old'):
        sel = [x for x in ok if x['batch'] == batch]
        go = [x for x in sel if x['llm'].get('choice') == 'whisper']
        hi = [x for x in go if (x['llm'].get('confidence') or 0) >= 0.9]
        print(f'  {batch}: {len(sel)}, mark can go (removal right) {len(go)}, of them confidence >= 0.9: {len(hi)}')
    tot = collections.Counter()
    for x in ok:
        u = x['llm'].get('usage') or {}
        tot['prompt'] += u.get('prompt_tokens', 0)
        tot['audio'] += (u.get('prompt_tokens_details') or {}).get('audio_tokens', 0)
        tot['completion'] += u.get('completion_tokens', 0)
    print('  tokens', dict(tot))
    # a sample of the marks that would go, to check by ear
    gone = [x for x in ok if x['llm'].get('choice') == 'whisper' and (x['llm'].get('confidence') or 0) >= 0.9]
    rnd = random.Random(20261217)
    sample = rnd.sample(gone, min(SAMPLE, len(gone)))
    lines = ['# dropped 标记抽样：大模型说“这几个词没被说，删除是对的”（置信度 ≥ 0.9）', '',
             '每条链接从标记前 2 秒开始听。要判断的是：被删的这几个词，到底有没有被说。', '']
    for i, x in enumerate(sorted(sample, key=lambda x: x['t0']), 1):
        lines += [f"{i}. `{x['key']}` {x['t0']:.1f}s：https://youtu.be/{x['vid']}?t={max(0, int(x['t0']) - 2)}",
                  f"   - 被删的字幕词：{x['caption'][:120]}",
                  f"   - 大模型听到：{str(x['llm'].get('heard', ''))[:150]}",
                  f"   - 置信度 {x['llm'].get('confidence')}，{x['llm'].get('reason', '')}", '']
    open('/tmp/ds_scripts/dropped_listen.md', 'w').write('\n'.join(lines))
    print('  sample', len(sample), '->', '/tmp/ds_scripts/dropped_listen.md')


def main():
    ps = places()
    done = {}
    for batch in ('new', 'old'):
        path = f'{ROOT}/{batch}/dropped_llm.json'
        if os.path.exists(path):
            for x in json.load(open(path)):
                done[(x['key'], round(x['t0'], 3))] = x
    todo = [p for p in ps if (p['key'], round(p['t0'], 3)) not in done
            or 'error' in done[(p['key'], round(p['t0'], 3))].get('llm', {})]
    print(f'places {len(ps)}, already done {len(done)}, todo {len(todo)}', flush=True)
    by_vid = collections.defaultdict(list)
    for p in todo:
        by_vid[(p['batch'], p['vid'])].append(p)
    import threading
    lock = threading.Lock()

    def one(item):
        (batch, vid), group = item
        wave, sr = sf.read(f'{ROOT}/{batch}/audio/{vid}.wav')
        for p in group:
            p['llm'] = llm_judge.judge_v2({x: p[x] for x in ('key', 'kind', 't0', 't1', 'duration', 'caption',
                                                             'whisper', 'parakeet', 'before', 'here', 'after')},
                                          wave, sr, f'{ROOT}/{batch}/llm_cache_v2')
            with lock:
                done[(p['key'], round(p['t0'], 3))] = p
                save(done)
                print(len(done), len(ps), p['key'], round(p['t0'], 1), p['llm'].get('choice'),
                      p['llm'].get('confidence'), p['llm'].get('error', ''), flush=True)

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one, sorted(by_vid.items())))
    save(done)
    report(done)


if __name__ == '__main__':
    if '--report' in sys.argv:
        done = {}
        for batch in ('new', 'old'):
            path = f'{ROOT}/{batch}/dropped_llm.json'
            if os.path.exists(path):
                for x in json.load(open(path)):
                    done[(x['key'], round(x['t0'], 3))] = x
        report(done)
    else:
        main()
