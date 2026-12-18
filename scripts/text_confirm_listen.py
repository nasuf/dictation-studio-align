"""Option 1 (text marks): a sample of the marks the LLM confirmed the words of, with links, to check by ear
before the detail is rewritten on prod. Writes /tmp/ds_scripts/textprod/listen.md. Local only.
Usage: venv/bin/python -I scripts/text_confirm_listen.py [N]"""
import json
import random
import sys

ROOT = '/Users/songtao/Projects/dictation-studio-align'
OUT = '/tmp/ds_scripts/textprod/listen.md'


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    rows = []
    for batch in ('new', 'old'):
        for x in json.load(open(f'{ROOT}/{batch}/text_llm.json')):
            if x.get('llm', {}).get('matches') is True:
                rows.append(x)
    rnd = random.Random(20261217)
    sample = rnd.sample(rows, min(n, len(rows)))
    lines = ['# 方案 1 抽样：text 标记的词已确认（改说明前听核对）', '',
             f'共 {len(rows)} 处确认，抽样 {len(sample)} 处。每条链接从标记前 2 秒开始听。',
             '要判断的是：这一句的词，是不是就是这段音频里说的话。', '']
    for i, x in enumerate(sorted(sample, key=lambda x: x['start']), 1):
        lines += [f"{i}. `{x['key']}` {x['start']:.1f}s：https://youtu.be/{x['vid']}?t={max(0, int(x['start']) - 2)}",
                  f"   - 这一句：{x['text'][:200]}",
                  f"   - 大模型听到：{str(x['llm'].get('heard', ''))[:200]}",
                  f"   - 置信度 {x['llm'].get('confidence')}，{x['llm'].get('reason', '')}", '']
    open(OUT, 'w').write('\n'.join(lines))
    print(len(rows), 'confirmed,', len(sample), 'sampled ->', OUT)


if __name__ == '__main__':
    main()
