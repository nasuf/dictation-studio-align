"""P2-1 on the evaluation set: Montreal Forced Aligner (MFA 3.4, english_us_arpa) in place of Qwen3-ForcedAligner.
Each video is cut into the same windows qwen_align_sentences uses (Whisper anchors, ~50 s), one MFA utterance per
window, one speaker per video. MFA's words are matched to each sentence's words by text, then the same overlap fix
and PAD as qwen_align_sentences. The boundary error against the hand-refined transcript is measured as in P2-3:
rows whose words all map to one gold row, error = max(|start - gold start|, |end - gold end|), v5 (stored, Qwen)
vs MFA on the same rows. Local only; MFA runs from its own conda env.
Usage: venv/bin/python -I scripts/eval_mfa.py prepare [N] | align | report"""
import difflib
import json
import os
import shutil
import subprocess
import sys

import numpy as np
import soundfile as sf

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_votes as ev  # noqa: E402
import qwen_align_sentences as qa  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'
CORPUS, OUT = '/tmp/mfa_corpus', '/tmp/mfa_out'
MFA = '/opt/anaconda3/envs/mfa/bin/mfa'
PLAN = f'{EVAL}/mfa_plan.json'
RESULT = f'{EVAL}/mfa_eval.json'
MAX_WORD = float(os.environ.get('MFA_MAX_WORD', '0'))  # >0: a word longer than this ends there (MFA stretches the
# last word over music or noise after it)


def keys(n=None):
    dump = json.load(open(f'{EVAL}/refined_dump.json'))
    out = []
    for f in sorted(os.listdir(f'{EVAL}/out_v5')):
        key = f[:-5].replace('__', ':', 1)
        if key in dump and os.path.exists(f"{EVAL}/audio/{key.split(':', 1)[1]}.wav"):
            out.append(key)
    return out[:n] if n else out


def prepare(n=None):
    """One directory per video (the speaker), one wav + .lab per window. Writes the plan: per video, its windows
    (t0, t1, sentence ids)."""
    shutil.rmtree(CORPUS, ignore_errors=True)
    plan = {}
    for key in keys(n):
        vid = key.split(':', 1)[1]
        o = json.load(open(f"{EVAL}/out_v5/{key.replace(':', '__')}.json"))
        texts = [r['transcript'] for r in o['transcript']]
        anchor = [r.get('anchor') for r in o['review']]
        wave, sr = sf.read(f'{EVAL}/audio/{vid}.wav')
        os.makedirs(f'{CORPUS}/{vid}')
        wins = []
        for n_, (t0, t1, ids) in enumerate(qa._windows(texts, anchor, None, o['duration'])):
            text = ' '.join(texts[k] for k in ids).strip()
            if not text:
                continue
            name = f'{vid}_{n_:03d}'
            sf.write(f'{CORPUS}/{vid}/{name}.wav', wave[int(t0 * sr):int(t1 * sr)], sr)
            open(f'{CORPUS}/{vid}/{name}.lab', 'w').write(text)
            wins.append((name, t0, t1, ids))
        plan[key] = wins
    json.dump(plan, open(PLAN, 'w'))
    print('videos', len(plan), 'windows', sum(map(len, plan.values())))


def align():
    shutil.rmtree(OUT, ignore_errors=True)
    cmd = [MFA, 'align', CORPUS, 'english_us_arpa', 'english_us_arpa', OUT, '--output_format', 'json',
           '--clean', '--overwrite', '-j', '8', '--beam', '100', '--retry_beam', '400']
    print(' '.join(cmd), flush=True)
    sys.exit(subprocess.run(cmd).returncode)


def mfa_words(vid, name):
    p = f'{OUT}/{vid}/{name}.json'
    if not os.path.exists(p):
        return None
    tiers = json.load(open(p))['tiers']
    return [(s, min(e, s + MAX_WORD) if MAX_WORD else e, w) for s, e, w in tiers['words']['entries']
            if w and w not in ('<eps>', '')]


def rows_of(key, wins, o):
    """Per-sentence rows like qwen_align_sentences.align, from MFA's words. Also how many sentences fell back to
    the Whisper anchor (MFA had nothing for them)."""
    vid = key.split(':', 1)[1]
    texts = [r['transcript'] for r in o['transcript']]
    anchor = [r.get('anchor') for r in o['review']]
    per = [None] * len(texts)
    for name, t0, t1, ids in wins:
        got_words = mfa_words(vid, name)
        if not got_words:
            continue
        words, owner = [], []
        for k in ids:
            for w in texts[k].split():
                if qa.norm(w):
                    words.append(w)
                    owner.append(k)
        sm = difflib.SequenceMatcher(None, [qa.norm(w) for w in words], [qa.norm(w) for _, _, w in got_words],
                                     autojunk=False)
        at = {a + d: got_words[b + d] for a, b, n in sm.get_matching_blocks() for d in range(n)}
        for k in ids:
            got = [at[i] for i in range(len(words)) if owner[i] == k and i in at]
            if got:
                per[k] = (t0 + got[0][0], t0 + got[-1][1])
    missing = sum(p is None for p in per)
    for k in range(len(texts)):
        if per[k] is None:
            per[k] = (anchor[k] if anchor[k] else (per[k - 1][1], per[k - 1][1] + 1) if k > 0 else (0.0, 1.0))
    s = [p[0] for p in per]
    e = [p[1] for p in per]
    for k in range(1, len(s)):
        if s[k] < e[k - 1]:
            s[k] = e[k - 1]
            e[k] = max(e[k], s[k] + 0.05)
    start = [max(0.0, s[0] - qa.PAD)] + [min(e[k - 1] + qa.PAD, s[k]) for k in range(1, len(s))]
    end = start[1:] + [min(o['duration'], e[-1] + qa.PAD)]
    return list(zip(start, end)), missing


def report():
    plan = json.load(open(PLAN))
    dump = json.load(open(f'{EVAL}/refined_dump.json'))
    rows, fell, total = [], 0, 0
    for key, wins in plan.items():
        o = json.load(open(f"{EVAL}/out_v5/{key.replace(':', '__')}.json"))
        auto = o['transcript']
        mfa, missing = rows_of(key, wins, o)
        fell += missing
        total += len(auto)
        gold = [g for g in dump[key]['transcript'] if str(g.get('transcript', '')).strip()]
        a_toks, a_row, a_first = ev.flat(auto)
        g_toks, g_row, g_first = ev.flat(gold)
        sm = difflib.SequenceMatcher(None, a_toks, g_toks, autojunk=False)
        to_gold = {i + k: j + k for i, j, n in sm.get_matching_blocks() for k in range(n)}
        for r_i, r in enumerate(auto):
            k0 = a_first[r_i]
            last = a_first[r_i + 1] - 1 if r_i + 1 < len(a_first) else len(a_toks) - 1
            if k0 not in to_gold or last not in to_gold or last < k0 or g_row[to_gold[k0]] != g_row[to_gold[last]]:
                continue
            gi = g_row[to_gold[k0]]
            g = gold[gi]
            g0, g1 = float(g['start']), float(g['end'])
            g_last = g_first[gi + 1] - 1 if gi + 1 < len(g_first) else len(g_toks) - 1
            m0, m1 = mfa[r_i]
            # exact: the auto row is the whole gold row (same first and last word), not a part of a longer one
            rows.append({'key': key, 'r': r_i, 'exact': to_gold[k0] == g_first[gi] and to_gold[last] == g_last,
                         'v5': max(abs(r['start'] - g0), abs(r['end'] - g1)),
                         'mfa': max(abs(m0 - g0), abs(m1 - g1)),
                         'v5_start': abs(r['start'] - g0), 'mfa_start': abs(m0 - g0)})
    json.dump(rows, open(RESULT, 'w'))
    print(f'videos {len(plan)}, sentences {total}, MFA had nothing for {fell} ({100 * fell / max(1, total):.1f}%), '
          f'compared {len(rows)}')
    if os.environ.get('MFA_EXACT'):
        rows = [x for x in rows if x['exact']]
        print('exact rows only (same first and last word as the gold row):', len(rows))
    for name in ('v5', 'mfa', 'v5_start', 'mfa_start'):
        a = np.array([x[name] for x in rows])
        print(f'{name:9} >0.3s {100 * (a > 0.3).mean():5.1f}%  >1s {100 * (a > 1).mean():5.1f}%  '
              f'median {np.median(a):.2f}  p90 {np.percentile(a, 90):.2f}')
    better = sum(x['mfa'] < x['v5'] - 0.05 for x in rows)
    worse = sum(x['mfa'] > x['v5'] + 0.05 for x in rows)
    print(f'per sentence: MFA better {better}, worse {worse}, same (±0.05 s) {len(rows) - better - worse}')
    ks = sorted({x['key'] for x in rows})
    for h, half in (('A', set(ks[0::2])), ('B', set(ks[1::2]))):
        sel = [x for x in rows if x['key'] in half]
        if sel:
            print(f"half {h}: {len(sel)} sentences, >1s v5 {100 * np.mean([x['v5'] > 1 for x in sel]):.1f}% "
                  f"-> mfa {100 * np.mean([x['mfa'] > 1 for x in sel]):.1f}%, median v5 "
                  f"{np.median([x['v5'] for x in sel]):.2f} -> mfa {np.median([x['mfa'] for x in sel]):.2f}")


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'prepare':
        prepare(int(sys.argv[2]) if len(sys.argv) > 2 else None)
    elif cmd == 'align':
        align()
    else:
        report()
