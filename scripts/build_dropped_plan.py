"""Dropped marks confirmed by the LLM (scripts/dropped_confirm_batches.py: choice 'whisper', confidence >= 0.9),
local: build the plan that removes them from prod, from the state dumped at /tmp/ds_scripts/droppedprod/state.json.
Nothing else changes: no transcript, no other mark, no refined flag, no review_log. A mark is in the plan only
when the prod mark is the local one the LLM judged (same start, end, kinds, detail as review_marks.marks_of on
the local out_v5) and the prod transcript is the local out_v5 transcript the judgment was made on.
Writes /tmp/ds_scripts/droppedprod/plan.json {key: {prev_marks, marks, transcript_sha1, removed, removed_count}}.
Usage: venv/bin/python -I scripts/build_dropped_plan.py"""
import collections
import hashlib
import json
import os
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import review_marks as rm  # noqa: E402
import text_confirm_batches as tb  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align'
DIR = sys.argv[1] if len(sys.argv) > 1 else '/tmp/ds_scripts/droppedprod'


def sha1_of(transcript):
    return hashlib.sha1(json.dumps(transcript, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def quoted(caption):
    """What the mark's detail quotes of the removed caption words (review_marks.q: at most 160 characters)."""
    t = ' '.join(caption.split())
    return f"“{t[:160]}"


def main():
    state = json.load(open(f'{DIR}/state.json'))
    confirmed = json.load(open(f'{DIR}/confirmed.json'))
    new_keys = set(json.load(open(tb.NEW_KEYS)))
    plan, skipped, examples = {}, collections.Counter(), []
    for key, v in sorted(state.items()):
        if v is None:
            skipped['not found'] += 1
            continue
        if v.get('visibility') != 'private' or v.get('review_log'):
            skipped['not private / reviewed'] += 1
            continue
        if str(v.get('is_refined')).lower() == 'true':
            skipped['refined'] += 1
            continue
        batch = 'new' if key in new_keys else 'old'
        path = f'{ROOT}/{batch}/batch/out_v5/{key.replace(":", "__")}.json'
        if not os.path.exists(path) or tb.rows_of(v['transcript']) != tb.rows_of(json.load(open(path))['transcript']):
            skipped['transcript differs from local out_v5'] += 1
            continue
        o = json.load(open(path))
        local = {(round(m['start'], 3), round(m['end'], 3), tuple(m['kinds'])): m
                 for m in rm.marks_of(o) if m['kinds'] == ['dropped']}
        keep, removed = [], []
        for m in v.get('marks') or []:
            k = (round(float(m['start']), 3), round(float(m['end']), 3), tuple(m['kinds']))
            c = confirmed.get(f"{key}@{round(float(m['start']), 3)}")
            l = local.get(k)
            ok = (m.get('kinds') == ['dropped'] and c is not None and l is not None
                  and l['detail'] == (m.get('detail') or '') and quoted(c['caption']) in l['detail'])
            if ok:
                removed.append(m)
                if len(examples) < 3:
                    examples.append({'key': key, 'start': m['start'], 'detail': m.get('detail'),
                                     'confidence': c['confidence'], 'heard': c['heard']})
            else:
                keep.append(m)
        if removed:
            plan[key] = {'prev_marks': v.get('marks') or [], 'marks': keep, 'transcript_sha1': sha1_of(v['transcript']),
                         'auto_transcript': v.get('auto_transcript'), 'removed': removed,
                         'removed_count': len(removed), 'batch': batch,
                         'removed_buckets': [confirmed[f"{key}@{round(float(m['start']), 3)}"].get('bucket')
                                             for m in removed]}
    json.dump(plan, open(f'{DIR}/plan.json', 'w'), ensure_ascii=False)
    n = sum(p['removed_count'] for p in plan.values())
    clean = [k for k, p in plan.items() if not p['marks']]
    print(f'videos in plan {len(plan)}, marks removed {n}, confirmed marks known {len(confirmed)}')
    print('by bucket:', dict(collections.Counter(b for p in plan.values() for b in p['removed_buckets'])))
    print('skipped:', dict(skipped))
    print('by batch:', dict(collections.Counter(p['batch'] for p in plan.values())))
    print(f'videos left with no marks at all: {len(clean)}')
    for e in examples:
        print(json.dumps(e, ensure_ascii=False)[:400])
    print('->', f'{DIR}/plan.json')


if __name__ == '__main__':
    main()
