"""P1-2 / P1-3: an LLM that hears the audio settles what the Parakeet vote can't. For one review mark it gets
the clip (t0 - PAD to t1 + PAD), the captions', Whisper's and Parakeet's words there and the transcript
around it, and answers {heard, choice: caption | whisper | asr2 | other, text, type, confidence, reason}.
choice is in the eval truth's terms: 'caption' = the captions' wording is right (missing: nothing to add;
dropped: the words were said, put them back), 'whisper' = Whisper's is. type says what the words are
(body, ad, intro, outro, background, sung, unclear): P1-3 for long Whisper-only passages.
Model: DashScope qwen3.8-omni-flash (OpenAI-compatible, streaming), key from env DASHSCOPE_API_KEY.
Answers are cached by (video, kind, start, words) in the cache dir given, so a rerun costs nothing.
Use: llm_judge.judge(place, wave, sr, cache_dir) -> answer dict"""
import base64
import hashlib
import io
import json
import os
import re
import time

import requests
import soundfile as sf

MODEL = 'qwen3.8-omni-flash'
URL = 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
PAD = 1.0          # seconds of audio either side of the place
MAX_CLIP = 30.0    # seconds: longer places are cut to this around their middle
ATTEMPTS = 3

SYSTEM = (
    "You check dictation transcripts of videos against the audio. A dictation transcript has exactly the words "
    "the people in the video say, as they say them, so learners can type what they hear. You get a short clip "
    "and a place where sources disagree. Listen carefully; the texts may be wrong. Reply with JSON only.")

QUESTION = {
    'missing': ("Whisper heard {w} at this place, but the captions and the current transcript don't have it. "
                "choice \"whisper\" if these words are really said here as part of the video's speech and belong in "
                "the transcript; \"caption\" if they are not said, or are not the video's speech (for example "
                "background voices, a clip playing, a sponsor read or an outro the captions left out)."),
    'added': ("Whisper heard {w} at this place, and the captions don't have it. choice \"whisper\" if these words are "
              "really said here as part of the video's speech and belong in the transcript; \"caption\" if they are "
              "not said, or are not the video's speech (background voices, a clip, a sponsor read, an outro)."),
    'dropped': ("The captions have {c} at this place, but speech recognition didn't hear it, so it was removed from "
                "the transcript. choice \"caption\" if these words are really said here (put them back); "
                "\"whisper\" if they are not said (keep them out)."),
    'changed': ("The captions have {c} at this place, Whisper heard {w}, and the transcript now has Whisper's words. "
                "choice \"caption\" if the captions' words are what is said, \"whisper\" if Whisper's are, \"asr2\" if "
                "Parakeet's are, \"other\" if none of them (write the right words in text)."),
}

ANSWER = ('First listen and write down exactly what is said in the clip. Then answer with this JSON only:\n'
          '{"heard": "what is said in the clip", "choice": "caption" | "whisper" | "asr2" | "other", '
          '"text": "the words that should be at this place (empty if none)", '
          '"type": "body" | "ad" | "intro" | "outro" | "background" | "sung" | "unclear", '
          '"confidence": 0.0 to 1.0, "reason": "one short sentence"}\n'
          'type is what the disputed words are: body = the video\'s own speech; ad = a sponsor read or promotion; '
          'intro / outro = channel opening or closing lines; background = other voices, a clip, TV, crowd; '
          'sung = singing; unclear = can\'t tell.')


def q(text):
    return json.dumps(' '.join(str(text or '').split()), ensure_ascii=False)


def prompt(p):
    a, b = p['clip']
    lines = [
        f"Clip: {a:.1f}s to {b:.1f}s of a {p['duration']:.0f}s video. The place is at {p['t0']:.1f}s to {p['t1']:.1f}s.",
        "Current transcript around it:",
        f"  before: {q(p['before'])}",
        f"  here: {q(p['here'])}",
        f"  after: {q(p['after'])}",
        "What each source has at the place:",
        f"  captions (uploaded by the channel): {q(p.get('caption'))}",
        f"  Whisper (speech recognition 1): {q(p.get('whisper'))}",
        f"  Parakeet (speech recognition 2), all it heard in the clip: {q(p['parakeet'])}",
        "",
        QUESTION[p['kind']].format(c=q(p.get('caption')), w=q(p.get('whisper'))),
        "",
        ANSWER,
    ]
    return '\n'.join(lines)


def clip_b64(wave, sr, a, b):
    buf = io.BytesIO()
    sf.write(buf, wave[int(a * sr):int(b * sr)], sr, format='WAV', subtype='PCM_16')
    return base64.b64encode(buf.getvalue()).decode()


def parse(text):
    m = re.search(r'\{.*\}', text, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    if d.get('choice') not in ('caption', 'whisper', 'asr2', 'other'):
        return None
    try:
        d['confidence'] = float(d.get('confidence'))
    except (TypeError, ValueError):
        d['confidence'] = None
    return d


def call(text, audio_b64, system=SYSTEM):
    body = {'model': MODEL, 'stream': True, 'stream_options': {'include_usage': True}, 'modalities': ['text'],
            'messages': [{'role': 'system', 'content': system},
                         {'role': 'user', 'content': [
                             {'type': 'input_audio', 'input_audio': {'data': f'data:;base64,{audio_b64}', 'format': 'wav'}},
                             {'type': 'text', 'text': text}]}]}
    r = requests.post(URL, json=body, stream=True, timeout=(10, 30),
                      headers={'Authorization': f"Bearer {os.environ['DASHSCOPE_API_KEY']}"})
    if r.status_code != 200:
        raise RuntimeError(f'HTTP {r.status_code}: {r.text[:300]}')
    out, usage = '', None
    for line in r.iter_lines():
        if not line.startswith(b'data: ') or line == b'data: [DONE]':
            continue
        d = json.loads(line[6:])
        for c in d.get('choices') or []:
            out += (c.get('delta') or {}).get('content') or ''
        usage = d.get('usage') or usage
    return out, usage


def cache_key(p):
    s = json.dumps([p['key'], p['kind'], round(p['t0'], 2), p.get('caption'), p.get('whisper'), MODEL], ensure_ascii=False)
    return hashlib.sha1(s.encode()).hexdigest()[:16]


def judge(p, wave, sr, cache_dir):
    """p: {key, kind, t0, t1, duration, caption, whisper, parakeet, before, here, after}."""
    path = f'{cache_dir}/{cache_key(p)}.json'
    if os.path.exists(path):
        return json.load(open(path))
    a, b = max(0.0, p['t0'] - PAD), min(p['duration'], p['t1'] + PAD)
    if b - a > MAX_CLIP:
        mid = (a + b) / 2
        a, b = mid - MAX_CLIP / 2, mid + MAX_CLIP / 2
    p = {**p, 'clip': (a, b)}
    text = prompt(p)
    audio = clip_b64(wave, sr, a, b)
    err = None
    for attempt in range(ATTEMPTS):
        try:
            raw, usage = call(text, audio)
            ans = parse(raw)
            if ans:
                out = {**ans, 'raw': raw, 'usage': usage, 'clip': [round(a, 2), round(b, 2)], 'model': MODEL}
                os.makedirs(cache_dir, exist_ok=True)
                json.dump(out, open(path, 'w'), ensure_ascii=False)
                return out
            err = f'unparsed: {raw[:200]}'
        except (requests.RequestException, RuntimeError, json.JSONDecodeError) as e:
            err = f'{type(e).__name__}: {e}'[:300]
        time.sleep(2 * (attempt + 1))
    return {'error': err}


# Version 2 (2026-12-16): in version 1 half the answers' "heard" was Parakeet's text from the prompt word for
# word, and most disagreements with the truth were about what a dictation transcript keeps, not about what
# was said. So: first the model writes down the clip with no text to lean on (transcribe), then it judges
# with its own transcript and the rules the hand-refined transcripts follow (RULES); Parakeet's words aren't
# shown. The rules are the document's (docs/auto-refine.md), not fitted to the evaluation places.

TRANSCRIBE_SYSTEM = "You transcribe audio exactly. Reply with JSON only."
TRANSCRIBE = ("Write down exactly what is said in this clip, word for word, including false starts and repeated words, "
              "and nothing that isn't said. Put each speaker's turn on a new line starting with \"- \". Write singing as "
              "[sung: ...] and voices from a clip, TV, archive footage or a crowd in the background as "
              "[background: ...]. The clip may start or end in the middle of a word. Reply with JSON only: "
              "{\"heard\": \"...\"}")

RULES = (
    "How these dictation transcripts are made:\n"
    "- The captions, written by the video's channel, are the starting point.\n"
    "- Words the captions left out are added only when they are the main speakers' own speech and part of what "
    "they are saying.\n"
    "- Not added, even when they are said: hesitations, false starts and repeated fragments; the channel's name or "
    "sign-off read at the end; sponsor reads and promotions; a question or remark from someone off screen that the "
    "captions left out; background voices (a clip, TV, archive footage, a crowd, singing).\n"
    "- Caption words are removed only when they are not said at all (cut from the video, or written but never spoken).")

SYSTEM_V2 = SYSTEM + "\n\n" + RULES

QUESTION_V2 = {
    'missing': ("Whisper (speech recognition) heard {w} at this place, but the captions and the transcript don't have it. "
                "choice \"whisper\" if, by the rules, these words should be added; \"caption\" if not (not said, or "
                "said but not kept by the rules)."),
    'dropped': ("The captions have {c} at this place, but speech recognition didn't hear it, so it was removed from the "
                "transcript. choice \"caption\" if these words are said here (put them back); \"whisper\" if they are "
                "not said (keep them out)."),
    'changed': ("The captions have {c} at this place, Whisper (speech recognition) heard {w}, and the transcript now has "
                "Whisper's words. choice \"caption\" if the captions' words are what is said, \"whisper\" if Whisper's "
                "are, \"other\" if neither (write the right words in text)."),
}
QUESTION_V2['added'] = QUESTION_V2['missing'].replace(' and the transcript don\'t', ' don\'t')

ANSWER_V2 = ('Answer with this JSON only:\n'
             '{"choice": "caption" | "whisper" | "other", '
             '"text": "the words that should be at this place (empty if none)", '
             '"type": "body" | "filler" | "ad" | "intro" | "outro" | "offscreen" | "background" | "sung" | "unclear", '
             '"confidence": 0.0 to 1.0, "reason": "one short sentence"}\n'
             'type is what the disputed words are: body = the main speakers\' own speech; filler = hesitation, false '
             'start or repeated fragment; ad = sponsor read or promotion; intro / outro = channel opening or sign-off; '
             'offscreen = someone off screen; background = a clip, TV, archive footage, crowd; sung = singing; '
             'unclear = can\'t tell.')


def prompt_v2(p, heard):
    a, b = p['clip']
    return '\n'.join([
        f"Clip: {a:.1f}s to {b:.1f}s of a {p['duration']:.0f}s video. The place is at {p['t0']:.1f}s to {p['t1']:.1f}s.",
        f"Your own transcript of the clip, made before seeing any text: {q(heard)}",
        "Current transcript around the place:",
        f"  before: {q(p['before'])}",
        f"  here: {q(p['here'])}",
        f"  after: {q(p['after'])}",
        f"Captions at the place: {q(p.get('caption'))}",
        f"Whisper at the place: {q(p.get('whisper'))}",
        "",
        QUESTION_V2[p['kind']].format(c=q(p.get('caption')), w=q(p.get('whisper'))),
        "Listen to the clip again; your transcript may be wrong.",
        "",
        ANSWER_V2,
    ])


def parse_v2(text):
    d = parse(text.replace('"asr2"', '"other"'))
    return d


def _clip(p):
    a, b = max(0.0, p['t0'] - PAD), min(p['duration'], p['t1'] + PAD)
    if b - a > MAX_CLIP:
        mid = (a + b) / 2
        a, b = mid - MAX_CLIP / 2, mid + MAX_CLIP / 2
    return a, b


def _ask(cache_path, text, audio, system, parser):
    if os.path.exists(cache_path):
        return json.load(open(cache_path))
    err = None
    for attempt in range(ATTEMPTS):
        try:
            raw, usage = call(text, audio, system)
            ans = parser(raw)
            if ans:
                out = {**ans, 'raw': raw, 'usage': usage, 'model': MODEL}
                os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                json.dump(out, open(cache_path, 'w'), ensure_ascii=False)
                return out
            err = f'unparsed: {raw[:200]}'
        except (requests.RequestException, RuntimeError, json.JSONDecodeError) as e:
            err = f'{type(e).__name__}: {e}'[:300]
        time.sleep(2 * (attempt + 1))
    return {'error': err}


def _heard(raw):
    m = re.search(r'\{.*\}', raw, re.S)
    try:
        d = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        d = None
    return d if d and isinstance(d.get('heard'), str) else None


def judge_v2(p, wave, sr, cache_dir):
    """Like judge, in two calls: the model's own transcript of the clip (no text given), then the judgment
    with it and RULES. Returns the answer with 'heard' (step 1) and both calls' usage."""
    a, b = _clip(p)
    audio = clip_b64(wave, sr, a, b)
    tkey = hashlib.sha1(json.dumps([p['key'], round(a, 2), round(b, 2), MODEL, 'transcribe-2']).encode()).hexdigest()[:16]
    step1 = _ask(f'{cache_dir}/t_{tkey}.json', TRANSCRIBE, audio, TRANSCRIBE_SYSTEM, _heard)
    if 'error' in step1:
        return step1
    p = {**p, 'clip': (a, b)}
    step2 = _ask(f'{cache_dir}/j_{cache_key(p)}.json', prompt_v2(p, step1['heard']), audio, SYSTEM_V2, parse_v2)
    if 'error' in step2:
        return step2
    return {**step2, 'heard': step1['heard'], 'clip': [round(a, 2), round(b, 2)],
            'usage': step2.get('usage'), 'usage_transcribe': step1.get('usage')}
