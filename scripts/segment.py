"""Caption lines to dictation sentences, text only: complete sentences, short ones merged into a
whole neighbour, long ones split at a clause break. Never joins half of one sentence to half of another.
Caption line ends are kept as word indices (eol): a refined transcript often splits where a line ended."""
import re

from clean import TURN, clean

# (and initials: "Kenneth C. Griffin", "T. rex")
ABBREV = re.compile(r'\b(Dr|Mr|Mrs|Ms|Prof|St|Jr|Sr|vs|etc|e\.g|i\.e|U\.S|U\.K|(?<![\w.])[A-HJ-Z])\.(?= \S)')
END = re.compile(r'[.?!]["\'”’)\]]*$')
CONJ = {'and', 'but', 'so', 'because', 'which', 'when', 'where', 'while', 'although', 'though', 'or',
        'if', 'until', 'unless', 'since', 'whereas', 'who'}
# Weaker breaks, for a long sentence with no clause break that leaves both parts long enough
PREP = {'that', 'to', 'for', 'with', 'in', 'on', 'of', 'after', 'before', 'about', 'like', 'as', 'than',
        'from', 'by', 'at', 'into', 'without', 'during', 'through', 'over', 'then'}
# A sentence end with no space after it ("all at once.You want"): a typo in the captions
GLUED = re.compile(r'(?<=[a-z])([.?!])(?=[A-Z][a-z])')
DOT = '․'


def words(text):
    return len(text.split())


def pieces_of(lines, keep_line=False, max_words=28, texts=None, **clean_kw):
    """Caption text in pieces that may end a sentence, only what is spoken (see clean). A line left
    empty (a sound, a title card) marks a strong break (gap). The last piece of a line has eol; the
    first after a speaker change, speaker. keep_line: a line that fits in a sentence isn't split.
    texts: the lines already cleaned (then lines is unused)."""
    pieces, dropped, turn = [], False, False
    for text in (texts if texts is not None else clean(lines, **clean_kw)):
        if text is None:
            continue
        parts = [' '.join(x.split()) for x in text.split(TURN)]
        if not any(parts):
            turn = turn or TURN in text
            dropped = dropped or TURN not in text
            continue
        for j, part in enumerate(parts):
            turn = turn or j > 0
            if not part or not re.search(r'[A-Za-z0-9]', part) and not pieces:
                continue
            if dropped and pieces:
                pieces[-1]['gap'] = True
            dropped = False
            part = ABBREV.sub(lambda m: m.group(1).replace('.', DOT) + DOT, GLUED.sub(r'\1 ', part))
            subs = [x.replace(DOT, '.') for x in re.split(r'(?:(?<=[.?!])|(?<=[.?!]["\'”’]))\s+(?=[A-Z"\'“‘\[(-])', part)]
            if keep_line and words(part) <= max_words:
                subs = [' '.join(subs)]
            for k, sub in enumerate(subs):
                piece = {'text': sub}
                if turn and k == 0:
                    piece['speaker'] = True
                    turn = False
                pieces.append(piece)
        if pieces and parts[-1]:
            pieces[-1]['eol'] = True
    return pieces


def complete_sentences(lines, keep_line=False, max_words=28, **clean_kw):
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

    for piece in pieces_of(lines, keep_line, max_words, **clean_kw):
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
        elif nxt.lower() in PREP and not tok.lower().strip('"“') in PREP:
            s = 0.5
        if line_strength and i in eol:
            s = max(s, line_strength)
        if s:
            points.append((i, s))
    return points


def enclosed(toks):
    """Per word, whether a split after it would fall inside brackets or double quotes."""
    out, depth, quoted = [], 0, False
    for tok in toks:
        depth = max(0, depth + sum(tok.count(c) for c in '([“') - sum(tok.count(c) for c in ')]”'))
        quoted ^= tok.count('"') % 2 == 1
        out.append(depth > 0 or quoted)
    return out


DATE = re.compile(r'\d{1,2}(?:st|nd|rd|th)?,$')


def split_long(text, max_words, min_part, eol=(), line_strength=0, min_words=5):
    """At the strongest clause break leaving both parts min_part words, nearest the middle. A sentence
    with none is split at a break leaving both parts min_words, a clause break before a weaker one (before
    a preposition), both parts min_part words first, never inside brackets or quotes nor between a day and
    its year."""
    toks = text.split()
    n = len(toks)
    if n <= max_words:
        return [text]
    points = split_points(text, eol, line_strength)
    cands = [(s, -abs((i + 1) - n / 2), i) for i, s in points
             if s >= 1 and i + 1 >= min_part and n - (i + 1) >= min_part]
    if not cands:
        inside = enclosed(toks)
        cands = [(i + 1 >= min_part and n - (i + 1) >= min_part, s >= 1, -abs((i + 1) - n / 2), i)
                 for i, s in points
                 if i + 1 >= min_words and n - (i + 1) >= min_words and not inside[i]
                 and not (DATE.search(toks[i]) and re.match(r'\d{4}\b', toks[i + 1]))]
    if not cands:
        return [text]
    i = max(cands)[-1]
    left = [e for e in eol if e < i]
    right = [e - (i + 1) for e in eol if e > i]
    return split_long(' '.join(toks[:i + 1]), max_words, min_part, left, line_strength, min_words) + \
        split_long(' '.join(toks[i + 1:]), max_words, min_part, right, line_strength, min_words)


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


def sentences_of(lines, min_words=5, max_words=28, min_part=8, keep_line=False, line_strength=0, **clean_kw):
    """Dictation sentences: [{text, gap}] (gap: a long silence follows)."""
    out = []
    for s in merge_short(complete_sentences(lines, keep_line, max_words, **clean_kw), min_words, max_words):
        parts = split_long(s['text'], max_words, min_part, s['eol'], line_strength, min_words)
        for j, part in enumerate(parts):
            if out and not re.search(r'[A-Za-z0-9]', part):
                # Only punctuation (a stray closing quote): it belongs to the sentence before
                out[-1]['text'] += part
                continue
            out.append({'text': part, 'gap': s['gap'] and j == len(parts) - 1})
    return out
