"""Option 1 (text marks), local: build the plan that rewrites the detail of the text marks whose words the LLM
confirmed (text_confirm_batches.py: llm.matches true), from the prod state dumped at
/tmp/ds_scripts/textprod/text_state.json. Nothing else about a mark changes (start, end, kinds), no mark is
removed, no video is made refined. A video is in the plan only when it is private, nobody reviewed it, it is
unrefined, and its prod transcript equals the local out_v5 one the confirmation was made on.
Writes /tmp/ds_scripts/textprod/text_plan.json {key: {prev_marks, marks, transcript_sha1, changed}}.
Usage: venv/bin/python -I scripts/build_text_plan.py"""
import collections
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import text_confirm_batches as tb  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align'
OUT = '/tmp/ds_scripts/textprod/text_plan.json'
CONFIRMED = ("Words confirmed by ear: these are what is said here. Only the times may be off"
             " ({off} s from where the words were heard).")
CONFIRMED_NO_OFF = "Words confirmed by ear: these are what is said here. Only the times may be off."
PLACED = re.compile(r"^Placed ([\d.]+) s from where the words were heard")


def sha1_of(transcript):
    return hashlib.sha1(json.dumps(transcript, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def main():
    state = json.load(open(tb.STATE))
    confirmed = {}
    for batch in ('new', 'old'):
        path = f'{ROOT}/{batch}/text_llm.json'
        if os.path.exists(path):
            for x in json.load(open(path)):
                if x.get('llm', {}).get('matches') is True:
                    confirmed[(x['key'], round(x['start'], 3), round(x['end'], 3))] = x
    plan, skipped, n_changed, examples = {}, collections.Counter(), 0, []
    new_keys = set(json.load(open(tb.NEW_KEYS)))
    for key, v in state.items():
        if v is None or not any(k[0] == key for k in confirmed):
            continue
        if v.get('visibility') != 'private' or v.get('review_log'):
            skipped['not private / reviewed'] += 1
            continue
        if str(v.get('is_refined')).lower() == 'true':
            skipped['refined'] += 1
            continue
        batch = 'new' if key in new_keys else 'old'
        path = f'{ROOT}/{batch}/batch/out_v5/{key.replace(":", "__")}.json'
        if not os.path.exists(path) or tb.rows_of(json.load(open(path))['transcript']) != tb.rows_of(v['transcript']):
            skipped['transcript differs from local out_v5'] += 1
            continue
        marks = v.get('marks') or []
        new_marks, changed = [], 0
        for m in marks:
            c = confirmed.get((key, round(m['start'], 3), round(m['end'], 3)))
            if m.get('kinds') == ['text'] and c is not None:
                placed = PLACED.match(m.get('detail') or '')
                detail = CONFIRMED.format(off=placed.group(1)) if placed else CONFIRMED_NO_OFF
                if detail != (m.get('detail') or ''):
                    changed += 1
                    if len(examples) < 3:
                        examples.append({'key': key, 'start': m['start'], 'before': m.get('detail'), 'after': detail})
                new_marks.append({**m, 'detail': detail})
            else:
                new_marks.append(m)
        if changed:
            new_marks.sort(key=lambda m: m['start'])
            plan[key] = {'prev_marks': marks, 'marks': new_marks, 'transcript_sha1': sha1_of(v['transcript']),
                         'changed': changed, 'batch': batch}
            n_changed += changed
    json.dump(plan, open(OUT, 'w'), ensure_ascii=False)
    print(f'videos in plan {len(plan)}, marks rewritten {n_changed}, confirmed marks known {len(confirmed)}')
    print('skipped:', dict(skipped))
    print('by batch:', dict(collections.Counter(p['batch'] for p in plan.values())))
    for e in examples:
        print(json.dumps(e, ensure_ascii=False))
    print('->', OUT)


if __name__ == '__main__':
    main()
