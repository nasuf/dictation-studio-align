"""Caption text without what isn't spoken: credits, sound notes, the channel's filters, speaker labels
("Neil:", "(Emily)", ">>") and bracketed text Whisper didn't hear ("(Video)", "[Narrator]").
Bracketed asides that are spoken ("(don't you love that name?)") stay."""
import difflib
import re

TURN = ''  # left where a speaker label was: a change of speaker
CREDIT = re.compile(r'^(Transcriber|Translator|Reviewer|Subtitles? by|Captions? by|Accessibility provided by)\b', re.I)
SOUND = r'laugh\w*|applause|music|cheer\w*|sigh\w*|chuckl\w*|gasp\w*|inaudible|crosstalk|sounds? of|noises?'
NOTE = re.compile(rf'[\[(][^\[\]()]*\b(?:{SOUND})\b[^\[\]()]*[\])]|♪+[^♪\n]*♪+|♪', re.I)
# BBC captions write sounds in capitals without brackets: "CHEERING AND APPLAUSE", "PHONE BUZZES"
CAPS_NOTE = re.compile(r'\b(?:[A-Z]{2,} ){0,3}(?:LAUGH\w*|APPLAUSE|CHEER\w*|BEEP\w*|BUZZ\w*|MUSIC|SIGH\w*|GASP\w*)(?: [A-Z]{2,}){0,2}\b')
# Where a label can start: a line, a sentence, a bracket
B = r'''(?:^|(?<=[.?!…] )|(?<=[.?!…]["'”’] )|(?<=[)\]] )|(?<=[(\[]))'''
NAME = r"[A-Z][\w.'’-]*(?: [A-Z][\w.'’-]*){0,2}"
LABEL = re.compile(rf"{B}(?P<name>{NAME})(?: ?\([^()\n]*\))?:(?=\s|$)", re.M)
DASH = re.compile(rf'''{B}-(?!-)(?:[ \t]+|(?=[A-Z(\[“"]))''', re.M)
# A bracket not glued to a word or another bracket ("501(c)(3)s"), over at most three caption lines
IN = r'[^\[\]()\n]*(?:\n[^\[\]()\n]*){0,2}'
BRACKET = re.compile(rf'(?<![\w)\]])(?:\({IN}\)|\[{IN}\])(?![\w(\[])')
AT_START = re.compile(r'''(?:^|\n|[.?!…)\]]["'”’]? )$''')
SENT_START = re.compile(rf'''(?:^|[.?!…)\]]["'”’]?|{TURN})$''')
TITLE = re.compile(r'(?:Dr|Prof|Professor|Mr|Mrs|Ms|Sir|Dame)\b')
# On-screen text ("[Text] Twenty years ago, ...", "[Logo] StoryCorps"), which runs on over the next lines
# Formatting tags some caption files carry ("<i>along with</i>")
HTML = re.compile(r'</?(?:i|b|u|font)\b[^<>]*>', re.I)
SCREEN = re.compile(r'\[[ \t]*(?:text|logo|on[- ]?screen(?: text)?)[ \t]*\]|^(?:Text|Logo|On-?screen(?: text)?):', re.I | re.M)
SPEAKER_LINE = re.compile(rf'[ \t]*(?:>>|{NAME}(?: ?\([^()\n]*\))?:(?=\s|$))')


def _filter_rx(f):
    rx = re.escape(f)
    if re.match(r'\w', f):
        rx = r'(?<!\w)' + rx
    if re.search(r'\w$', f):
        rx += r'(?!\w)'
    return re.compile(rx, re.I)


def _blank(m):
    """A removed match keeps the caption line breaks inside it."""
    return '\n' * m.group().count('\n') or ' '


def clean(lines, heard=None, spoken=None, filters=()):
    """Each caption line's text, None for a credit line. heard: Whisper's words for the video, spoken:
    the tokenizer that matches them; without them, every label and bracket goes."""
    texts = [' '.join(HTML.sub(' ', str(l.get('transcript', ''))).split()) for l in lines]
    credit = [bool(CREDIT.match(t)) for t in texts]
    text = '\n'.join('' if c else t for t, c in zip(texts, credit))

    speakers = {}
    for f in sorted({f.strip() for f in filters if f.strip()}, key=len, reverse=True):
        name = re.fullmatch(rf'[(\[]?\s*({NAME}):?\s*[)\]]?', f)
        if f.endswith(':') and name:
            speakers[name.group(1).lower()] = 2
        label = f.endswith(':') or (name and f[0] in '([')
        text = _filter_rx(f).sub(f' {TURN} ' if label else ' ', text)
    text = NOTE.sub(_blank, text)
    text = CAPS_NOTE.sub(' ', text)
    text = re.sub(r'>>[ \t]*', f' {TURN} ', text)
    text = DASH.sub(f'{TURN} ', text)

    # Which caption words Whisper heard, in runs of at least two
    def said_in(text):
        if heard is None or spoken is None:
            return []
        toks, where = [], []
        for m in re.finditer(r'\S+', text):
            for t in spoken(m.group()):
                toks.append(t)
                where.append(m.start())
        sm = difflib.SequenceMatcher(None, toks, heard, autojunk=False)
        hit = {a + k for a, _, n in sm.get_matching_blocks() if n >= 2 for k in range(n)}
        return [(pos, i in hit) for i, pos in enumerate(where)]

    said = said_in(text)

    def heard_in(a, b, skip=()):
        got = [h for pos, h in said if a <= pos < b and not any(x <= pos < y for x, y in skip)]
        return bool(got) and sum(got) / len(got) >= 0.5

    # On-screen text: the rest of the marker's line and the lines after it that Whisper didn't hear, up to a
    # speaker's line. Without Whisper, only the marker's line.
    edits = []
    for m in SCREEN.finditer(text):
        if any(x <= m.start() < y for x, y, _ in edits):
            continue
        b = text.find('\n', m.end()) % (len(text) + 1)
        if said and heard_in(m.end(), b):
            edits.append((m.start(), m.end(), ' '))
            continue
        edits.append((m.start(), b, ''))
        while said and b < len(text):
            a, b = b + 1, text.find('\n', b + 1) % (len(text) + 1)
            line = text[a:b]
            if line.strip() and (SCREEN.search(line) or SPEAKER_LINE.match(line) or heard_in(a, b)):
                break
            edits.append((a, b, ''))
    for a, b, rep in sorted(edits, reverse=True):
        text = text[:a] + rep + text[b:]
    if edits:
        said = said_in(text)

    # Labels: a name heading a sentence, and a speaker's name (one used as a label twice) anywhere
    for m in LABEL.finditer(text):
        speakers[m.group('name').lower()] = speakers.get(m.group('name').lower(), 0) + 1
    # (single letters are answers: "A: 1981, B: 1982")
    known = sorted((n for n, c in speakers.items() if c >= 2 and len(n) > 1), key=len, reverse=True)
    labels = {}
    if known:
        rx = re.compile(rf"(?<![\w'’])(?P<name>{'|'.join(map(re.escape, known))})(?: ?\([^()\n]*\))?:(?=\s|$)", re.I)
        labels = {m.span(): True for m in rx.finditer(text)}
    for m in LABEL.finditer(text):
        if not any(m.start() < b and a < m.end() for a, b in labels):
            # A person's name heading a sentence is a label even where Whisper hears the name nearby
            name, before = m.group('name'), text[:m.start()].rstrip(' \t\n')
            person = len(name) > 1 and (' ' in name or TITLE.match(name) or name.isupper())
            labels[m.span()] = bool(person and SENT_START.search(before))

    def spoken_label(s):
        return not labels[s] and heard_in(*s)

    edits, done = [], set()
    for m in BRACKET.finditer(text):
        a, b = m.span()
        if any(x <= a < y for x, y in labels):
            continue  # the "(beaming)" of "Dreamer (beaming):"
        inner = [s for s in labels if a < s[0] < b]
        unheard = [s for s in inner if not spoken_label(s)]
        if heard_in(a, b, unheard):
            edits += [(x, y, ' ') for x, y in unheard]
            if m.group()[0] == '[':
                # Spoken words in square brackets ("a big [thumbs up]"): the words without the brackets
                edits += [(a, a + 1, ' '), (b - 1, b, ' ')]
        else:
            short = len(m.group()[1:-1].replace(TURN, ' ').split()) <= 3
            turn = short and AT_START.search(text[:a]) and text[b:].split('\n', 1)[0].strip(f' {TURN}')
            edits.append((a, b, '\n' * m.group().count('\n') + (f' {TURN} ' if turn else ' ')))
        done.update(inner)
    for s in labels:
        if s not in done and not any(x <= s[0] < y for x, y, _ in edits) and not spoken_label(s):
            edits.append((s[0], s[1], f' {TURN} '))
    for a, b, rep in sorted(edits, reverse=True):
        text = text[:a] + rep + text[b:]

    # A speaker change inside an aside that stays isn't one
    text = re.sub(r'\([^()\n]*\)', lambda m: m.group().replace(TURN, ' '), text)
    text = re.sub(r'([(\[])[ \t]+', r'\1', re.sub(r'[ \t]+([)\]])', r'\1', text))
    text = re.sub(r'[ \t]+([,.;:?!…])', r'\1', text)
    out = [' '.join(t.split()) for t in text.split('\n')]
    assert len(out) == len(lines)
    return [None if c else t for t, c in zip(out, credit)]
