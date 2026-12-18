"""Evaluation set: at each place review_marks.py would mark, what the hand-refined transcript has, against
what auto-refine did and what Parakeet says (vote_parakeet.votes_of).
The hand-refined transcript (the truth) at a place: the auto-refined rows over the place's time, and the
stretch of the truth their words match to. Then, with the words only the captions have (dc) and only
Whisper has (dw) there, counted in the truth beyond what the auto rows already have:
- changed / added: 'whisper' when the truth keeps Whisper's words and doesn't bring the captions' back,
  'caption' when it does the opposite, else 'other' (rewritten)
- dropped: 'caption' when the caption words came back, else 'whisper'
- missing: 'whisper' when the truth has the words Whisper heard, else 'caption'
- text: 'same' when the truth has the row's words unchanged, else 'edited'; and whether the row starts
  and ends where the truth's does (within TOL)
Writes eval/votes_eval.json and prints the tables, with the truth heard by ear where it was listened to
(eval/truth_listened.json).
Usage: venv/bin/python -I scripts/eval_votes.py"""
import collections
import difflib
import json
import os
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402
import vote_parakeet as vp  # noqa: E402

EVAL = '/Users/songtao/Projects/dictation-studio-align/eval'
TOL = 0.3
KEEP = 0.8   # share of the words that has to be there to count as kept or brought back


def flat(rows):
    """Tokens, each token's row, and each row's first token."""
    toks, row_of, first = [], [], []
    for r, row in enumerate(rows):
        first.append(len(toks))
        t = cc.spoken(str(row.get('transcript', row.get('text', ''))))
        toks += t
        row_of += [r] * len(t)
    return toks, row_of, first


def present(toks, span):
    """How many of toks are in span, in order."""
    if not toks:
        return 0
    sm = difflib.SequenceMatcher(None, toks, span, autojunk=False)
    return sum(n for _, _, n in sm.get_matching_blocks())


def gold_range(i0, i1, to_gold, n_auto, n_gold):
    """The truth's tokens matching auto tokens i0..i1-1 (with what was edited in between)."""
    p = next((k for k in range(i0, -1, -1) if k in to_gold), None)
    q = next((k for k in range(i1 - 1, n_auto) if k in to_gold), None)
    g0 = 0 if p is None else to_gold[p] + (p < i0)
    g1 = n_gold if q is None else to_gold[q] + (q <= i1 - 1)
    return g0, max(g0, g1)


def truth_of(v, auto, a_toks, a_row, a_first, g_toks, g_row, g_first, gold, to_gold):
    t0, t1 = v['start'], max(v['end'], v['start'] + 0.05)
    rows = [r for r, row in enumerate(auto) if row['end'] > t0 and row['start'] < t1] or \
        [max([r for r, row in enumerate(auto) if row['start'] <= t0] or [0])]
    i0 = a_first[rows[0]]
    i1 = a_first[rows[-1] + 1] if rows[-1] + 1 < len(a_first) else len(a_toks)
    g0, g1 = gold_range(i0, i1, to_gold, len(a_toks), len(g_toks))
    a_span, g_span = a_toks[i0:i1], g_toks[g0:g1]
    kind = v['kind']
    if kind == 'text' or kind == 'speaker':
        same = a_span == g_span
        r = rows[0]
        k = a_first[r]
        timed = None
        if k in to_gold and g_first[g_row[to_gold[k]]] == to_gold[k]:
            last = a_first[r + 1] - 1 if r + 1 < len(a_first) else len(a_toks) - 1
            gr = gold[g_row[to_gold[k]]]
            timed = abs(float(gr['start']) - auto[r]['start']) <= TOL
            if last in to_gold and g_row[to_gold[last]] == g_row[to_gold[k]]:
                timed = timed and abs(float(gr['end']) - auto[r]['end']) <= TOL
        return {'truth': 'same' if same else 'edited', 'timed': timed, 'auto_span': ' '.join(a_span),
                'gold_span': ' '.join(g_span)}
    c, w = cc.spoken(v.get('caption', '')), cc.spoken(v.get('whisper', ''))
    dc, dw = vp.diff(c, w) if kind == 'changed' else (c, w)
    back_c = present(dc, g_span) - present(dc, a_span) >= KEEP * len(dc) if dc else False
    if kind == 'missing':
        has_w = present(dw, g_span) - present(dw, a_span) >= KEEP * len(dw)
        truth = 'whisper' if has_w else 'caption'
    elif kind == 'dropped':
        truth = 'caption' if back_c else 'whisper'
    else:  # changed, added: the auto rows have Whisper's words
        kept_w = present(dw, g_span) >= KEEP * present(dw, a_span) if dw else True
        truth = 'whisper' if kept_w and not back_c else 'caption' if back_c and not kept_w else \
            'caption' if back_c else 'other'
    return {'truth': truth, 'auto_span': ' '.join(a_span), 'gold_span': ' '.join(g_span)}


def main():
    dump = json.load(open(f'{EVAL}/refined_dump.json'))
    out = {}
    for key in json.load(open(f'{EVAL}/keys.json')):
        vid = key.split(':', 1)[1]
        path = f"{EVAL}/out_v4/{key.replace(':', '__')}.json"
        if not os.path.exists(path) or not os.path.exists(f'{EVAL}/parakeet/{vid}.json'):
            continue
        o = json.load(open(path))
        votes = vp.votes_of(o, json.load(open(f'{EVAL}/parakeet/{vid}.json'))['words'])
        auto = o['transcript']
        gold = [g for g in dump[key]['transcript'] if str(g.get('transcript', '')).strip()]
        a_toks, a_row, a_first = flat(auto)
        g_toks, g_row, g_first = flat(gold)
        sm = difflib.SequenceMatcher(None, a_toks, g_toks, autojunk=False)
        to_gold = {i + k: j + k for i, j, n in sm.get_matching_blocks() for k in range(n)}
        out[key] = {'quality': o['quality'], 'votes': [
            {**v, **truth_of(v, auto, a_toks, a_row, a_first, g_toks, g_row, g_first, gold, to_gold)}
            for v in votes]}
    json.dump(out, open(f'{EVAL}/votes_eval.json', 'w'), ensure_ascii=False, indent=0)
    report(listened(out))


def listened(out):
    """The truth heard by ear (eval/truth_listened.json {key@start: {truth, heard}}) where the
    hand-refined transcript was found not to be what was said."""
    path = f'{EVAL}/truth_listened.json'
    over = json.load(open(path)) if os.path.exists(path) else {}
    for key, x in out.items():
        for v in x['votes']:
            o = over.get(f"{key}@{v['start']}")
            if o:
                v['truth'], v['listened'] = o['truth'], o['heard']
    return out


# Where Parakeet says the auto-refined text is right as it is, by kind
AUTO_RIGHT = {'changed': 'whisper', 'dropped': 'whisper', 'missing': 'caption', 'added': 'whisper',
              'text': 'words ok'}
# The truth that means the auto-refined text was right
TRUTH_RIGHT = {'changed': 'whisper', 'dropped': 'whisper', 'missing': 'caption', 'added': 'whisper',
               'text': 'same', 'speaker': 'same'}


def report(out):
    votes = [v for x in out.values() for v in x['votes']]
    print('videos', len(out), 'places', len(votes))
    for kind in ('changed', 'dropped', 'missing', 'added', 'text', 'speaker'):
        vs = [v for v in votes if v['kind'] == kind]
        if not vs:
            continue
        right = sum(v['truth'] == TRUTH_RIGHT[kind] for v in vs)
        print(f'\n{kind}: {len(vs)} places, auto-refine right at {right} ({100 * right / len(vs):.0f}%)')
        table = collections.Counter((v['verdict'], v['truth']) for v in vs)
        for verdict in sorted({a for a, _ in table}):
            print(f'  parakeet {verdict:9}', {t: n for (a, t), n in sorted(table.items()) if a == verdict})
        if kind in ('text', 'speaker'):
            t = collections.Counter((v['verdict'], v['truth'], v['timed']) for v in vs)
            print('  (verdict, words, times within', TOL, 's):', dict(sorted(t.items(), key=str)))
        if kind in AUTO_RIGHT:
            said = [v for v in vs if v['verdict'] == AUTO_RIGHT[kind]]
            ok = sum(v['truth'] == TRUTH_RIGHT[kind] for v in said)
            if said:
                print(f'  parakeet says the text is right: {len(said)}, truly right {ok} ({100 * ok / len(said):.0f}%)')


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--report':
        report(listened(json.load(open(f'{EVAL}/votes_eval.json'))))
    else:
        main()
