"""The text-mark rule and quality gate for v5 (Qwen times, no MMS score), set on the 228 evaluation videos
(P2). A row of ROW_WORDS+ words is text-marked when Qwen put it over OFF seconds from where Whisper heard it,
or when both Parakeet (PHEARD) and Whisper (HEARD) heard little of its words there. Of 13.8k rows, 273
marked, 34% had wrong words or a time > 1 s off (v4's MMS low-score rule: 114 marked, 28%).
A video is published as is only when the captions agree with Whisper (AGREEMENT) and at most MARKED_SHARE
of its rows are text-marked: that holds 10 of 228 videos, 6 of them with many errors (v4's gate: 12, 7).
Usage: import qwen_review_marks as qr; qr.text_marked(row), qr.publish(quality)"""

ROW_WORDS = 4
OFF = 1.5            # seconds between Qwen's spoken range and Whisper's anchor
PHEARD, HEARD = 0.7, 0.7
AGREEMENT, MARKED_SHARE = 0.9, 0.1


def text_marked(r):
    """r: a review row with 'off' (None without an anchor), 'heard' and 'pheard' (None without Parakeet)."""
    if len(r['text'].split()) < ROW_WORDS:
        return False
    if r['off'] is not None and r['off'] > OFF:
        return True
    return r.get('pheard') is not None and r['pheard'] < PHEARD and r['heard'] < HEARD


def publish(quality):
    return quality['agreement'] >= AGREEMENT and quality['text_marked_share'] <= MARKED_SHARE
