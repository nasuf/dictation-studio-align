"""Dropped marks, second round (local, no API): the prod dropped marks the LLM judged that are still on prod
(the 55 confirmed ones were removed 2026-12-18), sorted by what the LLM's own blind transcript of the clip
adds to the text. That first step is where the model has no text to lean on, and on the evaluation set it is
what is reliable, not the model's final answer or its confidence.
The rule: a mark can go when the blind transcript has none of the removed caption words that the text lacks.
- Two words written as one or one as two count as heard (Woo-hoo! / Woohoo!, hyper tumors / hypertumors).
- A heard word that is already in the transcript around the place is not news (the blind transcript heard the
  next sentence's "wasn't", or a "the" that is already written), so it does not count.
Buckets:
  go1  blind adds none of the words, and the LLM said "not said" (any confidence)
  go2  blind adds none of the words, but the LLM said "said" or "neither": it contradicts its own transcript
  said_not_kept  blind has the words (>= 0.8), but they are a sign-off, promotion, hesitation, off-screen
       remark or background voice, which the transcript rules do not keep
  said  blind has the words, body speech: the transcript may really be missing words, leave for a human
  mid  in between, leave for a human
Prints the same buckets on the evaluation set against the hand-refined truth, so each bucket's accuracy is
visible. Writes in DIR: classification.json, and for the chosen buckets confirmed.json (the shape
build_dropped_plan.py reads, with 'bucket'), keys.json and listen.md. Usage:
  venv/bin/python -I scripts/dropped_round2.py DIR [bucket ...]"""
import collections
import json
import os
import re
import sys

sys.path.insert(0, '/Users/songtao/Projects/dictation-studio-align/scripts')
import crosscheck_batch as cc  # noqa: E402

ROOT = '/Users/songtao/Projects/dictation-studio-align'
DELETED = '/tmp/ds_scripts/droppedprod/confirmed.json'
EVAL = f'{ROOT}/eval/llm_judge_v2.json'
HIGH = 0.8                     # share of the caption's words the blind transcript has, to call it 'said'
NOT_KEPT = {'filler': '口头语、起头或重复的半句', 'ad': '赞助或推广', 'outro': '片尾的频道名或结束语',
            'offscreen': '画面外的人说的话', 'background': '背景人声'}
ORDER = ('go1', 'go2', 'said_not_kept', 'said', 'mid')


def words(text):
    """cc.spoken's words with apostrophes and punctuation dropped too, so Woo-hoo! and Woohoo compare equal."""
    out = []
    for t in cc.spoken(text or ''):
        w = re.sub(r"[^a-z0-9]", '', t)
        if w:
            out.append(w)
    return out


def heard_flags(caption, blind):
    """For each of the caption's words, whether the blind transcript has it. Order is ignored; a word counts
    when it is there, when two heard words join to it, or when it and the next caption word join to one heard
    word. None when the caption has no words."""
    c, h = words(caption), words(blind)
    if not c:
        return None
    hs = set(h)
    h_joins = {h[i] + h[i + 1] for i in range(len(h) - 1)}
    flags, i = [], 0
    while i < len(c):
        w = c[i]
        if w in hs or w in h_joins:
            flags.append(True)
            i += 1
        elif i + 1 < len(c) and w + c[i + 1] in hs:
            flags += [True, True]
            i += 2
        else:
            flags.append(False)
            i += 1
    return flags


def shares(x):
    """(share of the caption's words the blind transcript has, share of them the text lacks)"""
    flags = heard_flags(x.get('caption'), x['llm'].get('heard'))
    if flags is None:
        return None, None
    near = set(words(x.get('before')) + words(x.get('here')) + words(x.get('after')))
    new = [f and w not in near for f, w in zip(flags, words(x['caption']))]
    return sum(flags) / len(flags), sum(new) / len(new)


def bucket(x):
    l = x['llm']
    ch, t = l.get('choice'), l.get('type')
    heard, new = shares(x)
    if new is None:
        return 'mid'
    if new == 0:
        return 'go1' if ch == 'whisper' else 'go2'
    if heard >= HIGH:
        return 'said_not_kept' if (ch == 'other' and t in NOT_KEPT) else 'said'
    return 'mid'


def main():
    d = sys.argv[1]
    chosen = sys.argv[2:]
    os.makedirs(d, exist_ok=True)
    deleted = set(json.load(open(DELETED)))
    rows = []
    for b in ('new', 'old'):
        rows += json.load(open(f'{ROOT}/{b}/dropped_llm.json'))
    left = [x for x in rows if f"{x['key']}@{round(x['t0'], 3)}" not in deleted]
    for x in left:
        x['bucket'] = bucket(x)
    print(f'线上：模型判过的 {len(rows)} 处，已删 {len(rows) - len(left)}，还剩 {len(left)} 处（另有 4 处本地没有结果）')
    print('  盲听转写里“字幕缺的词”有几个 x 模型最后怎么判:')
    for k, n in sorted(collections.Counter(
            (0 if shares(x)[1] == 0 else ('部分' if shares(x)[0] < HIGH else '有'), x['llm'].get('choice'))
            for x in left).items(), key=str):
        print(f'    {k[0]!s:4} {k[1]:8} {n}')

    ev = [x for x in json.load(open(EVAL)) if x['kind'] == 'dropped' and 'choice' in x.get('llm', {})]
    for x in ev:
        x['bucket'] = bucket(x)
    print(f'\n分档（线上 / 评估集；评估集 {len(ev)} 处，对照人工版本：“删对了”= 可以删，“该留”= 不该删）')
    print(f'  {"档":14} {"线上":>4} {"视频":>4} | {"评估集":>4} {"删对了":>5} {"该留":>4}')
    for k in ORDER:
        g = [x for x in left if x['bucket'] == k]
        e = [x for x in ev if x['bucket'] == k]
        print(f'  {k:14} {len(g):4} {len({x["key"] for x in g}):4} | {len(e):4} '
              f'{sum(x["truth"] == "whisper" for x in e):5} {sum(x["truth"] == "caption" for x in e):4}')
    go = [x for x in left if x['bucket'] in ('go1', 'go2')]
    print(f'  go1+go2 合计 {len(go)} 处；评估集上“盲听里没有这些词”的 '
          f'{sum(1 for x in ev if x["bucket"] in ("go1", "go2"))} 处，'
          f'{sum(x["truth"] == "whisper" for x in ev if x["bucket"] in ("go1", "go2"))} 处删对了')

    json.dump({f"{x['key']}@{round(x['t0'], 3)}": {
        'bucket': x['bucket'], 'heard_share': shares(x)[0], 'new_share': shares(x)[1],
        'choice': x['llm'].get('choice'), 'confidence': x['llm'].get('confidence'), 'type': x['llm'].get('type'),
        'batch': x['batch'], 'caption': x['caption'], 'heard': x['llm'].get('heard'), 'reason': x['llm'].get('reason')}
        for x in left}, open(f'{d}/classification.json', 'w'), ensure_ascii=False, indent=1)
    sel = [x for x in left if x['bucket'] in chosen]
    if chosen:
        json.dump({f"{x['key']}@{round(x['t0'], 3)}": {
            'choice': x['llm'].get('choice'), 'confidence': x['llm'].get('confidence'), 'heard': x['llm'].get('heard'),
            'reason': x['llm'].get('reason'), 'batch': x['batch'], 'caption': x['caption'], 'bucket': x['bucket']}
            for x in sel}, open(f'{d}/confirmed.json', 'w'), ensure_ascii=False, indent=1)
        json.dump(sorted({x['key'] for x in sel}), open(f'{d}/keys.json', 'w'))
        lines = ['# dropped 第二轮试听：' + '、'.join(chosen), '',
                 f'共 {len(sel)} 处。要判断的是：被删的这几个词，视频里到底有没有说。', '']
        for i, x in enumerate(sorted(sel, key=lambda x: (ORDER.index(x['bucket']), x['key'], x['t0'])), 1):
            l = x['llm']
            lines += [f"{i}. [{x['bucket']}] `{x['key']}` {x['t0']:.1f}s：https://youtu.be/{x['vid']}?t={max(0, int(x['t0']) - 2)}",
                      f"   - 被删的字幕词：{x['caption'][:140]}",
                      f"   - 大模型盲听到：{str(l.get('heard', ''))[:150]}",
                      f"   - 模型最后判：{l.get('choice')}，置信度 {l.get('confidence')}，类型 {l.get('type')}",
                      f"   - 理由：{str(l.get('reason', ''))[:160]}", '']
        open(f'{d}/listen.md', 'w').write('\n'.join(lines))
    print(f'\n选了 {chosen or "无"}：{len(sel)} 处，{len({x["key"] for x in sel})} 个视频 -> {d}')


if __name__ == '__main__':
    main()
