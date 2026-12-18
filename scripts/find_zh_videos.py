"""Find Chinese (Mandarin) YouTube videos suitable for dictation practice, to build the zh evaluation set
and later grow prod's zh catalog. Searches several listening-learner queries, keeps videos that are
5-15 min long and have a Chinese subtitle track (zh / zh-CN / zh-Hans / zh-Hant / zh-TW), and writes the
deduped candidates to /tmp/ds_scripts/zhfind/candidates.json, best first.
Two passes: a cheap flat search for id/duration/channel/title, then one -J per video that passes the
duration filter to read its subtitle languages. Read-only: downloads nothing.
Usage: venv/bin/python -I -u scripts/find_zh_videos.py [--limit N] [--out DIR]"""
import json
import os
import re
import subprocess
import sys
import time

YTDLP = '/Users/songtao/Projects/dictation-studio-align/venv/bin/yt-dlp'
PROXY = 'http://127.0.0.1:6268'
MIN_S, MAX_S = 300, 900          # 5-15 min, like the English catalog (83% of it)

# Per-language config: which subtitle tracks count, what to search, where to write candidates.
LANG_CONFIG = {
    'zh': {
        'sub': re.compile(r'^zh($|[-_])', re.I),   # zh, zh-CN, zh-Hans, zh-Hant, zh-TW, ...
        'out': '/tmp/ds_scripts/zhfind',
        'queries': [
            'learn chinese listening practice slow clear',
            'slow chinese comprehensible input',
            'chinese listening practice HSK slow',
            'mandarin chinese listening beginner slow',
            'chinese podcast slow clear learners',
            'slow chinese vlog comprehensible input',
            'learn mandarin through story slow chinese',
            'chinese listening intermediate clear speech',
            '泡茶 chinese listening slow', '慢速中文 听力',
        ],
    },
    'fr': {
        'sub': re.compile(r'^fr($|[-_])', re.I),   # fr, fr-FR, fr-CA, ...
        'out': '/tmp/ds_scripts/frfind',
        'queries': [
            'learn french listening practice slow clear',
            'french comprehensible input slow',
            'french listening practice beginner slow',
            'slow french podcast learners',
            'learn french through story slow',
            'french listening intermediate clear speech',
            'français facile écoute lent',
        ],
    },
    'es': {
        'sub': re.compile(r'^es($|[-_])', re.I),   # es, es-ES, es-MX, es-419, ...
        'out': '/tmp/ds_scripts/esfind',
        'queries': [
            'learn spanish listening practice slow clear',
            'spanish comprehensible input slow',
            'spanish listening practice beginner slow',
            'slow spanish podcast learners',
            'learn spanish through story slow',
            'spanish listening intermediate clear speech',
            'español lento escucha principiante',
        ],
    },
    'ja': {
        'sub': re.compile(r'^ja($|[-_])', re.I),   # ja, ja-JP, ...
        'out': '/tmp/ds_scripts/jafind',
        'queries': [
            'learn japanese listening practice slow clear',
            'japanese comprehensible input slow',
            'japanese listening practice beginner JLPT slow',
            'slow japanese podcast learners',
            'learn japanese through story slow',
            'japanese listening intermediate clear speech',
            '日本語 リスニング ゆっくり',
        ],
    },
    'ko': {
        'sub': re.compile(r'^ko($|[-_])', re.I),   # ko, ko-KR, ...
        'out': '/tmp/ds_scripts/kofind',
        'queries': [
            'learn korean listening practice slow clear',
            'korean comprehensible input slow',
            'korean listening practice beginner TOPIK slow',
            'slow korean podcast learners',
            'learn korean through story slow',
            'korean listening intermediate clear speech',
            '한국어 듣기 천천히',
        ],
    },
}
# Channels that mostly publish one long compilation are less useful; keep per-video anyway.
PER_QUERY = 40


def run(args, timeout=900):
    return subprocess.run([YTDLP, '--proxy', PROXY, '--cookies-from-browser', 'chrome', '--js-runtimes', 'node']
                          + args, capture_output=True, text=True, timeout=timeout)


def search(query, limit):
    r = run(['--flat-playlist', '-J', f'ytsearch{limit}:{query}'])
    try:
        o = json.loads(r.stdout)
    except json.JSONDecodeError:
        print('search parse failed for', query, (r.stderr or '')[:120], flush=True)
        return []
    return [e for e in (o.get('entries') or []) if e.get('id')]


def subtitles(vid, sub_re):
    r = run(['--skip-download', '-J', f'https://www.youtube.com/watch?v={vid}'])
    try:
        o = json.loads(r.stdout)
    except json.JSONDecodeError:
        return None
    subs = [k for k in (o.get('subtitles') or {}) if sub_re.match(k)]
    return {'lang_subs': subs, 'all_subs': list((o.get('subtitles') or {}).keys()),
            'channel': o.get('channel'), 'channel_id': o.get('channel_id'),
            'title': o.get('title'), 'duration': o.get('duration'),
            'upload_date': o.get('upload_date'), 'view_count': o.get('view_count'),
            'description': (o.get('description') or '')[:300]}


def main():
    lang = 'zh'
    limit = PER_QUERY
    args = sys.argv[1:]
    if '--lang' in args:
        lang = args[args.index('--lang') + 1]
    if '--limit' in args:
        limit = int(args[args.index('--limit') + 1])
    cfg = LANG_CONFIG[lang]
    out_dir = args[args.index('--out') + 1] if '--out' in args else cfg['out']
    sub_re, queries = cfg['sub'], cfg['queries']
    os.makedirs(out_dir, exist_ok=True)

    seen, cand = {}, []
    for q in queries:
        es = search(q, limit)
        print(f'search "{q}": {len(es)} hits', flush=True)
        for e in es:
            vid, dur = e['id'], e.get('duration') or 0
            if vid in seen or not (MIN_S <= dur <= MAX_S):
                continue
            seen[vid] = True
            cand.append({'vid': vid, 'duration': dur, 'channel': e.get('channel'),
                         'title': e.get('title'), 'query': q})
        time.sleep(1)
    print(f'\nduration-filtered candidates: {len(cand)}; checking subtitles...', flush=True)

    ok = []
    for i, c in enumerate(cand, 1):
        info = subtitles(c['vid'], sub_re)
        if info is None:
            print(i, c['vid'], 'probe failed', flush=True)
            continue
        c.update(info)
        c['has_lang'] = bool(info['lang_subs'])
        if c['has_lang']:
            ok.append(c)
            print(i, c['vid'], f"{c['duration']}s", f'{lang}:', ','.join(info['lang_subs']) or '-',
                  '|', (c['channel'] or '')[:18], '|', (c['title'] or '')[:40], flush=True)
        else:
            print(i, c['vid'], f"{c['duration']}s", f'no-{lang}', flush=True)
        time.sleep(0.5)

    ok.sort(key=lambda c: -(c.get('view_count') or 0))
    json.dump(ok, open(f'{out_dir}/candidates.json', 'w'), ensure_ascii=False, indent=1)
    by_ch = {}
    for c in ok:
        by_ch.setdefault(c.get('channel') or '?', []).append(c)
    print(f'\nwith {lang} subtitles: {len(ok)} / {len(cand)}')
    print('by channel:', {k: len(v) for k, v in sorted(by_ch.items(), key=lambda x: -len(x[1]))})
    print('->', f'{out_dir}/candidates.json')


if __name__ == '__main__':
    main()
