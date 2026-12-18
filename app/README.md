# align_monitor（mac 端自动精校监控）

看 Auto-Refine 流水线每个阶段的任务和进度，并能一键跑一个阶段。

## 运行

```bash
cd app
flutter run -d macos
```

打 release 包：`flutter build macos`，产物在 `app/build/macos/Build/Products/Release/align_monitor.app`。

## 它做什么

- 顶部是各阶段卡片：下载音频 → 合并/分句/对齐（batch2）→ 审查标记 → dropped 确认 → missing 确认。
  每张卡片显示状态（未开始/进行中/完成）、进度（已处理/总数）、结果摘要。
- 每个阶段一个"运行"按钮：起 `venv/bin/python -I -u scripts/...`，stdout 流式显示在下方黑色日志面板；可"停止"。
- 标"付费"的阶段（dropped/missing 确认，调 DashScope 大模型）会先弹确认再跑。
- 进度是从 align 仓库的日志/结果文件里读的（`new/batch/log_v5.jsonl`、`new/review_marks_v5.json` 等），
  3 秒自动刷新；阶段没跑过也能看到已有进度。

## 关键点

- **macOS sandbox 已关**（`macos/Runner/*.entitlements` 里 `app-sandbox = false`），否则不能起子进程、不能读 align 目录。
- 监控的仓库路径写死在 `lib/main.dart` 的 `kAlignRoot`。
- 付费阶段的 `DASHSCOPE_API_KEY` 从 `dictation-studio-service/.env` 读进子进程环境，不打印。
