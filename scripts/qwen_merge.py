"""The merge step (merge.py) with Parakeet instead of MMS_FA's audio fit. merge.score of each side's text is
the share of its words Parakeet heard at the region's time (vote_parakeet.window/found), reusing each
evaluation video's cached parakeet/<vid>.json. The rest of merge.py is unchanged.
Use: import qwen_merge; call qwen_merge.score instead of merge.score; qwen_merge.install() after merge.py
loads parakeet words: qwen_merge.PARAKEET = json words."""
import json
import os
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402
import vote_parakeet as vp  # noqa: E402

PARAKEET = None  # Parakeet's words of the video being merged


def load_parakeet(vid):
    """The video's cached Parakeet words, or None."""
    path = f'/Users/songtao/Projects/dictation-studio-align/eval/parakeet/{vid}.json'
    return json.load(open(path))['words'] if os.path.exists(path) else None


def score(em, spf, t0, t1, text):
    """Like merge.score: how well this text fits the audio at t0-t1. Here: the share of its spoken words
    Parakeet heard at that time. A few Whisper-only words Parakeet also hears are not enough by themselves
    (background words, units written another way), so merge.decide's sw >= FITS is stricter for these
    (FITS_INSERT). em/spf are MMS's (kept for the signature); the region's time is enough."""
    if PARAKEET is None or not text.strip():
        return None
    return vp.found(cc.spoken(text), vp.window(PARAKEET, t0, t1))
