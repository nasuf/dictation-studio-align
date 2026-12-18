"""Caption lines to dictation sentences, text only: complete sentences, short ones merged into a
whole neighbour, long ones split at a clause break. Never joins half of one sentence to half of another.
Caption line ends are kept as word indices (eol): a refined transcript often splits where a line ended."""
import re

# A label needs its colon ("Rob:", "Hawa Abdi:", "HA:"), or is the ">>" of a speaker change
SPEAKER = re.compile(r'^(?:>>\s*|-(?!-)\s+|(?:(?:[A-Z][a-z]+ ){0,2}[A-Z][a-z]+|[A-Z][A-Z.-]+(?: [A-Z][A-Z.-]+){0,2}):\s+)')
CREDIT = re.compile(r'^(Transcriber|Translator|Reviewer|Subtitles? by|Captions? by|Accessibility provided by)\b', re.I)
NOTE = re.compile(r'\[[^\]]*\]|\([^)]*\b(?:laugh\w*|applause|music|cheer\w*|sigh\w*|chuckl\w*|gasp\w*|inaudible|crosstalk)\b[^)]*\)|♪+[^♪]*♪+|♪', re.I)
# BBC captions write sounds in capitals without brackets: "CHEERING AND APPLAUSE", "PHONE BUZZES"
CAPS_NOTE = re.compile(r'\b(?:[A-Z]{2,} ){0,3}(?:LAUGH\w*|APPLAUSE|CHEER\w*|BEEP\w*|BUZZ\w*|MUSIC|SIGH\w*|GASP\w*)(?: [A-Z]{2,}){0,2}\b')
ABBREV = re.compile(r'\b(Dr|Mr|Mrs|Ms|Prof|St|Jr|Sr|vs|etc|e\.g|i\.e|U\.S|U\.K)\.')
END = re.compile(r'[.?!]["\'”’)\]]*$')
CONJ = {'and', 'but', 'so', 'because', 'which', 'when', 'where', 'while', 'although', 'though', 'or',
        'if', 'until', 'unless', 'since', 'whereas', 'who'}
DOT = '․'


def words(text):
    return len(text.split())


def pieces_of(lines, keep_line=False, max_words=28):
    """Caption text in pieces that may end a sentence; credits and notes dropped. A dropped note
    between two pieces (music, a title card) marks a strong break. The last piece of a line has eol.
    keep_line: a line that fits in a sentence isn't split at its inner sentence ends."""
    pieces, dropped = [], False
    for seg in lines:
        text = ' '.join(str(seg.get('transcript', '')).split())
        if CREDIT.match(text):
            continue
        # A whole line in parentheses is a sound or stage direction: "(elephant trumpets)"
        if re.fullmatch(r'\([^()]*\)[.,]?', text) and words(text) <= 6:
            dropped = True
            continue
        text = ' '.join(CAPS_NOTE.sub(' ', NOTE.sub(' ', text)).split())
        if not text:
            dropped = True
            continue
        if dropped and pieces:
            pieces[-1]['gap'] = True
        dropped = False
        text = ABBREV.sub(lambda m: m.group(1).replace('.', DOT) + DOT, text)
        parts = [p.replace(DOT, '.') for p in re.split(r'(?:(?<=[.?!])|(?<=[.?!]["\'”’]))\s+(?=[A-Z"\'“‘>\[(-])', text)]
        if keep_line and words(text) <= max_words and not any(SPEAKER.match(p) for p in parts[1:]):
            parts = [' '.join(parts)]
        for j, part in enumerate(parts):
            m = SPEAKER.match(part)
            piece = {'text': part[m.end():].strip() if m else part}
            if m:
                piece['speaker'] = m.group(0).strip()
            if j == len(parts) - 1:
                piece['eol'] = True
            if piece['text']:
                pieces.append(piece)
    return pieces


def complete_sentences(lines, keep_line=False, max_words=28):
    """[{text, turn, gap, eol}] - one per complete sentence."""
    out, current, change = [], [], False

    def flush(gap):
        toks, eol = [], []
        for p in current:
            toks += p['text'].split()
            if p.get('eol'):
                eol.append(len(toks) - 1)
        out.append({'text': ' '.join(toks), 'turn': change, 'gap': gap,
                    'eol': [i for i in eol if i < len(toks) - 1]})

    for piece in pieces_of(lines, keep_line, max_words):
        if piece.get('speaker') and current:
            flush(bool(current[-1].get('gap')))
            current = []
        if not current:
            change = bool(piece.get('speaker'))
        current.append(piece)
        if END.search(piece['text']) or piece.get('gap'):
            flush(bool(piece.get('gap')))
            current = []
    if current:
        flush(False)
    return out


def split_points(text, eol=(), line_strength=0):
    """(word index a split may follow, strength) for each clause break in a sentence."""
    toks, eol = text.split(), set(eol)
    points = []
    for i, tok in enumerate(toks[:-1]):
        nxt, s = toks[i + 1], 0
        if tok.endswith(('--', '—', '–', ':', ';')) or nxt in ('--', '—', '–'):
            s = 3
        elif tok.endswith(','):
            s = 2
        elif nxt.lower().strip('"“') in CONJ:
            s = 1
        if line_strength and i in eol:
            s = max(s, line_strength)
        if s:
            points.append((i, s))
    return points


def split_long(text, max_words, min_part, eol=(), line_strength=0):
    toks = text.split()
    n = len(toks)
    if n <= max_words:
        return [text]
    cands = [(s, -abs((i + 1) - n / 2), i) for i, s in split_points(text, eol, line_strength)
             if i + 1 >= min_part and n - (i + 1) >= min_part]
    if not cands:
        return [text]
    i = max(cands)[2]
    left = [e for e in eol if e < i]
    right = [e - (i + 1) for e in eol if e > i]
    return split_long(' '.join(toks[:i + 1]), max_words, min_part, left, line_strength) + \
        split_long(' '.join(toks[i + 1:]), max_words, min_part, right, line_strength)


def merge_short(sents, min_words, max_words):
    """Merge each short complete sentence into the shorter whole neighbour it fits with, the same
    speaker and no long silence between."""
    sents = [dict(s) for s in sents]
    changed = True
    while changed:
        changed = False
        for k, s in enumerate(sents):
            if words(s['text']) >= min_words:
                continue
            options = []
            if k + 1 < len(sents) and not sents[k + 1]['turn'] and not s['gap']:
                options.append((words(sents[k + 1]['text']), k, k + 1))
            if k > 0 and not s['turn'] and not sents[k - 1]['gap']:
                options.append((words(sents[k - 1]['text']), k - 1, k))
            options = [o for o in options if words(sents[o[1]]['text']) + words(sents[o[2]]['text']) <= max_words]
            if not options:
                continue
            _, a, b = min(options)
            na = words(sents[a]['text'])
            sents[a] = {'text': sents[a]['text'] + ' ' + sents[b]['text'], 'turn': sents[a]['turn'],
                        'gap': sents[b]['gap'],
                        'eol': sents[a]['eol'] + [na - 1] + [na + e for e in sents[b]['eol']]}
            del sents[b]
            changed = True
            break
    return sents


def sentences_of(lines, min_words=5, max_words=28, min_part=8, keep_line=False, line_strength=0):
    """Dictation sentences: [{text, gap}] (gap: a long silence follows)."""
    out = []
    for s in merge_short(complete_sentences(lines, keep_line, max_words), min_words, max_words):
        parts = split_long(s['text'], max_words, min_part, s['eol'], line_strength)
        for j, part in enumerate(parts):
            if out and not re.search(r'[A-Za-z0-9]', part):
                # Only punctuation (a stray closing quote): it belongs to the sentence before
                out[-1]['text'] += part
                continue
            out.append({'text': part, 'gap': s['gap'] and j == len(parts) - 1})
    return out
