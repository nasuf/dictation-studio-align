"""P1-1 trial: at each place review_marks.py marks, which side Parakeet (batch/parakeet) agrees with.
Rebuilds the marks the way review_marks.marks_of does, keeping what each came from, and compares the words
that differ between the captions and Whisper with what Parakeet heard around that time:
- changed: the caption words replaced vs Whisper's words -> 'whisper' (the change was right), 'caption'
- dropped: the caption words removed -> 'whisper' (Parakeet doesn't hear them either), 'caption'
- missing / added: Whisper's words the text lacks -> 'whisper' (said: the text should have them), 'caption'
- text (a row fitting the audio badly): 'words ok' when Parakeet heard the row's words there
Anything else is 'unsure'. Writes new/vote_parakeet.json {key: [{kind, verdict, ...}]} and prints totals.
Usage: venv/bin/python -I scripts/vote_parakeet.py"""
import collections
import difflib
import json
import os
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402
import review_marks as rm  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align/new'
PAD = 0.3           # seconds of Parakeet's words taken either side of a place
YES, NO = 0.8, 0.34  # share of the words Parakeet heard, for 'heard' and 'not heard'


def window(words, t0, t1, pad=PAD):
    return [t for w in words if w['end'] > t0 - pad and w['start'] < t1 + pad for t in cc.spoken(w['word'])]


def found(toks, heard):
    """Share of toks Parakeet heard, in order."""
    if not toks:
        return None
    sm = difflib.SequenceMatcher(None, toks, heard, autojunk=False)
    return sum(n for _, _, n in sm.get_matching_blocks()) / len(toks)


def diff(c, w):
    """The tokens only the captions have, and those only Whisper has."""
    sm = difflib.SequenceMatcher(None, c, w, autojunk=False)
    dc, dw = [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op != 'equal':
            dc += c[i1:i2]
            dw += w[j1:j2]
    return dc, dw


def verdict(fc, fw):
    """fc, fw: how much of the caption-only and the Whisper-only words Parakeet heard (None: there are none)."""
    if fc is None and fw is None:
        return 'unsure'
    # Only one side has words of its own: Parakeet hearing them or not decides
    if fc is None:
        return 'whisper' if fw >= YES else 'caption' if fw <= NO else 'unsure'
    if fw is None:
        return 'caption' if fc >= YES else 'whisper' if fc <= NO else 'unsure'
    c_yes, c_no = fc is not None and fc >= YES, fc is None or fc <= NO
    w_yes, w_no = fw is not None and fw >= YES, fw is None or fw <= NO
    if c_yes and w_no:
        return 'caption'
    if w_yes and c_no:
        return 'whisper'
    return 'unsure'


def votes_of(o, words):
    out = []
    for r in o['review']:
        if rm.text_marked(r):
            f = found(cc.spoken(r['text']), window(words, r['spokenStart'], r['spokenEnd']))
            out.append({'kind': 'text', 'start': r['start'], 'end': r['end'], 'heard': round(f, 2) if f is not None else None,
                        'verdict': 'words ok' if f is not None and f >= 0.9 else 'unsure', 'text': r['text']})
        m = rm.SPEAKER.match(r['text'])
        if m and not rm.NOT_NAME.match(m.group(1)):
            out.append({'kind': 'speaker', 'start': r['start'], 'end': r['end'], 'verdict': 'unsure', 'text': r['text']})
    for m in o['merge']:
        t1 = m['t1'] if m['t1'] is not None else m['t0'] + 1
        c, w = cc.spoken(m['ctext']), cc.spoken(m['wtext'])
        heard = window(words, m['t0'], t1)
        if m['side'] == 'whisper' and m['nc'] == 0:
            if len(m['wtext'].split()) >= rm.ADDED_WORDS:
                fw = found(w, heard)
                out.append({'kind': 'added', 'start': m['t0'], 'end': t1, 'fw': fw, 'verdict': verdict(None, fw),
                            'whisper': m['wtext']})
        elif m['side'] in ('whisper', 'drop'):
            dc, dw = diff(c, w) if m['side'] == 'whisper' else (c, [])
            fc, fw = found(dc, heard), found(dw, heard)
            out.append({'kind': 'changed' if m['side'] == 'whisper' else 'dropped', 'start': m['t0'], 'end': t1, 'fc': fc,
                        'fw': fw, 'verdict': verdict(fc, fw), 'caption': m['ctext'], 'whisper': m['wtext']})
        else:
            for u in m.get('unmatched') or []:
                if len(u['text'].split()) >= rm.MISSING_WORDS and u['conf'] >= rm.MISSING_SURE \
                        and not rm.SPONSOR.search(u['text']) and not rm.written_otherwise(u, o['review']):
                    fw = found(cc.spoken(u['text']), window(words, u['t0'], u['t1']))
                    out.append({'kind': 'missing', 'start': u['t0'], 'end': u['t1'], 'fw': fw, 'verdict': verdict(None, fw),
                                'whisper': u['text']})
    return out


def main():
    marks = json.load(open(f'{ROOT}/review_marks.json'))
    out, count, missing_asr = {}, collections.Counter(), []
    for key in sorted(marks):
        vid = key.split(':', 1)[1]
        path = f'{ROOT}/batch/parakeet/{vid}.json'
        if not os.path.exists(path):
            missing_asr.append(key)
            continue
        o = json.load(open(f"{ROOT}/batch/out_v5/{key.replace(':', '__')}.json"))
        out[key] = votes_of(o, json.load(open(path))['words'])
        for v in out[key]:
            count[v['kind'], v['verdict']] += 1
    json.dump(out, open(f'{ROOT}/vote_parakeet.json', 'w'), ensure_ascii=False, indent=0)
    expected = sum(len(marks[k]) for k in out)
    print('videos', len(out), 'places', sum(map(len, out.values())), 'marks in review_marks.json', expected,
          'no Parakeet yet', len(missing_asr))
    for kind in ('changed', 'dropped', 'missing', 'added', 'text', 'speaker'):
        row = {v: n for (k, v), n in count.items() if k == kind}
        if row:
            print(f'{kind:8}', sum(row.values()), row)


if __name__ == '__main__':
    main()
