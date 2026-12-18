import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';

/// The align repo this app watches and runs stages from.
const String kAlignRoot = '/Users/songtao/Projects/dictation-studio-align';

void main() => runApp(const AlignMonitorApp());

class AlignMonitorApp extends StatelessWidget {
  const AlignMonitorApp({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'Auto-Refine Monitor',
        debugShowCheckedModeBanner: false,
        theme: ThemeData(colorSchemeSeed: Colors.indigo, useMaterial3: true),
        home: const MonitorHome(),
      );
}

/// One pipeline stage: how to run it and how to read its progress from disk.
class Stage {
  const Stage({
    required this.id,
    required this.title,
    required this.detail,
    this.command,
    this.paid = false,
    required this.progress,
    this.summary,
  });

  final String id;
  final String title;
  final String detail;

  /// argv to run under the align venv python, e.g. ['scripts/batch2.py']. Null = read-only stage.
  final List<String>? command;
  final bool paid;

  /// (done, total, label) read from result/log files. total may be null when unknown.
  final Future<({int done, int? total, String label})> Function() progress;

  /// One-line result summary to show when the stage has produced output.
  final Future<String?> Function()? summary;
}

class MonitorHome extends StatefulWidget {
  const MonitorHome({super.key});

  @override
  State<MonitorHome> createState() => _MonitorHomeState();
}

class _MonitorHomeState extends State<MonitorHome> {
  final Map<String, ({int done, int? total, String label})> _progress = {};
  final Map<String, String?> _summaries = {};
  final List<String> _log = [];
  Process? _running;
  String? _runningId;
  Timer? _refreshTimer;
  final ScrollController _logScroll = ScrollController();

  List<Stage> get _stages => [
        Stage(
          id: 'download',
          title: '下载音频',
          detail: 'batch.download 把每个视频的音频/字幕抓下来（fetch_audio / batch.py）',
          command: ['scripts/fetch_audio.py'],
          progress: () async {
            final keys = await _readKeys('$kAlignRoot/new/batch/auto_import.json');
            final wavs = await _wavVideoIds('$kAlignRoot/new/audio');
            final done = keys.where((k) => wavs.contains(k.split(':').last)).length;
            return (done: done, total: keys.length, label: '音频');
          },
          summary: () async {
            final keys = await _readKeys('$kAlignRoot/new/batch/auto_import.json');
            final wavs = await _wavVideoIds('$kAlignRoot/new/audio');
            final done = keys.where((k) => wavs.contains(k.split(':').last)).length;
            final extra = wavs.length - done;
            return done == 0
                ? _fileLine('$kAlignRoot/new/fetch.out', tail: true)
                : '$done / ${keys.length} 个视频有音频${extra > 0 ? '（另 $extra 个清单外的旧文件）' : ''}';
          },
        ),
        Stage(
          id: 'batch2',
          title: '合并 · 分句 · 对齐',
          detail: 'batch2.py：Whisper 合并 → 分句 → Qwen3 强制对齐 → 质量检查，写 out_v5',
          command: ['scripts/batch2.py'],
          progress: () async {
            final keys = await _readKeys('$kAlignRoot/new/batch/auto_import.json');
            final log = await _readLog('$kAlignRoot/new/batch/log_v5.jsonl');
            final done = keys.where((k) => log[k]?['status'] == 'ok').length;
            return (done: done, total: keys.length, label: '视频');
          },
          summary: () async {
            final keys = await _readKeys('$kAlignRoot/new/batch/auto_import.json');
            final log = await _readLog('$kAlignRoot/new/batch/log_v5.jsonl');
            final done = keys.where((k) => log[k]?['status'] == 'ok').length;
            final pub = keys.where((k) => log[k]?['publish'] == true).length;
            return done == 0 ? null : '$done / ${keys.length} 个视频完成，$pub 个过质量门槛';
          },
        ),
        Stage(
          id: 'review',
          title: '审查标记',
          detail: 'review_marks_v5.py：给值得人工检查的地方打标记，Parakeet 能裁决的去掉',
          command: ['scripts/review_marks_v5.py'],
          progress: () async {
            final marks = await _countMarksFile('$kAlignRoot/new/review_marks_v5.json');
            return (done: marks == null ? 0 : 1, total: 1, label: marks == null ? '未生成' : '已生成');
          },
          summary: () async {
            final marks = await _countMarksFile('$kAlignRoot/new/review_marks_v5.json');
            if (marks == null) return null;
            final clean = await _countJsonList('$kAlignRoot/new/refined_clean_v5.json');
            return '${marks.videos} 个视频共 ${marks.marks} 处标记，$clean 个视频无标记可标精校';
          },
        ),
        Stage(
          id: 'dropped',
          title: 'dropped 确认',
          detail: 'dropped_confirm_batches.py：大模型听音频判断被删的字幕词有没有说（付费 API）',
          command: ['scripts/dropped_confirm_batches.py'],
          paid: true,
          progress: () async {
            final n = await _countJsonList('$kAlignRoot/new/dropped_llm.json') +
                await _countJsonList('$kAlignRoot/old/dropped_llm.json');
            return (done: n, total: 147, label: '标记');
          },
          summary: () async {
            final n = await _countJsonList('$kAlignRoot/new/dropped_llm.json');
            final o = await _countJsonList('$kAlignRoot/old/dropped_llm.json');
            return (n + o) == 0 ? null : '已判 ${n + o} 处（new $n / old $o）';
          },
        ),
        Stage(
          id: 'missing',
          title: 'missing 确认',
          detail: 'llm_missing_new.py：大模型判断 Whisper 听到的词要不要补进听写稿（付费 API）',
          command: ['scripts/llm_missing_new.py'],
          paid: true,
          progress: () async {
            final n = await _countMarkedKeys('$kAlignRoot/new/llm_missing_v5.json');
            return (done: n, total: 163, label: '标记');
          },
          summary: () async {
            final n = await _countMarkedKeys('$kAlignRoot/new/llm_missing_v5.json');
            return n == 0 ? null : '已判 $n 处';
          },
        ),
      ];

  @override
  void initState() {
    super.initState();
    _refresh();
    _refreshTimer = Timer.periodic(const Duration(seconds: 3), (_) => _refresh());
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    _running?.kill();
    _logScroll.dispose();
    super.dispose();
  }

  Future<void> _refresh() async {
    for (final s in _stages) {
      try {
        _progress[s.id] = await s.progress();
        if (s.summary != null) _summaries[s.id] = await s.summary!();
      } catch (_) {/* keep last good value */}
    }
    if (mounted) setState(() {});
  }

  Future<void> _run(Stage s) async {
    if (s.command == null || _running != null) return;
    if (s.paid) {
      final ok = await _confirmPaid(s);
      if (ok != true) return;
    }
    setState(() {
      _log.clear();
      _log.add('启动：venv/bin/python -I -u ${s.command!.join(' ')}');
      _runningId = s.id;
    });
    final env = await _loadEnv();
    final p = await Process.start(
      '$kAlignRoot/venv/bin/python',
      ['-I', '-u', ...s.command!],
      workingDirectory: kAlignRoot,
      environment: env,
    );
    _running = p;
    p.stdout.transform(utf8.decoder).transform(const LineSplitter()).listen(_appendLog,
        onDone: () => _finish(p));
    p.stderr.transform(utf8.decoder).transform(const LineSplitter()).listen(_appendLog);
  }

  void _finish(Process p) {
    p.exitCode.then((code) {
      if (!mounted) return;
      setState(() {
        _log.add('—— 结束（exit $code）——');
        _running = null;
        _runningId = null;
      });
      _refresh();
    });
  }

  void _appendLog(String line) {
    if (!mounted) return;
    setState(() => _log.add(line));
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_logScroll.hasClients) _logScroll.jumpTo(_logScroll.position.maxScrollExtent);
    });
  }

  void _stop() {
    _running?.kill();
    setState(() => _log.add('—— 已请求停止 ——'));
  }

  Future<bool?> _confirmPaid(Stage s) => showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
          title: const Text('这一步调用付费 API'),
          content: Text('“${s.title}”会调用付费的大模型 API（DASHSCOPE）。确定继续吗？'),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('取消')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('继续')),
          ],
        ),
      );

  Future<Map<String, String>> _loadEnv() async {
    final env = Map<String, String>.from(Platform.environment);
    final f = File('/Users/songtao/Projects/dictation-studio/dictation-studio-service/.env');
    if (await f.exists()) {
      for (final line in await f.readAsLines()) {
        final t = line.trim();
        if (t.isEmpty || t.startsWith('#') || !t.contains('=')) continue;
        final i = t.indexOf('=');
        env[t.substring(0, i).trim()] = t.substring(i + 1).trim();
      }
    }
    return env;
  }

  // ---- progress helpers ----
  Future<List<String>> _readKeys(String path) async {
    final f = File(path);
    if (!await f.exists()) return [];
    final v = jsonDecode(await f.readAsString());
    return v is List ? v.whereType<String>().toList() : [];
  }

  Future<Set<String>> _wavVideoIds(String dir) async {
    final d = Directory(dir);
    if (!await d.exists()) return {};
    return d
        .list()
        .where((f) => f.path.endsWith('.wav'))
        .map((f) => f.path.split('/').last.replaceAll('.wav', ''))
        .toSet();
  }

  /// key -> last log entry for that key (later lines win).
  Future<Map<String, Map<String, dynamic>>> _readLog(String path) async {
    final f = File(path);
    if (!await f.exists()) return {};
    final out = <String, Map<String, dynamic>>{};
    for (final line in await f.readAsLines()) {
      if (line.trim().isEmpty) continue;
      final v = jsonDecode(line);
      if (v is Map && v['key'] is String) out[v['key'] as String] = v.cast<String, dynamic>();
    }
    return out;
  }

  Future<int> _countJsonList(String path) async {
    final f = File(path);
    if (!await f.exists()) return 0;
    final v = jsonDecode(await f.readAsString());
    return v is List ? v.length : 0;
  }

  Future<int> _countMarkedKeys(String path) async {
    final f = File(path);
    if (!await f.exists()) return 0;
    final v = jsonDecode(await f.readAsString());
    if (v is! Map) return 0;
    return v.values.where((x) => x is List && x.isNotEmpty).fold<int>(0, (a, x) => a + (x as List).length);
  }

  Future<({int videos, int marks})?> _countMarksFile(String path) async {
    final f = File(path);
    if (!await f.exists()) return null;
    final v = jsonDecode(await f.readAsString());
    if (v is! Map) return null;
    var videos = 0, marks = 0;
    for (final e in v.values) {
      if (e is List && e.isNotEmpty) {
        videos++;
        marks += e.length;
      }
    }
    return (videos: videos, marks: marks);
  }

  Future<String?> _fileLine(String path, {bool tail = false}) async {
    final f = File(path);
    if (!await f.exists()) return null;
    final lines = (await f.readAsLines()).where((l) => l.trim().isNotEmpty).toList();
    if (lines.isEmpty) return null;
    return tail ? lines.last : lines.first;
  }

  // ---- UI ----
  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('Auto-Refine 流水线'), actions: [
        IconButton(icon: const Icon(Icons.refresh), onPressed: _refresh, tooltip: '刷新'),
      ]),
      body: Column(children: [
        Expanded(
          flex: 3,
          child: ListView(
            padding: const EdgeInsets.all(12),
            children: [for (final s in _stages) _stageCard(s)],
          ),
        ),
        const Divider(height: 1),
        Expanded(
          flex: 2,
          child: Container(
            color: Colors.black87,
            width: double.infinity,
            padding: const EdgeInsets.all(8),
            child: _log.isEmpty
                ? const Center(
                    child: Text('选择一个阶段点“运行”，输出会显示在这里',
                        style: TextStyle(color: Colors.white54)))
                : ListView.builder(
                    controller: _logScroll,
                    itemCount: _log.length,
                    itemBuilder: (_, i) => Text(_log[i],
                        style: const TextStyle(
                            color: Colors.white70, fontFamily: 'Menlo', fontSize: 12, height: 1.3)),
                  ),
          ),
        ),
      ]),
    );
  }

  Widget _stageCard(Stage s) {
    final p = _progress[s.id];
    final running = _runningId == s.id;
    final busy = _running != null;
    final done = p?.done ?? 0;
    final total = p?.total;
    final frac = (total != null && total > 0) ? (done / total).clamp(0.0, 1.0) : null;
    final summary = _summaries[s.id];
    return Card(
      margin: const EdgeInsets.symmetric(vertical: 6),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            _statusIcon(s, running, frac),
            const SizedBox(width: 10),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Text(s.title, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 15)),
                  if (s.paid) ...[
                    const SizedBox(width: 6),
                    _chip('付费', Colors.orange),
                  ],
                ]),
                const SizedBox(height: 2),
                Text(s.detail, style: const TextStyle(color: Colors.black54, fontSize: 12)),
              ]),
            ),
            if (s.command != null)
              running
                  ? FilledButton.tonalIcon(
                      onPressed: _stop, icon: const Icon(Icons.stop), label: const Text('停止'))
                  : FilledButton.icon(
                      onPressed: busy ? null : () => _run(s),
                      icon: const Icon(Icons.play_arrow),
                      label: const Text('运行')),
          ]),
          const SizedBox(height: 10),
          Row(children: [
            Expanded(
              child: LinearProgressIndicator(
                value: running ? null : frac,
                minHeight: 6,
                borderRadius: BorderRadius.circular(3),
              ),
            ),
            const SizedBox(width: 10),
            Text(
              total == null ? (p?.label ?? '') : '$done / $total',
              style: const TextStyle(fontFamily: 'Menlo', fontSize: 12),
            ),
          ]),
          if (summary != null) ...[
            const SizedBox(height: 8),
            Text(summary, style: const TextStyle(color: Colors.black87, fontSize: 12)),
          ],
        ]),
      ),
    );
  }

  Widget _statusIcon(Stage s, bool running, double? frac) {
    if (running) {
      return const SizedBox(
          width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.5));
    }
    if (frac != null && frac >= 1.0) return const Icon(Icons.check_circle, color: Colors.green);
    if ((frac ?? 0) > 0) return const Icon(Icons.timelapse, color: Colors.indigo);
    return const Icon(Icons.radio_button_unchecked, color: Colors.black38);
  }

  Widget _chip(String text, Color color) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
        decoration: BoxDecoration(
            color: color.withValues(alpha: 0.15),
            borderRadius: BorderRadius.circular(4),
            border: Border.all(color: color.withValues(alpha: 0.5))),
        child: Text(text, style: TextStyle(color: color, fontSize: 10, fontWeight: FontWeight.w600)),
      );
}
