"""Option 1 (text marks) on the two batches: for each text mark on prod (private, nobody reviewed, prod
transcript == local out_v5), an LLM hears the row's clip and says whether the row's words are what is said
(eval_text_llm.judge; cache eval/llm_cache_text, shared with the evaluation set). Writes new/text_llm.json and
old/text_llm.json; nothing is written to prod. Resumable.
Local only; calls the paid DashScope API (key from env DASHSCOPE_API_KEY).
Usage: venv/bin/python -I -u scripts/text_confirm_batches.py [--report]"""
import collections
import concurrent.futures
import json
import os
import sys
import threading

import soundfile as sf

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_text_llm as etl  # noqa: E402
import review_marks as rm  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align'
STATE = '/tmp/ds_scripts/textprod/text_state.json'
NEW_KEYS = '/tmp/ds_scripts/v5prod/keys.json'
OLD_KEYS = f'{ROOT}/old/keys_v5.json'
WORKERS = 8


def rows_of(t):
    return [{'start': r['start'], 'end': r['end'], 'transcript': r['transcript']} for r in t]


def places():
    """The prod text marks that can be mapped to a local row, with that row."""
    s = json.load(open(STATE))
    new, old = set(json.load(open(NEW_KEYS))), set(json.load(open(OLD_KEYS)))
    out = []
    for key, v in s.items():
        if v is None or key not in new and key not in old:
            continue
        batch = 'new' if key in new else 'old'
        if v.get('visibility') != 'private' or v.get('review_log'):
            continue
        marks = [m for m in (v.get('marks') or []) if m.get('kinds') == ['text']]
        path = f'{ROOT}/{batch}/batch/out_v5/{key.replace(":", "__")}.json'
        if not marks or not os.path.exists(path):
            continue
        o = json.load(open(path))
        if rows_of(v['transcript']) != rows_of(o['transcript']):
            continue
        local = {(round(m['start'], 3), round(m['end'], 3)): m for m in rm.marks_of(o) if m['kinds'] == ['text']}
        rows = {(round(r['start'], 3), round(r['end'], 3)): r for r in o['review']}
        for m in marks:
            k = (round(m['start'], 3), round(m['end'], 3))
            l, r = local.get(k), rows.get(k)
            # the prod mark must be the local one, not a speaker-name mark, or a row that isn't there any more
            if l is None or r is None or l['detail'] != (m.get('detail') or '') or l['detail'].startswith('Starts with'):
                continue
            out.append({'key': key, 'batch': batch, 'vid': key.split(':', 1)[1], 'i': r['i'], 'start': r['start'],
                        'end': r['end'], 'duration': o['duration'], 'text': r['text'], 'detail': l['detail']})
    return out


def save(done):
    for batch in ('new', 'old'):
        path = f'{ROOT}/{batch}/text_llm.json'
        tmp = f'{path}.tmp'
        json.dump([x for x in done.values() if x['batch'] == batch], open(tmp, 'w'), ensure_ascii=False, indent=0)
        os.replace(tmp, path)


def report(done):
    ok = [x for x in done.values() if 'matches' in x.get('llm', {})]
    err = [x for x in done.values() if 'error' in x.get('llm', {})]
    print(f'places {len(done)}, answered {len(ok)}, errors {len(err)}')
    for batch in ('new', 'old'):
        sel = [x for x in ok if x['batch'] == batch]
        m = sum(x['llm']['matches'] for x in sel)
        print(f'  {batch}: {len(sel)}, words confirmed {m} ({100 * m / max(1, len(sel)):.0f}%), not confirmed {len(sel) - m}')
    c = collections.Counter((x['detail'].split(':')[0] if not x['detail'].startswith('Placed')
                             else 'Placed', bool(x['llm'].get('matches'))) for x in ok)
    print('  by kind of mark (confirmed?):', dict(c))
    tot = collections.Counter()
    for x in ok:
        u = x['llm'].get('usage') or {}
        tot['prompt'] += u.get('prompt_tokens', 0)
        tot['audio'] += (u.get('prompt_tokens_details') or {}).get('audio_tokens', 0)
        tot['completion'] += u.get('completion_tokens', 0)
    print('  tokens', dict(tot))


def main():
    ps = places()
    done = {}
    for batch in ('new', 'old'):
        path = f'{ROOT}/{batch}/text_llm.json'
        if os.path.exists(path):
            for x in json.load(open(path)):
                done[(x['key'], x['i'])] = x
    # a mark whose call failed is asked again on a rerun
    todo = [p for p in ps if (p['key'], p['i']) not in done or 'error' in done[(p['key'], p['i'])].get('llm', {})]
    print(f'places {len(ps)}, already done {len(done)}, todo {len(todo)}', flush=True)
    by_vid = {}
    for p in todo:
        by_vid.setdefault((p['batch'], p['vid']), []).append(p)
    lock = threading.Lock()

    def one(item):
        (batch, vid), group = item
        wave, sr = sf.read(f'{ROOT}/{batch}/audio/{vid}.wav')
        for p in group:
            p['llm'] = etl.judge(p, wave, sr)
            with lock:
                done[(p['key'], p['i'])] = p
                n = len(done)
                save(done)
                if n % 25 == 0:
                    print(f'{n}/{len(ps)}', flush=True)

    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one, sorted(by_vid.items())))
    save(done)
    report(done)


if __name__ == '__main__':
    if '--report' in sys.argv:
        done = {}
        for batch in ('new', 'old'):
            path = f'{ROOT}/{batch}/text_llm.json'
            if os.path.exists(path):
                for x in json.load(open(path)):
                    done[(x['key'], x['i'])] = x
        report(done)
    else:
        main()
