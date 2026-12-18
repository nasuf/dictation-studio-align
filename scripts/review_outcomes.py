"""What the review did at each review mark: compares what auto-refine wrote (auto_transcript) with the
transcript after the review, at the rows the mark was on. Words are matched across the two transcripts,
so rows merged or split since don't hide the edits.
Each mark gets outcomes, any of: accepted (nothing changed there), text (words changed), resplit (the
rows there were merged or split), time (a row there starts or ends somewhere else, by more than TIME_TOL).
Input: a JSON dump {key: {auto_transcript, transcript, review_log}} (scripts/dump_review_log.py in the
service container). Usage: venv/bin/python -I scripts/review_outcomes.py DUMP.json [OUT.json]"""
import collections
import difflib
import json
import re
import sys

TIME_TOL = 0.1


def tokens(rows):
    """[(word, row index)] with words lowercased, without punctuation."""
    out = []
    for r, row in enumerate(rows):
        for w in str(row['transcript']).split():
            w = re.sub(r"[^\w']", '', w.lower())
            if w:
                out.append((w, r))
    return out


def rows_of(mark, rows):
    """The rows a mark is on: those it overlaps, else the last one starting before it (as the editor does)."""
    got = [r for r, row in enumerate(rows)
           if min(row['end'], max(mark['end'], mark['start'] + 0.01)) - max(row['start'], mark['start']) > 0]
    if got or not rows:
        return got
    after = next((r for r, row in enumerate(rows) if row['start'] > mark['start']), len(rows))
    return [max(0, after - 1)]


def outcomes(mark, auto, final):
    a, f = tokens(auto), tokens(final)
    sm = difflib.SequenceMatcher(None, [w for w, _ in a], [w for w, _ in f], autojunk=False)
    to_final = {i + k: j + k for i, j, n in sm.get_matching_blocks() for k in range(n)}
    rows = rows_of(mark, auto)
    idx = [i for i, (_, r) in enumerate(a) if r in rows]
    found = set()
    mapped = [to_final.get(i) for i in idx]
    if None in mapped or (mapped and max(mapped) - min(mapped) + 1 != len(mapped)):
        found.add('text')
    for r in rows:
        own = [i for i in idx if a[i][1] == r]
        if not own or own[0] not in to_final or own[-1] not in to_final:
            continue
        first, last = to_final[own[0]], to_final[own[-1]]
        fr = f[first][1]
        if f[last][1] != fr or (first > 0 and f[first - 1][1] == fr) or (last + 1 < len(f) and f[last + 1][1] == fr):
            found.add('resplit')
        elif abs(final[fr]['start'] - auto[r]['start']) > TIME_TOL or abs(final[fr]['end'] - auto[r]['end']) > TIME_TOL:
            found.add('time')
    return sorted(found) or ['accepted']


def main():
    dump = json.load(open(sys.argv[1]))
    out, count = {}, collections.Counter()
    for key, v in dump.items():
        auto, final = v['auto_transcript'], v['transcript']
        out[key] = [{**m, 'outcomes': outcomes(m, auto, final)} for m in v['review_log']]
        for m in out[key]:
            for kind in m.get('kinds') or []:
                for o in m['outcomes']:
                    count[kind, o] += 1
    if len(sys.argv) > 2:
        json.dump(out, open(sys.argv[2], 'w'), ensure_ascii=False)
    for kind in sorted({k for k, _ in count}):
        print(kind, {o: n for (k, o), n in sorted(count.items()) if k == kind})


if __name__ == '__main__':
    main()
