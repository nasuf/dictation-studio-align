"""P1-1: which review marks Parakeet settles, by the rules measured on the evaluation set (eval_votes.py):
- missing, Parakeet didn't hear Whisper's words either: the text is right without them
- changed, Parakeet heard Whisper's words and not the captions': the change was right, unless the two
  differ only in a contraction ("who'll" / "who will", "kinda" / "kind of"): both ASRs write what they
  expect, not what was said, there
- added, Parakeet heard the words too
dropped and text marks stay (dropped: a quiet second speaker neither ASR hears; text: the times, which
Parakeet doesn't check). settled(vote) says whether a vote (vote_parakeet.votes_of) is settled."""
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402
import vote_parakeet as vp  # noqa: E402

SHORT = {"ll": ['will'], "ve": ['have'], "m": ['am'], "re": ['are'], "d": ['would'], "s": ['is']}
SPOKEN = {'kinda': ['kind', 'of'], 'gonna': ['going', 'to'], 'wanna': ['want', 'to'], 'gotta': ['got', 'to'],
          'ok': ['okay'], "can't": ['can', 'not'], "won't": ['will', 'not'], "ain't": ['is', 'not']}


def expanded(toks):
    out = []
    for t in toks:
        if t in SPOKEN:
            out += SPOKEN[t]
        elif t.endswith("n't"):
            out += [t[:-3], 'not']
        elif "'" in t and t.split("'", 1)[1] in SHORT:
            out += [t.split("'", 1)[0]] + SHORT[t.split("'", 1)[1]]
        else:
            out.append(t)
    return out


def contraction_only(v):
    dc, dw = vp.diff(cc.spoken(v.get('caption', '')), cc.spoken(v.get('whisper', '')))
    return bool(dc or dw) and expanded(dc) == expanded(dw)


def settled(v):
    if v['kind'] == 'missing':
        return v['verdict'] == 'caption'
    if v['kind'] == 'changed':
        return v['verdict'] == 'whisper' and not contraction_only(v)
    if v['kind'] == 'added':
        return v['verdict'] == 'whisper'
    return False
