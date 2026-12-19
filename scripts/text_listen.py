"""Listening page for the text marks whose words the LLM confirmed ("Words confirmed by ear ..."), to decide
whether their times are actually wrong. These marks are there because Qwen's spoken range is far (> 1.5 s)
from where Whisper heard the words; the evaluation set says a fair share of them are off by > 1 s against the
hand-refined versions, but the user, listening to the time-fix samples, found prod's times fine.
A fixed random sample (seed 20261218) of the eligible marks (private, nobody reviewed, not refined), each with
a link at the row's current start and one at where Whisper heard its first words.
Local only, reads DIR/state.json (prod_v5/dump_state.py), writes new/text_confirmed_listen_20261218.md and the
sample as JSON next to it.
Usage: venv/bin/python -I scripts/text_listen.py [DIR]   (default /tmp/ds_scripts/round3)"""
import json
import random
import sys

ROOT = '/Users/songtao/Projects/dictation-studio-align'
DIR = sys.argv[1] if len(sys.argv) > 1 else '/tmp/ds_scripts/round3'
OUT = f'{ROOT}/new/text_confirmed_listen_20261218'
OLD_KEYS = set(json.load(open(f'{ROOT}/old/keys_v5.json')))
SAMPLE = 20
SEED = 20261218


def eligible(v):
    return v.get('visibility') == 'private' and not v.get('review_log') and str(v.get('is_refined')).lower() != 'true'


def main():
    state = json.load(open(f'{DIR}/state.json'))
    rows = []
    for key, v in sorted(state.items()):
        if not v or not eligible(v):
            continue
        ms = [m for m in v.get('marks') or [] if m['kinds'] == ['text']
              and (m.get('detail') or '').startswith('Words confirmed')]
        if not ms:
            continue
        batch = 'old' if key in OLD_KEYS else 'new'
        review = json.load(open(f"{ROOT}/{batch}/batch/out_v5/{key.replace(':', '__')}.json"))['review']
        for m in ms:
            r = [x for x in review if abs(x['start'] - m['start']) < 0.01]
            if not r or not r[0].get('anchor'):
                continue
            r = r[0]
            rows.append({'key': key, 'start': m['start'], 'end': m['end'], 'spoken': [r['spokenStart'], r['spokenEnd']],
                         'anchor': r['anchor'], 'off': r['off'], 'text': r['text']})
    sample = sorted(random.Random(SEED).sample(rows, min(SAMPLE, len(rows))), key=lambda x: (x['key'], x['start']))
    json.dump(sample, open(f'{OUT}.json', 'w'), ensure_ascii=False, indent=1)

    lines = ['# `text` 标记试听：词已确认，时间对不对？', '',
             f'从线上 {len(rows)} 处“词已确认，请检查时间”的 `text` 标记里随机抽 {len(sample)} 处（随机种子 {SEED}）。'
             '这些句子的词已经被大模型听音确认是对的，标记只因为对齐出来的时间离 Whisper 听到这些词的位置超过 1.5 秒。', '',
             '每处有两个链接：', '',
             '- **现在**：从线上这句现在的开始时间播放。',
             '- **Whisper**：从 Whisper 听到这句第一个词的时间播放。', '',
             '要判断的是：听写时这句从“现在”的时间开始放，是否合适（句子开头没被切掉，也没有在开口前空等太久）。'
             '每处回一个字：**对**（现在的时间可以）或 **错**（现在的时间有问题，说明是开头被切、空等太久，还是别的）。'
             'YouTube 链接只能精确到秒；要更准，可以在后台精校页面打开这个视频直接播放这一句。', '']
    for i, x in enumerate(sample, 1):
        vid = x['key'].split(':', 1)[1]
        a0, a1 = x['anchor']
        lines += [f"{i}. `{x['key']}`",
                  f"   - 句子：{x['text']}",
                  f"   - 现在：{x['start']:.1f}–{x['end']:.1f}s，https://youtu.be/{vid}?t={int(x['start'])}",
                  f"   - Whisper：{a0:.1f}–{a1:.1f}s，https://youtu.be/{vid}?t={int(a0)}",
                  f"   - 两者相差 {x['off']:.1f} 秒（开头差 {a0 - x['spoken'][0]:+.1f}，结尾差 {a1 - x['spoken'][1]:+.1f}）", '']
    open(f'{OUT}.md', 'w').write('\n'.join(lines))
    offs = sorted(x['off'] for x in rows)
    print(f'eligible confirmed text marks with an anchor: {len(rows)}; off median {offs[len(offs) // 2]:.1f}s, '
          f'p90 {offs[int(len(offs) * 0.9)]:.1f}s')
    print('sample off:', [round(x['off'], 1) for x in sample])
    print('->', f'{OUT}.md')


if __name__ == '__main__':
    main()
