import 'package:flutter_test/flutter_test.dart';

import 'package:align_monitor/main.dart';

void main() {
  testWidgets('shows the pipeline title and first stages', (WidgetTester tester) async {
    await tester.pumpWidget(const AlignMonitorApp());
    expect(find.text('Auto-Refine 流水线'), findsOneWidget);
    expect(find.text('下载音频'), findsOneWidget);
    expect(find.text('合并 · 分句 · 对齐'), findsOneWidget);
  });
}
