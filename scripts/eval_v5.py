"""Compare the v5 pipeline (eval/out_v5: Qwen times, Parakeet merge) with v4 (eval/out_v4: MMS times,
MMS merge) on the hand-refined evaluation videos, plus the two-aligners text-mark (qwen_review_marks).
Per video: sentences; edits per 100 words of each transcript to the hand-refined one; per sentence the row
time off by over 0.3 s / 1 s; text-marked rows (v4: MMS low score; v5: |mms - qwen| > APART) and how many
of those are off. Prints the tables. Usage: venv/bin/python -I scripts/eval_v5.py [KEY ...]"""
import collections
import difflib
import json
import os
import statistics
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import eval_timing as et  # noqa: E402
import eval_votes as ev  # noqa: E402
import qwen_review_marks as qr  # noqa: E402
import review_marks as rm  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'


def edits(a, b):
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != 'equal')


def main():
    keys = sys.argv[1:] or sorted(f[:-5].replace('__', ':', 1) for f in os.listdir(f'{EVAL}/out_v5'))
    if len(keys) == 1 and keys[0].startswith('@'):
        keys = json.load(open(keys[0][1:]))
    dump = json.load(open(f'{EVAL}/refined_dump.json'))
    c = collections.Counter()
    for key in keys:
        o5 = json.load(open(f"{EVAL}/out_v5/{key.replace(':', '__')}.json"))
        q = json.load(open(f"{EVAL}/qwen/{key.replace(':', '__')}.json"))['sentences']
        gold = [g for g in dump[key]['transcript'] if str(g.get('transcript', '')).strip()]
        c['v5', 'sents'] += len(o5['review'])
        c['v5', 'edits'] += edits([t for x in o5['transcript'] for t in __import__('crosscheck_batch').spoken(str(x.get('transcript', '')))], [t for x in gold for t in __import__('crosscheck_batch').spoken(str(x.get('transcript', '')))])
        c['v5', 'words'] += len([t for x in gold for t in __import__('crosscheck_batch').spoken(str(x.get('transcript', '')))])
        a, ar, af = ev.flat([{'transcript': r['text']} for r in o5['review']])
        sm = difflib.SequenceMatcher(None, a, [t for x in gold for t in __import__('crosscheck_batch').spoken(str(x.get('transcript', '')))], autojunk=False)
        tg = {i + d: j + d for i, j, n in sm.get_matching_blocks() for d in range(n)}
        gflat, gr, gf = ev.flat(gold)
        for k, r in enumerate(o5['review']):
            s0 = af[k]
            s1 = (af[k + 1] if k + 1 < len(af) else len(a)) - 1
            if s1 < s0 or s0 not in tg or s1 not in tg:
                continue
            g0, g1 = tg[s0], tg[s1]
            p = gr[g0]
            last = (gf[p + 1] - 1) if p + 1 < len(gf) else len(gflat) - 1
            if gr[g1] != p or gf[p] != g0 or g1 != last:
                continue
            gs, ge = float(gold[p]['start']), float(gold[p]['end'])
            apart = None
            if k < len(q) and q[k] is not None:
                apart = max(abs(o5['review'][k]['spokenStart'] - q[k]['spokenStart']), abs(o5['review'][k]['spokenEnd'] - q[k]['spokenEnd']))
            marked5 = qr.text_marked(r)
            c['v5', 'rows'] += 1
            c['v5', 'marked', marked5] += 1
            rs = et.rows_of([(x['spokenStart'], x['spokenEnd']) for x in o5['review']], o5['duration'])
            off = max(abs(rs[k][0] - gs), abs(rs[k][1] - ge))
            c['v5', 'off', 0.3] += off > 0.3
            c['v5', 'off', 1.0] += off > 1.0
            c['v5', 'marked_off', marked5, 0.3] += off > 0.3
            c['v5', 'marked_off', marked5, 1.0] += off > 1.0
        # v4 rows for the same sentences, by word position (the merge may differ)
        o4 = json.load(open(f"{EVAL}/out_v4/{key.replace(':', '__')}.json"))
        for k, r in enumerate(o4['review']):
            c['v4', 'rows'] += 1
            if k < len(o4['review']):
                c['v4', 'sents'] += 1
        c['v4', 'edits'] += edits([t for x in o4['transcript'] for t in __import__('crosscheck_batch').spoken(str(x.get('transcript', '')))], [t for x in gold for t in __import__('crosscheck_batch').spoken(str(x.get('transcript', '')))])
        c['v4', 'words'] += len([t for x in gold for t in __import__('crosscheck_batch').spoken(str(x.get('transcript', '')))])
    n = c['v5', 'rows']
    print('videos', len(keys), 'v5 sentences compared', n, 'v4 sentences', c['v4', 'sents'])
    for name in ('v4', 'v5'):
        print(f"{name}: edits/100w {100 * c[name, 'edits'] / max(1, c[name, 'words']):.2f}")
    for marked in (True, False):
        n5 = c['v5', 'marked', marked]
        if n5:
            print(f'v5 rows {"text-marked" if marked else "unmarked":12} {n5:5}  '
                  f'off >0.3 {100 * c["v5", "marked_off", marked, 0.3] / n5:.0f}%  >1 {100 * c["v5", "marked_off", marked, 1.0] / n5:.0f}%')


if __name__ == '__main__':
    main()
