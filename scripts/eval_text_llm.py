"""P2-1 (text marks) by ear: for each text mark in the evaluation set, an LLM hears the clip and says whether
the row's words are what is said in it. When they are, the problem is the time only (the words are right,
they're just placed wrong), and the mark can stay but doesn't need a human to check the words; when they
aren't, the words are wrong and it does. Against the hand-refined truth (eval_votes.truth_of): 'same' => the
words are right, 'edited' => they're not. Local only; calls the paid DashScope API (key from env
DASHSCOPE_API_KEY), cached in eval/llm_cache_text. Writes eval/text_llm_eval.json.
Usage: venv/bin/python -I scripts/eval_text_llm.py [limit]"""
import concurrent.futures
import difflib
import hashlib
import json
import os
import sys
import time

import requests
import soundfile as sf

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_votes as ev  # noqa: E402
import llm_judge as lj  # noqa: E402
import review_marks as rm  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'
CACHE = f'{EVAL}/llm_cache_text'
RESULT = f'{EVAL}/text_llm_eval.json'
WORKERS = 4

SYSTEM = ("You check dictation transcripts of videos against the audio. You get a short clip and one row of a "
          "transcript. Listen carefully; the transcript may be wrong. Reply with JSON only.")
QUESTION = ("A transcript row is: {t}\n"
            "Is this row's text exactly what is said in the clip (allowing it to start or end in the middle of a "
            "word)? Reply with JSON only: "
            '{{"matches": true | false, "heard": "what is said in the clip", "confidence": 0.0 to 1.0, '
            '"reason": "one short sentence"}}')


def parse(text):
    import re
    m = re.search(r'\{.*\}', text, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if not isinstance(d.get('matches'), bool):
        return None
    try:
        d['confidence'] = float(d.get('confidence'))
    except (TypeError, ValueError):
        d['confidence'] = None
    return d


def call(text, audio_b64):
    body = {'model': lj.MODEL, 'stream': True, 'stream_options': {'include_usage': True}, 'modalities': ['text'],
            'messages': [{'role': 'system', 'content': SYSTEM},
                         {'role': 'user', 'content': [
                             {'type': 'input_audio', 'input_audio': {'data': f'data:;base64,{audio_b64}', 'format': 'wav'}},
                             {'type': 'text', 'text': text}]}]}
    r = requests.post(lj.URL, json=body, stream=True, timeout=(10, 30),
                      headers={'Authorization': f"Bearer {os.environ['DASHSCOPE_API_KEY']}"})
    if r.status_code != 200:
        raise RuntimeError(f'HTTP {r.status_code}: {r.text[:300]}')
    out, usage = '', None
    for line in r.iter_lines():
        if not line.startswith(b'data: ') or line == b'data: [DONE]':
            continue
        d = json.loads(line[6:])
        for c in d.get('choices') or []:
            out += (c.get('delta') or {}).get('content') or ''
        usage = d.get('usage') or usage
    return out, usage


def judge(row, wave, sr):
    """row: {key, i, start, end, duration, text}. Returns the answer with 'heard' and usage."""
    t0, t1 = row['start'], row['end']
    a, b = max(0.0, t0 - lj.PAD), min(row['duration'], t1 + lj.PAD)
    if b - a > lj.MAX_CLIP:
        mid = (a + b) / 2
        a, b = mid - lj.MAX_CLIP / 2, mid + lj.MAX_CLIP / 2
    key = hashlib.sha1(json.dumps([row['key'], row['i'], round(t0, 2), round(t1, 2), row['text'], lj.MODEL]).encode()).hexdigest()[:16]
    path = f'{CACHE}/{key}.json'
    if os.path.exists(path):
        return json.load(open(path))
    audio = lj.clip_b64(wave, sr, a, b)
    text = QUESTION.format(t=lj.q(row['text']))
    err = None
    for attempt in range(lj.ATTEMPTS):
        try:
            raw, usage = call(text, audio)
            ans = parse(raw)
            if ans:
                out = {**ans, 'raw': raw, 'usage': usage, 'clip': [round(a, 2), round(b, 2)], 'model': lj.MODEL}
                os.makedirs(CACHE, exist_ok=True)
                json.dump(out, open(path, 'w'), ensure_ascii=False)
                return out
            err = f'unparsed: {raw[:200]}'
        except (requests.RequestException, RuntimeError, json.JSONDecodeError) as e:
            err = f'{type(e).__name__}: {e}'[:300]
        time.sleep(2 * (attempt + 1))
    return {'error': err}


def places(limit=None):
    """The text marks with their rows, the audio, and the truth (same => words right, edited => wrong)."""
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
            v = {'kind': 'text', 'start': r['start'], 'end': r['end'], 'text': r['text']}
            t = ev.truth_of(v, auto, a_toks, a_row, a_first, g_toks, g_row, g_first, gold, to_gold)
            out.append({'key': key, 'vid': vid, 'i': r['i'], 'start': r['start'], 'end': r['end'],
                        'duration': o['duration'], 'text': r['text'], 'truth': t['truth'], 'timed': t['timed'],
                        'which': 'off' if r['off'] is not None and r['off'] > 1.5 else 'low_heard'})
    return out[:limit] if limit else out


def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else None
    ps = places(limit)
    by_vid = {}
    for p in ps:
        by_vid.setdefault(p['vid'], []).append(p)

    def one_vid(vid, group):
        wave, sr = sf.read(f'{EVAL}/audio/{vid}.wav')
        for p in group:
            p['llm'] = judge(p, wave, sr)
        return group

    done = json.load(open(RESULT)) if os.path.exists(RESULT) else []
    have = {(x['key'], x['i']) for x in done}
    todo = [p for p in ps if (p['key'], p['i']) not in have]
    print(f'already done {len(done)}, todo {len(todo)}', flush=True)
    by_vid = {}
    for p in todo:
        by_vid.setdefault(p['vid'], []).append(p)
    vids = sorted(by_vid.items())
    for idx, (vid, group) in enumerate(vids):
        try:
            wave, sr = sf.read(f'{EVAL}/audio/{vid}.wav')
            for p in group:
                p['llm'] = judge(p, wave, sr)
                done.append(p)
        except Exception as e:
            print('vid error', vid, type(e).__name__, str(e)[:100], flush=True)
        print(f'{len(done)}/{len(ps)} ({idx + 1}/{len(vids)} vids)', flush=True)
        json.dump(done, open(RESULT, 'w'), ensure_ascii=False, indent=0)
    json.dump(done, open(RESULT, 'w'), ensure_ascii=False, indent=0)
    report(done)


def report(rows):
    ok = [x for x in rows if 'matches' in x.get('llm', {})]
    err = [x for x in rows if 'error' in x.get('llm', {})]
    print(f'\ntext marks {len(rows)}, answered {len(ok)}, errors {len(err)}')
    import collections
    print('truth:', dict(collections.Counter(x['truth'] for x in rows)))
    # the point: does matches == (truth == same)?
    n_same = sum(x['truth'] == 'same' for x in ok)
    n_match = sum(x['llm']['matches'] for x in ok)
    right = sum((x['truth'] == 'same') == x['llm']['matches'] for x in ok)
    print(f'truth same {n_same}, LLM matches {n_match}, agree {right}/{len(ok)} ({100 * right / len(ok):.0f}%)')
    for conf in (0.9, 0.8, 0.0):
        sel = [x for x in ok if (x['llm'].get('confidence') or 0) >= conf]
        if not sel:
            continue
        right = sum((x['truth'] == 'same') == x['llm']['matches'] for x in sel)
        print(f'  confidence >= {conf}: {len(sel)}, agree {right}/{len(sel)} ({100 * right / len(sel):.0f}%)')
    # the useful number: of the ones the LLM says "words are right" (matches), how often is that true?
    said_match = [x for x in ok if x['llm']['matches']]
    good = sum(x['truth'] == 'same' for x in said_match)
    print(f'\nLLM says words right (matches): {good}/{len(said_match)} correct')
    for which in ('off', 'low_heard'):
        sel = [x for x in ok if x['which'] == which]
        if not sel:
            continue
        sm = [x for x in sel if x['llm']['matches']]
        print(f'  {which}: truth same {sum(x["truth"] == "same" for x in sel)}/{len(sel)}, '
              f'LLM matches {len(sm)}, of those correct {sum(x["truth"] == "same" for x in sm)}/{len(sm) or 1}')
    # disagreements to check by ear
    disag = [x for x in ok if (x['truth'] == 'same') != x['llm']['matches']]
    print('\ndisagreements to check by ear:', len(disag))
    for x in disag[:15]:
        print(f"  {x['key'].split(':')[1]} {x['start']:.1f}s truth {x['truth']} llm matches {x['llm']['matches']} "
              f"conf {x['llm'].get('confidence')} | {x['text'][:50]}")
    u = [x['llm']['usage'] for x in ok if x['llm'].get('usage')]
    if u:
        import collections
        tot = collections.Counter()
        for x in u:
            tot['prompt'] += x.get('prompt_tokens', 0)
            tot['audio'] += (x.get('prompt_tokens_details') or {}).get('audio_tokens', 0)
            tot['completion'] += x.get('completion_tokens', 0)
        print('tokens', dict(tot), 'per mark', {k: round(v / len(u)) for k, v in tot.items()})


if __name__ == '__main__':
    if '--report' in sys.argv:
        report(json.load(open(RESULT)))
    else:
        main()
