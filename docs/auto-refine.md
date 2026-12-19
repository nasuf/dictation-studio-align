# 字幕自动精校（auto-refine）

把 YouTube 的人工字幕变成适合听写的句子：每句是一句完整、真人说出的话，起止时间贴着音频，句与句首尾相接。没把握的地方留下审核标记（review marks），交给管理员在后台精校页面检查；整体质量达标且没有标记的视频直接标为 refined。全程不改 visibility。

规则来源（用户 2026-12-10 确定）：
- 不是真人发音的文字一律不留：声音描述、句首的人名标签、`(Video)` 这类提示、署名。频道后台的 transcript filters 也一并应用。
- 句子之间首尾相接，不纠结停顿归哪句。
- 不同说话人的短句不合并；短句只并入完整的相邻句，长句按句意拆成 5–28 词。

**现行版本是 v5**（2026-12-16 起，用户选定）：句子时间用 Qwen3-ForcedAligner（Apache-2.0），合并时用 Parakeet 给两边文字打分。之前的 v4 用 MMS_FA 做这两件事，MMS_FA 是 CC-BY-NC 非商用许可，本产品收费，所以停用。v4 只留作复现评估，规则见文末“附录：v4 规则”。

**本文档随规则实时更新**：改了阈值、规则、流程，或往线上写了东西，就在同一次改动里更新这里。正文写现在实际运行的规则，历史和试验结果写在“优化计划”和“变更记录”里。

## 代码位置

自动精校的全部代码、文档和监控 app 都在 `dictation-studio-align` 仓库（本机 `~/Projects/dictation-studio-align/`，远端 `git@github.com:nasuf/dictation-studio-align.git`）。后端 `dictation-studio-service` 只保留手动精校（`content/transcript_service.py` 的 `save_review_marks`、`mark_refined`，后台编辑器，`review_log`），里面没有自动精校代码。

仓库里只跟踪 `scripts/`、`docs/`、`app/` 和顶层的小配置。`venv/`、`models/`、`new/`、`old/`、`eval/` 被 `.gitignore` 排除：音频、模型、缓存、中间结果都能重新生成，合计约 25 GB。不能重新生成的数据另外备份（见“数据和备份”）。注意 `new/` 下面的选片和导入脚本（`new/select.py`、`fetch.py`、`clarity.py`、`refine_loop.py`、`import_new_prod.py` 等）也因此没有进 git。

只有一个 Python 环境 `venv/`（torch/torchaudio 2.8、mlx_whisper、mlx_audio、parakeet_mlx、yt-dlp）。原来的 `venv_qwen/` 没有独有的包，2026-12-18 删掉了。

主流程用到的文件：

| 文件 | 作用 |
| --- | --- |
| `scripts/batch2.py` | **主流程（v5）**：下面各步串起来，再做质量检查。输出 `new/batch/out_v5/`、日志 `new/batch/log_v5.jsonl` |
| `scripts/crosscheck_batch.py` | Whisper 转写（带缓存）、Whisper 自检、文字归一化 `spoken()` |
| `scripts/clean.py` | 第 1 步：去掉字幕里不是发音的文字 |
| `scripts/merge.py` | 第 2 步的框架：差异段、特征、调换语序、段内插入、拼接。`merge.decide` 是 v4 的规则，v5 不直接用 |
| `scripts/qwen_decide.py` | 第 2 步 v5 的决定规则 `decide()` |
| `scripts/qwen_merge.py` | 第 2 步 v5 的打分 `score()`：Parakeet 听到的词占比 |
| `scripts/parakeet_words.py` | Parakeet-TDT-0.6B-v3 转写（第二个 ASR），带缓存 `words_for()` |
| `scripts/segment.py` | 第 3 步：分句，合并短句、拆分长句 |
| `scripts/qwen_align_sentences.py` | 第 4 步：Qwen3-ForcedAligner 对齐每句的时间 |
| `scripts/qwen_review_marks.py` | 第 5、6 步 v5 的 `text` 标记规则和发布门槛 |
| `scripts/review_marks.py` | 第 6 步：生成全部审核标记 `marks_of()` |
| `scripts/vote_parakeet.py`、`scripts/auto_resolve.py` | 第 6 步：用 Parakeet 投票自动裁决标记（P1-1） |
| `scripts/review_marks_v5.py` | 新批次：标记减去自动裁决掉的，输出 `new/review_marks_v5.json`、`new/refined_clean_v5.json` |
| `scripts/prod_v5/` | 第 7 步：在容器里读写线上（导出状态、分组、生成计划、写入、核对） |
| `scripts/audio_metrics.py` | 清晰度（clarity）和语速（wpm） |
| `scripts/batch2_v5.py` | 在评估集上跑 v5（输出 `eval/out_v5`） |
| `scripts/old_v5.py` | 旧批次用 v5 重跑（输出 `old/batch/out_v5`） |
| `scripts/eval_v5.py`、`eval_votes.py`、`eval_timing.py` | 评估：和人工精校版本比较 |
| `scripts/batch2_v4.py` | 冻结的 v4 主流程，只给 `eval_refine.py`、`eval_v4.py` 复现 v4 用 |
| `new/` | 补充新视频：选片、下载字幕和音频、清晰度筛选、导入 |

大模型裁决和线上标记处理用到的文件（第 6 步“第二层”和第 7 步）：

| 文件 | 作用 |
| --- | --- |
| `scripts/llm_judge.py` | 调用能听音频的大模型：`judge()`（第一版，一次调用）、`judge_v2()`（第二版，先盲听再裁决） |
| `scripts/eval_llm.py` | 在评估集上跑 `judge`/`judge_v2`（`--v2`），`--report` 只重算 |
| `scripts/llm_missing_new.py` | 新批次 `missing` 标记送 `judge_v2`，输出 `new/llm_missing_v5.json` |
| `scripts/judge_missing_prod.py` | 线上现有 `missing` 标记送 `judge_v2`（标记和上下文取线上状态，新旧批次都行），参数是工作目录，输出 `<目录>/judged.json` |
| `scripts/build_missing_plan.py` | 由 `judged.json` 生成删除 `missing` 标记的计划（格式和 `dropped` 的一样，`apply_dropped.py`/`verify_dropped.py` 直接用）和抽样试听页 |
| `scripts/text_listen.py` | “词已确认”的 `text` 标记抽 20 处生成试听页，判断时间到底对不对 |
| `scripts/dropped_confirm_batches.py` | 线上 `dropped` 标记送 `judge_v2`，输出 `new/dropped_llm.json`、`old/dropped_llm.json` |
| `scripts/dropped_round2.py` | `dropped` 第二轮：按盲听转写分档（go1/go2/said/said_not_kept/mid） |
| `scripts/build_dropped_plan.py`、`apply_dropped.py`、`verify_dropped.py` | 只删标记的写入流程：生成计划、容器里写入（`--dry-run`）、独立核对 |
| `scripts/eval_text_llm.py`、`text_confirm_batches.py` | `text` 标记：大模型判“这句的词是不是正好是说的” |
| `scripts/build_text_plan.py`、`apply_text_detail.py`、`verify_text_detail.py` | `text` 标记只改说明的写入流程 |
| `scripts/eval_text*.py`、`eval_boundary.py`、`eval_mark_detail.py` | `text` 标记和时间判据的评估 |
| `scripts/eval_time_fix*.py`、`time_fix_listen.py` | 时间修复的评估和试听页（结论：不采用） |
| `scripts/eval_mfa.py` | MFA 对比评估（结论：不换） |
| `scripts/find_zh_videos.py` | 多语言找片：按语言搜 YouTube，筛 5–15 分钟、有该语言人工字幕的视频（`--lang zh/ja/ko/es/fr`） |
| `app/` | 监控 app `align_monitor`（Flutter macOS），见“监控 app” |

依赖 Apple Silicon（Whisper、Parakeet、Qwen 都用 MLX），所以在 Mac 上跑，不在服务器上跑。

模型（都在本机 `models/` 或 Hugging Face 缓存里）：

| 模型 | 用途 | 许可 |
| --- | --- | --- |
| `mlx-community/whisper-large-v3-turbo` | 主 ASR，词级时间 | MIT |
| Parakeet-TDT-0.6B-v3（`models/parakeet-tdt-0.6b-v3`） | 第二个 ASR：合并打分、`text` 标记、自动裁决 | CC-BY-4.0 |
| Qwen3-ForcedAligner-0.6B 8bit（`models/qwen3-forcedaligner-0.6b-8bit`，`mlx-community` 固定版本 `0e1a68e9`） | 句子时间 | Apache-2.0 |

## 总流程

```
人工字幕 SRT ─► 1 清洗 ─► 2 与 Whisper 合并 ─► 3 分句 ─► 4 Qwen 对齐 ─► 5 质量检查 ─► 6 审核标记 ─► 7 写线上
                 ▲            ▲      ▲                        ▲               ▲             ▲
音频 16k wav ─► Whisper 词级时间 ┘      │                        │（窗口和锚点）     │             │
            └─► Parakeet 词级时间 ──────┘（两边文字打分）──────────┼───────────────┘（听到多少）─┘（自动裁决）
```

（第 1 步用 Whisper 判断括号和标签里的话是否说出来了。）

每个视频独立处理，结果写到 `out_v5/<channel>__<video>.json`：`key`、`duration`、`transcript`（最终句子）、`review`（每句的时间和信号）、`quality`（整片指标）、`merge`（每处合并的特征和决定）。日志 `log_v5.jsonl` 每个视频一行（`ok`、`skipped`、`error`），已记录的视频重跑时会跳过。每个视频约 12–20 秒（已有 Whisper 和 Parakeet 缓存时）。

## 0. 输入与前置检查

- 字幕：视频的 `original_transcript`（没有就用 `transcript`），即导入时 SRT 解析出的 `{start, end, transcript}` 行。
- 音频：yt-dlp 下载最佳音轨，ffmpeg 转成 16 kHz 单声道 wav。
- Whisper：`mlx-community/whisper-large-v3-turbo`，`language='en'`，开启词级时间戳，结果缓存在 `batch/whisper/<id>.json`。Whisper 会把 "90,000" 拆成 "90" 和 ",000"，读取时合并回去。
- Parakeet：`parakeet_words.words_for()`，整段音频按 120 秒一块、块间重叠 15 秒转写，得到 `[{word, start, end, conf}]`（`conf` 取词内各 token 置信度的最小值），缓存在 `parakeet/<id>.json`。没有缓存时当场转写。Parakeet 和 Whisper 来源不同，两者都听到的内容更可信。

**Whisper 自检**（`crosscheck_batch.whisper_problems`）：Whisper 偶尔会整段出错，一种是比字幕结束早 30 秒以上就停了，另一种是同一段话连续重复 3 次以上、而这段时间里字幕有 15 个词以上。两种都会让合并删掉真实的字幕词。发现后关掉 `condition_on_previous_text` 再转写一次（循环正是前文提示引起的），保留问题更少的那份，另一份存成 `<id>.first.json`，每个视频只重转一次。剩下的问题记在 `quality.whisper_redone`。2026-12 新补的 416 个视频里有 13 个这样的视频，重转后都没有问题了。

遇到以下情况跳过（日志里 `status: skipped`），视频保持原样：

| 原因 | 判断方式 |
| --- | --- |
| `no_transcript` | 没有字幕行 |
| `not_english` | 字母中非 ASCII 超过 30% |
| `no_punctuation` | 每 100 词不到 2 个句末标点（自动字幕没有标点，没法分句） |
| `no_audio_or_whisper` | 没有音频或 Whisper 结果 |
| `nothing_spoken` | 清洗和合并后没有句子 |
| `bad_times` | 对齐后出现重叠或长度为 0 的句子 |

**文字归一化** `spoken()`：比较字幕和 Whisper 之前，两边都转成同样的形式。转成小写，只保留字母和撇号；数字转成英文读法，1100–2099 按年份读（1984 → nineteen eighty-four）；`%` 转成 percent，`II`/`III` 转成 two/three；按空格和连字符切词。下文的“词”都指归一化后的词。

## 1. 清洗：去掉不是发音的文字（`clean.py`）

逐行处理，保留行数（后面分句要用行尾信息）：

1. **署名行**：以 Transcriber、Translator、Reviewer、Subtitles by、Captions by 等开头的整行去掉。
2. **频道过滤词**：后台给频道配置的 transcript filters 不分大小写删除。以 `:` 结尾或带括号的（`Neil:`、`[Narrator]`）视为说话人标签，删掉后留一个说话人切换标记。
3. **声音描述**：括号里含 laugh、applause、music、cheer、sigh、gasp、inaudible、noise 等词的；`♪…♪`；BBC 那种全大写无括号的写法（`CHEERING AND APPLAUSE`）。
4. **说话人切换**：`>>` 和行首的 `- ` 换成说话人切换标记，不留文字。
5. **屏幕文字**：`[Text]`、`[Logo]`、`[On-screen text]` 和行首的 `Text:` 标记的是画面上的字，不是念出来的话（StoryCorps 的开场说明、片尾署名和 logo）。从标记开始，往后连续几行 Whisper 都没听到的一并删掉，遇到说话人标签、下一个屏幕文字标记或 Whisper 听到的行为止。如果标记所在的行 Whisper 听到了，只删标记本身。
6. **说话人标签** `Name:`。下面几种情况都按标签删除，删掉后留说话人切换标记：
   - 句首出现的人名，即多个词、带头衔（Dr、Mr…）或全大写的名字；
   - 同一个名字作为标签出现了两次及以上的，不管在什么位置。

   其余的 `Xxx:`，Whisper 听到了就保留（比如 "Here's the thing:" 这种）。
7. **括号内容** `(…)`、`[…]`：用 Whisper 判断是否说出来了。括号里的词有一半以上被 Whisper 听到（以连续两词以上的匹配计）就保留，方括号的去掉括号只留词；否则整段删除。如果删掉的是行首 3 词以内的短括号且后面还有字，按说话人切换处理（`(Emily) ...`）。

“Whisper 听到”统一指：用 `difflib.SequenceMatcher` 对齐两边的词序列，落在长度 ≥2 的匹配块里的词。

## 2. 与 Whisper 合并：以音频为准校正文字（`merge.py`）

人工字幕常有省略、改写或顺序调整，而听写要的是真正说出来的话。这一步先按字幕和 Whisper 一致的地方切出若干段，再逐段决定用哪边。

**锚点与差异段**：对齐两边的词序列，长度 ≥3 的匹配块是锚点（`ANCHOR = 3`）。锚点之间两边不一致的地方是一个差异段（region），记下段内的字幕词、Whisper 词，以及前后锚点在 Whisper 里的时间 `t0`–`t1`。第一个锚点之前的段记作 `lead`，最后一个锚点之后的段记作 `trail`。

**每段的特征**：

- `nc`、`nw`：字幕和 Whisper 在段内的词数。
- `conf`：Whisper 段内词的平均概率。所在 Whisper 片段的 `compression_ratio > 2.4` 或 `no_speech_prob > 0.6` 时记为 0，这是 Whisper 编造内容的典型信号。
- `sc`、`sw`（`qwen_merge.score`）：字幕文字和 Whisper 文字各自有多少词被 Parakeet 在这段时间里听到。取 Parakeet 在 `t0`–`t1` 前后各放宽 0.3 秒内的词，两边都归一化后用 `SequenceMatcher` 按顺序匹配，匹配上的词数除以这边的词数，范围 0–1。只有字幕词的段，时长至少按每词 0.3 秒算（`SECONDS_PER_WORD`），因为 Whisper 可能漏掉一段话，再把后面的词拉长盖过去。
- `near`：差异段前后各 12 个字幕词，用来判断单位是不是已经用符号写在字幕里了。

**决定** `qwen_decide.decide()`，结果是 `caption`（保留字幕）、`whisper`（换成 Whisper）或 `drop`（删掉字幕词）。按下表从上到下判断，先满足的生效：

| 情况 | 规则 |
| --- | --- |
| 开头或结尾（`lead`/`trail`） | 从不采用 Whisper（多半是广告、片尾，或 Whisper 在音乐上编出来的话）。只有字幕词 ≥2 个（`DROP_WORDS`）、Whisper 一个都没有、且 `sc < 0.2`（`MISSING`）时删掉字幕词 |
| Whisper 有赞助口播而字幕没有（`SPONSOR`：thanks to X for sponsoring、sponsored by、promo code、free trial、link in the description、supporting PBS 等） | 保留字幕 |
| 两边都有词，Whisper 这边只是单位（degrees、celsius、km、per hour、mph、percent… 和数字），而 `near` 里已有数字+符号的写法（`°`、`37C`、`100km/h`、`14mph`） | 保留字幕（`unit_again`） |
| 两边都有词，读出来是同一串字母（`flat()`：缩写展开 who'll = who will、gonna = going to、kinda = kind of；WWII = World War Two；sixties = 60s） | 保留字幕 |
| 两边都有词，字母相似度 ≥0.7（`ALIKE`）且长度比在 0.75–1.33 | 同一句话的不同拼写（人名、英式拼写），保留字幕 |
| 两边都有词，Whisper 词更多（`nw > nc`），`conf ≥ 0.95`（`CONDENSED_SURE`）、`sw ≥ 0.8`（`FITS`）、`sw − sc ≥ 0.4`（`CONDENSED_BETTER`），且不是重复词 | 字幕是压缩过的说法，采用 Whisper |
| 两边都有词，其他情况 | 同时满足 `max(nc, nw) ≥ 3`（`REPLACE_WORDS`）、`conf ≥ 0.95`（`REPLACE_SURE`）、`sw ≥ 0.8`、`sw − sc ≥ 0.6`（`REPLACE_BETTER`）才采用 Whisper，否则保留字幕 |
| 只有 Whisper 词，且是 `near` 里已有的单位 | 保留字幕（不补） |
| 只有字幕词 | `nc ≥ 2` 且 `sc < 0.2`（Parakeet 几乎没听到：剪掉的、唱的、拟声）就删掉，否则保留 |
| 只有 Whisper 词，是话语标记（you know、I mean、sort of、kind of、I think、you see、I guess、or whatever，可带 and/so/but/like/yeah/well/just，最多 6 词） | `conf ≥ 0.5`（`DISCOURSE_SURE`）时补上 |
| 只有 Whisper 词，其他情况 | `conf ≥ 0.85`（`INSERT_SURE`）、`sw ≥ 0.8`、不全是 uh/um/er/erm/mm/hmm/mhm 之类的填充词、也不是重复词时补上。**但 6 词以上的插入（`LONG_WORDS`）要求 `conf ≥ 0.97`（`LONG_SURE`）**，否则不补 |

“重复词”指至少 6 个词、但不同的词占比不到 40%（`REPEAT`），这是 Whisper 幻觉的特征。

为什么 v5 的门槛比 v4 高：Parakeet 和 Whisper 都是 ASR，Whisper 多听出来的词 Parakeet 往往也会“听到”，比 v4 用的 MMS 对齐得分更容易让 Whisper 的写法过关。按 v4 的阈值直接换成 Parakeet 打分，评估集上文字错误更多（每 100 词 0.42 处，v4 是 0.36）。调高后是 0.357。6 词以上的插入要 0.97，是因为评估集里这类插入多是背景人声和插入的片段（如 "Should I help a blind person on the streets?"），人工版本都没有收。

**调换语序** `resolve_moves()`：一个保留下来的纯字幕段（≥3 词），如果它的词有 80% 以上出现在 15 秒内某个采用 Whisper 的段里，说明字幕只是把话挪了位置，这段字幕副本删掉。

**段内插入** `inside_inserts()`：在保留字幕的段里再逐词比一次。Whisper 独有的话语标记直接补上；其余 Whisper 独有的词记成 `unmatched`，交给审核标记处理。

**拼接**：

- 换进来的 Whisper 词，能和字幕词对上的（字母相似度 ≥0.8，且不是同一个词的另一种形态，比如 that's 和 that）沿用字幕的拼写。
- 替换处两侧的字幕词，标点和首字母大小写跟 Whisper 一致，这样句子仍然在说话人停下的地方结束。
- 修正 Whisper 的空格习惯：`trade -offs` → `trade-offs`，`U .S.` → `U.S.`，`ma 'am` → `ma'am`。
- 字幕的 "8pm" 后面跟着 Whisper 的 "p.m." 时，只保留一次。

## 3. 分句（`segment.py`）

参数：`min_words = 5`、`max_words = 28`、`min_part = 8`。只处理文字，不涉及时间；一个句子的一半从不和另一个句子的一半拼在一起。

1. **切成片段**：按句末标点（`.?!`，可带右引号或右括号）后面跟大写字母的位置切开。缩写和姓名首字母（Dr.、Mr.、U.S.、e.g.、"Kenneth C. Griffin"）不当作句末。记下三种信息：每行最后一个片段（行尾 `eol`）、说话人切换后的第一个片段（`speaker`）、被清空的行（`gap`，原本是声音描述或标题卡，表示这里有一段不说话）。
2. **拼成完整句**：片段依次累积，遇到句末标点或 `gap` 就结束一句。遇到说话人切换时，先把当前句结束。
3. **合并短句**：不到 5 词的句子并入相邻的完整句，在前后两句里选词数少的那个，但合并后不能超过 28 词。跨说话人的不合并（不同人的短句各自保留），中间有 `gap` 的也不合并。反复执行，直到没有可合并的。
4. **拆分长句**：超过 28 词的句子在从句边界处拆开，两边都至少 8 词。边界按强度选：破折号、冒号、分号最强（3），逗号次之（2），连词（and、but、so、because、which、when…）前面最弱（1）。同等强度时选最靠近中间的位置。递归拆，直到每段都不超过 28 词。
5. 只剩标点的片段（落单的右引号）并入前一句。

## 4. 强制对齐：每句的时间（`qwen_align_sentences.py`）

用 Qwen3-ForcedAligner-0.6B（MLX 8bit，经 `mlx_audio.stt.load`，模型只加载一次）。它输入一段音频和已知文字，给出每个词的开始和结束时间，不给对齐得分。

- **Whisper 锚点**（`batch2.anchors`）：所有句子的词（归一化后）和 Whisper 的词序列做 `SequenceMatcher`，只认长度 ≥2 的匹配块。每句取落在匹配块里的第一个词的 Whisper 开始和最后一个词的 Whisper 结束作为锚点，匹配上的词少于 2 个的句子没有锚点。同时记下每句被 Whisper 听到的词占比 `heard`。
- **切窗口**：Qwen 在很长的音频上偏差大，所以按窗口对齐。句子依次累积，到第 k 句时，如果 k 和 k+1 两句都有锚点，且窗口已经超过 50 秒（`WINDOW`），就在两个锚点的中点切开。最后一个窗口到音频结尾。（代码里还有 `HARD = 240`，但只在两句都有锚点时才检查，实际不起作用：没有锚点的长段会一直延长到下一个两句都有锚点的位置。）
- **对齐**：每个窗口截出音频写成临时 wav（`/tmp/qwen_win/w.wav`），把窗口内各句的词连成一串交给 Qwen，`language='English'`。Qwen 会丢掉单独的破折号之类的符号，所以按归一化后的词用 `SequenceMatcher` 把 Qwen 的结果匹配回每个词。每句的说话范围取它第一个匹配词的开始到最后一个匹配词的结束（加上窗口起点）。
- **补空**：某句一个词都没匹配上时，用它的 Whisper 锚点；也没有锚点时，接在上一句后面占 1 秒。
- **压扁的句子**：Qwen 偶尔把一整句压到一个时间点，上一句被拉长盖过它。3 词以上（`COLLAPSED_WORDS`）、每词不到 0.06 秒（`COLLAPSED`）、且有锚点的句子，改用 Whisper 锚点，上一句的结束截到锚点开始处（至少留 0.05 秒）。新批次 37,565 句里有 3 句，评估集里没有。这些句子记在 `review[].realigned`。
- **去重叠**：某句的开始早于上一句的结束时，推到上一句结束处，结束至少比开始晚 0.05 秒。
- **首尾相接**：句子实际说话的范围是 `spokenStart`–`spokenEnd`。第一句从 `spokenStart − 0.15` 开始（`PAD`）。其后每句从 `min(上一句 spokenEnd + 0.15, 本句 spokenStart)` 开始，到下一句开始时结束。最后一句到 `spokenEnd + 0.15` 结束，不超过音频长度。这样句与句之间没有空隙，播放每句时前后各多留一点余量。
- `meanScore` 记 `None`，`weakWords` 为空（Qwen 没有得分）。下游据 `meanScore is None` 识别这是 v5 的结果。

速度：每个视频对齐 2–7 秒。

**每句的复核信号**（写在 `review[]`，第 5、6 步用）：

| 字段 | 含义 |
| --- | --- |
| `anchor` | Whisper 锚点 `[开始, 结束]`，没有时为 `null` |
| `off` | Qwen 的说话范围离锚点多远：`max(|spokenStart − 锚点开始|, |spokenEnd − 锚点结束|)`，没有锚点时为 `null` |
| `heard` | 这句的词被 Whisper 听到的比例（上面锚点的匹配） |
| `pheard` | 这句的词被 Parakeet 在 `spokenStart`–`spokenEnd`（前后放宽 0.3 秒）里听到的比例 |
| `flags` | `off whisper`（`off > 1.0`）、`not heard`（`heard < 0.5`），只供统计 |
| `realigned` | 是否按“压扁的句子”改用了锚点 |

## 5. 质量检查（`batch2.py` + `qwen_review_marks.py`）

**句子级 `text` 判定**（`qwen_review_marks.text_marked`）：4 词以上（`ROW_WORDS`，按空格计）的句子，满足下面任一条就算“可疑”：

- `off > 1.5` 秒（`OFF`）：Qwen 把它放在离 Whisper 听到的位置很远的地方；
- `pheard < 0.7` 且 `heard < 0.7`（`PHEARD`、`HEARD`）：两个 ASR 都只听到不到七成的词，文字可能不是实际说的，或者音乐、噪音盖住了人声。

依据：评估集 13.8k 句里这条规则选出 273 句，34% 确实有问题（文字和人工版本不同，或起止相差超过 1 秒）；v4 的 MMS 低分规则选出 114 句，28% 有问题。

整个视频的指标（`quality`）：

| 指标 | 含义 |
| --- | --- |
| `agreement` | 合并前的字幕词里，Whisper 也听到的比例（长度 ≥3 的锚点覆盖的字幕 token 占比） |
| `text_marked_share` | 被 `text_marked` 判为可疑的句子比例 |
| `off_share` | 带 `off whisper` 标志的句子比例（只报告，不作门槛） |
| `whisper_words_added`、`caption_words_dropped`、`regions_changed` | 合并改了多少 |
| `whisper_redone` | 第 0 步 Whisper 重转后剩下的问题（只在重转过时有） |

**发布门槛**（`qwen_review_marks.publish`）：`agreement ≥ 0.90`（`AGREEMENT`）且 `text_marked_share ≤ 0.10`（`MARKED_SHARE`）时 `publish = true`。在 228 个评估视频上这道门槛拦下 10 个，其中 6 个确实是差视频（每 100 词编辑超过 1 处，或超过 10% 的句子起止相差超过 1 秒）。评估集里一共有 52 个差视频，门槛只拦下一小部分：剩下的大多是整段计时偏（人工版本按画面切句），或字幕本身改写多，单看机器信号分不出来。

## 6. 审核标记（`review_marks.py`）

审核标记会出现在后台精校编辑器的 To check 列表里。每条标记的格式是 `{start, end, kinds, detail}`，按时间锚定，所以句子被合并或拆分后，标记仍然能找到对应的行。只在“值得人工检查”的地方打标记。`kinds` 只能取 `text`、`time`、`added`、`changed`、`dropped`、`missing`（后端 `REVIEW_KINDS`）。`detail` 是给管理员看的英文说明，原文最多引用 160 个字符。

| kind | 何时标记 | `detail` | 依据 |
| --- | --- | --- | --- |
| `text` | 第 5 步 `text_marked` 判为可疑的句子 | `off > 1.5` 时："Placed X s from where the words were heard: the times may be off, or the words may not be what was said."；否则："Little of this was heard here: the words may not be what was said (music or noise may cover the voice)." | 见第 5 步 |
| `text` | 句首像没念出来的说话人名字（`Name:`，1–3 个大写开头的词或全大写加数字，或 `Xxx's yyy:`；排除 Is、Was、Or、But、For、And、So、Here、There、Then、This、That、What、Why、How、When 开头的） | "Starts with “Name:”, maybe a speaker name that isn't spoken." | 清洗阶段可能漏掉的标签 |
| `changed` | 合并时把字幕词换成了 Whisper 的（两边都有词、决定是 `whisper`） | "Captions had “…”; changed to what was heard: “…”" | 改动了原字幕，需要确认 |
| `dropped` | 合并时删掉了字幕词（决定是 `drop`，包括调换语序删掉的副本） | "Removed caption words the audio doesn't have: “…”" | 同上 |
| `added` | 补进了 6 个词以上（`ADDED_WORDS`，按空格计）的纯 Whisper 内容 | "Added from the audio: “…”" | 防止混进广告或编造的段落；更短的补充在已审核视频里全部被保留了 |
| `missing` | 保留字幕的差异段里，Whisper 独有的一串词（`unmatched`）：至少 2 个词（`MISSING_WORDS`）、`conf ≥ 0.6`（`MISSING_SURE`），且不是赞助口播（`SPONSOR` 还认念出来的网址，如 “brilliant .org slash wendover”），也不是附近句子（前后 1 秒内）里换了写法的同一内容：网址（字幕写 `brilliant.org/wendover`，字母重合 ≥85%）或单位（字幕写 `37ºC`、`100km/h`、`14.6mph`） | "Whisper heard “…” here, not in the text." | 单个漏词在已审核视频里大约 30 次只有 2 次被人工补上。网址和单位这两类是误报，占新补视频标记的 13% |

`time` 这一类后端支持，v5 目前不生成（旧批次里有 2 处是更早的规则写的）。

同一个标记（kind 和 detail 都相同）在时间上重叠的，只保留一条。起止时间保留 3 位小数，纯插入的标记至少 0.05 秒长。

`off whisper` 和 `not heard` 不单独打标记，只通过上面的 `text` 规则起作用。

### 自动裁决（P1-1，Parakeet 投票）

标记生成后，再用 Parakeet 判断一次，能确定的就不留给人工（`vote_parakeet.votes_of` + `auto_resolve.settled`）。对每处标记，取 Parakeet 在这段时间（前后放宽 0.3 秒）里听到的词，算两边各自独有的词有多少被 Parakeet 听到：

- `changed`：字幕独有的词 `fc`、Whisper 独有的词 `fw`（两边 diff 出来的）；
- `dropped`：被删掉的字幕词 `fc`；
- `missing`、`added`：Whisper 的词 `fw`。

判定 `verdict()`：只有一边有独有词时，听到 ≥80%（`YES`）判这边对，≤34%（`NO`）判另一边对，中间是 `unsure`。两边都有时，一边 ≥80% 且另一边 ≤34% 才判，否则 `unsure`。

| kind | 自动去掉标记的条件 | 依据（评估集） |
| --- | --- | --- |
| `missing` | Parakeet 也没听到 Whisper 那几个词（判 `caption`） | 23 / 23 对 |
| `changed` | Parakeet 听到的是 Whisper 的词（判 `whisper`），且两边不是只差缩写（who'll / who will、kinda / kind of、gonna、wanna、gotta、ok、can't、won't、ain't、n't、'll、'm、're、'd、's、've） | 排除缩写后 25 / 26 对。只差缩写时 ASR 写的是规范形式，4 处里 2 处字幕对 |
| `added` | Parakeet 也听到了（判 `whisper`） | 9 / 9 对 |
| `dropped`、`text` | 不自动裁决 | `dropped` 错的多是第二个说话人的小声插话，两个 ASR 都听不到；`text` 涉及时间，Parakeet 看不出 |

一处标记对应多次投票时，全部投票都满足条件才去掉。新批次 v5 用 `scripts/review_marks_v5.py` 做这一步。

**结果**：`publish = true` 且自动裁决后没有任何标记的视频，可以直接标为 refined。其余视频写入剩下的审核标记，保持未精校状态，等人工检查。

新批次 382 个视频（v5）：自动裁决后剩 670 处标记、256 个视频（`text` 431、`missing` 163、`dropped` 64、`changed` 12、`added` 0），126 个视频可以直接标 refined。

### 第二层：能听音频的大模型确认（P1-2）

Parakeet 投票裁决不了的标记，再交给能听音频的大模型。大模型**只用来确认“现在的文字是对的”、去掉标记**，从不用来改字幕文字：评估集上它判“要补词/要把词放回去”时大多是错的（见下面的评测汇总）。

**调用**（`scripts/llm_judge.py`）：

- 模型 `qwen3.8-omni-flash`，DashScope 的 OpenAI 兼容接口（`https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions`），流式。密钥只从环境变量 `DASHSCOPE_API_KEY` 读（本机从 `dictation-studio-service/.env` 用 `set -a && source … && set +a` 读入），不写进代码和日志。
- 请求一定要带 `timeout=(10, 30)`（连接 10 秒、两次数据之间 30 秒）。用 `timeout=120` 时流式请求会在中途挂住很久。每次调用最多试 3 次（`ATTEMPTS`），间隔 2、4、6 秒。
- 音频片段：标记的 `t0 − 1` 到 `t1 + 1` 秒（`PAD = 1.0`），超过 30 秒（`MAX_CLIP`）的从中间截 30 秒；16 kHz 单声道 PCM16 wav，base64 放在 `input_audio` 里。
- 缓存：结果按（视频、片段起止、模型）和（视频、kind、起点、字幕词、Whisper 词、模型）缓存成 JSON，重跑不重复付费。缓存目录由调用方指定（评估集 `eval/llm_cache_v2/`，新批次 `new/llm_cache_v2/`，线上重判 `/tmp/ds_scripts/missingprod/llm_cache/`）。

**第二版 `judge_v2`（现在用的）分两次调用**：

1. **盲听**：只给音频，不给任何文字。要求逐字写下听到的话，包括起头、重复的词，不写没说的；换说话人换行，唱的写成 `[sung: …]`，片段、电视、资料画面、人群的声音写成 `[background: …]`。输出 `{"heard": "…"}`。
2. **裁决**：再给一次音频，加上第 1 步它自己的听写、前后句（`before`/`here`/`after`，取自当前字幕）、字幕和 Whisper 在这里的文字，以及取舍规则 `RULES`。**不给 Parakeet 的文字**（第一版给了，结果一半的 `heard` 是照抄 Parakeet）。输出 `{choice: caption | whisper | other, text, type, confidence, reason}`；`type` 是 `body`（正文）、`filler`（口头零碎、起头、重复半句）、`ad`、`intro`、`outro`、`offscreen`（画外的人）、`background`、`sung`、`unclear`。

`RULES` 照本文档已有的原则写，没有按评估集的个别例子调：

- 频道上传的字幕是起点。
- 字幕漏掉的词，只有是主要说话人自己说的、属于正题的话才补。
- 即使说了也不补：口头零碎话、起头和重复的半句；片尾念的频道名和结束语；赞助口播和推广；字幕没收的画外提问；背景人声（片段、电视、资料画面、人群、唱歌）。
- 字幕词只有完全没说（剪掉了，或写了没念）才删。

各类问法：`missing` 问“按规则这些 Whisper 词该不该补”（`whisper` = 补，`caption` = 不补）；`dropped` 问“被删的字幕词这里说了没有”（`caption` = 说了、该放回去，`whisper` = 没说、删对了）；`changed` 问字幕和 Whisper 哪边是说的。

**每类标记现在怎么用大模型的结果**：

| kind | 去掉标记的条件 | 依据 | 线上做过的 |
| --- | --- | --- | --- |
| `missing` | 判 `caption`（不补），不限置信度 | 评估集 30 / 30 对（含 6 词以上的长内容 14 / 14） | 新批次 2026-12-16 删 56 处；旧批次 2026-12-19 删 81 处。两个批次剩下的 221 处都是模型判“该补”或“都不对”的，留给人工 |
| `dropped` | 盲听转写里没有一个被删、且当前字幕缺的词（第二轮判据，不看模型最后的判断） | 评估集 34 / 34 对 | 2026-12-18 两轮共删 118 处 |
| `text` | 不删。大模型判词对时，只把说明改成“词已确认，请检查时间” | 词对的判断 102 / 104 对，但其中大部分时间是错的 | 2026-12-17 改了 462 处说明 |
| `changed` | 不自动处理 | 评估集只有 2 处 | — |
| `added` | Parakeet 那一层已处理 | | |

判据只认评估集上全对、且用户抽听过的组合。评估集样本量的含义：0 错的 20 处只能说明准确率大概率（95% 置信）不低于 86%，34 处约 91%，要说明 98% 需要约 150 处全对。

## 7. 写入线上

所有写入都在服务容器里运行，调用的是后台页面用的同一套函数。脚本经 `scp` 传到 VPS，再 `docker cp` 进容器，用 `docker exec -w /app/src -e PYTHONPATH=/app/src dictation-studio-service python /tmp/x.py` 运行。大文件先 gzip 再传。

**每次写之前**：

1. 检查 VPS 上有没有正在跑的批处理：`ps aux | grep -iE 'batch|transcri|whisper|celery|backfill|generate_insights'`，有就等。
2. 先 `--dry-run`，把会写多少、跳过哪些、为什么跳过给用户看，用户确认后再写。
3. 脚本先把要改动的字段写成备份 JSON（服务器 `/root/backup_*.json` 或 `/root/backups/`，并拷一份到本地 `new/backups/`）。回滚时按备份原样写回。

**只动这些视频**：private；transcript 和 `auto_transcript` 仍是上次自动精校写的（没人改过）；没有 `review_log`（没有管理员审过）；refined 状态和上次一样；未 refined 的，标记也和上次写的一样。任何一条不满足就跳过，不动。已公开的视频从不改。

**v5 的写入流程**（`scripts/prod_v5/`，2026-12-16 用于新批次 380 个视频）：

| 步骤 | 脚本 | 在哪里跑 | 作用 |
| --- | --- | --- | --- |
| 导出状态 | `dump_state.py`（旧批次另有 `dump_old.py`，同时导出原字幕） | 容器，只读 | 每个视频的 transcript、auto_transcript、标记、review_log、refined、visibility |
| 分组 | `group_v5.py` | 本地 | 按上面的条件分成可写和各种跳过原因 |
| 生成计划 | `build_plan.py` | 本地 | `{key: {prev, prev_auto, prev_marks, prev_refined, new, marks, refine}}`，并检查新字幕没有重叠、没有空句、标记的 kind 合法 |
| 写入 | `apply_v5_prod.py BACKUP [--dry-run]` | 容器 | 再核对一次上面的条件，然后：`update_video_transcript`（保留 `original_transcript`，更新 `transcript` 和 `updated_at`）→ `auto_transcript` 写成新字幕 → 需要 refined 的 `mark_refined(True)`（会清空标记），否则原来 refined 的先 `mark_refined(False)`，再 `save_review_marks` 写新标记。脚本调用不带 `by`，不写 `review_log`。每个视频写完立即回读核对 |
| 独立核对 | `verify_v5.py` | 容器，只读 | 字幕、auto_transcript、private、原字幕、refined 和 refined_at、标记、没有 review_log、时间不重叠，逐项检查 |

更早的脚本 `import_prod.py`（只写字幕）、`apply_review_prod.py`（写标记和 refined）、`apply_settled_prod.py`（删除自动裁决掉的标记）规则相同，用于 v4 时期。

**只删标记、只改说明的写入**（2026-12-17 起，`dropped` 两轮和 `text` 说明都用这个流程）：不动字幕，所以比上面的流程简单，但步骤一样完整。

1. 重新导出要动的视频的线上状态：本地写一份 keys 清单，传到容器 `/tmp/v5_keys.json`，跑 `prod_v5/dump_state.py`，拉回本地。**每次都要重新导出**，不能用几天前的导出：中间可能已经写过别的改动（2026-12-18 就是这样发现 `missing` 的 33 处早已删掉）。
2. 本地生成计划（如 `build_dropped_plan.py <目录>`）：每个视频 `{prev_marks, marks, transcript_sha1, auto_transcript, removed, removed_count}`。只有线上标记和本地判过的那条完全一致（起点、终点、kind、detail）才放进计划，并核对线上字幕就是本地判断时用的那份 out_v5 字幕。比较 detail 时注意标记里引用的原文最多 160 字符，要按同样规则截断再比。
3. 容器里 `--dry-run`，把会改几个视频、删几处、剩几处、几个视频删完后没有标记、跳过和失败的原因给用户看。
4. 用户确认后写入：写前再核对一遍条件（private、无 `review_log`、未精校、字幕 sha1 一致、标记和 `prev_marks` 一致），先把这些视频的 `review_marks` 备份到服务器 `/root/backups/`，用 `save_review_marks(by=None)` 写（不写 `review_log`），每个视频写完回读核对。
5. 独立核对脚本（只读）逐项再查一遍，备份拷一份到本地 `new/backups/`。
6. 删完后没有标记的视频，**不自动标精校**（用户 2026-12-18 决定），保持未精校，等人工或以后另行决定。

写入后要更新本文档的“变更记录”。

## 补充新视频（`new/`）

用于给某个语言或某些标签补充视频资源，最后接到上面的精校流程。

1. **选片**（`new/select.py`）：从每个频道最新的视频里，按计划数量挑选 150–900 秒、公开、无年龄限制、非直播、原声是英语，并且**有上传的人工英文字幕**的视频。只认人工字幕轨（`subtitles`），不用自动字幕（`automatic_captions`），也不用自动翻译。优先选旁白或对话清晰的科普和访谈类频道。
2. **下载**（`new/fetch.py`）：`yt-dlp --write-subs --sub-langs <轨道> --convert-subs srt`，只下载人工字幕。yt-dlp 把不换行空格写成 `\h`，这里换回原字符。与 downsub.com 给出的文件逐条比对过，行数、时间和文字都一致。downsub 有 Cloudflare 验证，没法用程序访问，所以改用 yt-dlp。
3. **清晰度**（`new/clarity.py`）：clarity 是字幕词里被 Whisper 听到的比例，只计入不超过 12 词的漏听（更长的漏听多半是片尾或歌曲，不算口齿不清）。计算前先按第 1 步清洗字幕（含频道过滤词），否则 StoryCorps 那种不念出来的 `[Text] ...` 开场说明和 `CL:` 标签会被算成漏听；线上的对照数字也是用清洗过的字幕算的。下载音轨必须用 `bestaudio/best`：带 YouTube 自动配音的视频有多条外语音轨，按码率挑（如 `ba[abr<=80]`）会挑到配音轨，Whisper 听到的就是翻译过来的话。低于 0.96 的视频不导入。线上现有视频中，clarity 最低的 5% 是 0.957。不达标的常见原因是背景音乐、音效，或语速过快（每分钟 230 词以上）。
4. **精校**（`new/refine_loop.py`，日志 `log_v5.jsonl`）：Whisper 一跑完就按上面第 0–6 步（v5）处理，不必等全部视频下完。
5. **导入**（`new/import_new_prod.py`，在容器内运行）：新频道用 `video_service.save_channels` 创建，视频和 SRT 用 `process_video_uploads` 导入，与后台导入页面用的函数相同。频道和视频都设为 private。导入后按第 7 步写入精校结果和标记。`jobs.tag_videos` 打主题标签要调用付费 AI 接口，先问用户（2026-12 用户说先不打标签）。

YouTube 对请求太密的会话会限流，最长一小时。选片每个视频间隔 5 秒，下载每个间隔 8 秒；遇到限流时脚本等一小时后自动重试。

## 重跑与调参

- 改了阈值后，删掉 `log_v5.jsonl` 里对应视频的记录（或者把视频 key 作为参数传给脚本）再重跑：`venv/bin/python -I scripts/batch2.py [KEY ...]`。
- Whisper 和 Parakeet 与阈值无关，结果已经缓存，重跑每个视频十几秒（主要是 Qwen 对齐）。
- **改规则前先在评估集上跑**：`venv/bin/python -I scripts/batch2_v5.py [KEY ... | @keys.json]` 输出到 `eval/out_v5`，再用 `scripts/eval_v5.py` 和 v4、人工版本比较。指标不变差才上线。改合并规则改 `qwen_decide.py`，不要改 `merge.decide`（那是 v4 的）。
- 评估的真值：人工精校版本（`eval/refined_dump.json`），加上用户逐条听过的结果（`eval/truth_listened.json`，覆盖人工版本）。指标：文字和人工版本的差异（每 100 词编辑数）、起止相差超过 0.3 秒和 1 秒的句子比例、`text` 标记的准确率、门槛拦下的视频。
- 合并阈值的依据可以用 `scripts/merge_features.py` 重新计算：它会在人工精校过的视频上统计每个差异段的特征，以及人工最终采用了哪一边。
- 跑 v5 的 Python 一律加 `-I`（下载的文件是不可信数据，`-I` 不从当前目录导入模块）。
- 调用付费 API 的脚本（`llm_judge` 系列、`jobs.tag_videos`）先问用户再跑。

## 评测和数据分析结论汇总

下面把各次评测的结论集中列出，细节和过程在“优化计划”各节。

**评估集**：线上 230 个人工精校过的公开视频，228 个跑通（2 个没有标点跳过），可严格对比的句子约 1 万句。真值是人工精校版本（`eval/refined_dump.json`），用户逐条听过的地方覆盖人工版本（`eval/truth_listened.json`，24 处：changed 类 21 处里 18 处 ASR 对、`dropped` 3 处是真值标错）。所以人工版本本身也不全对，有分歧时以听音为准。

**评测指标**：

| 指标 | 怎么算 |
| --- | --- |
| 文字差异 | 和人工版本比，每 100 词的编辑数 |
| 时间误差 | 实际说话范围（`spokenStart`/`spokenEnd`）的起止和人工句子相差超过 0.3 秒、1 秒的句子比例；“严格对应”只算自动句和人工句首尾词都相同的句子 |
| 标记准确率 | 打了标记的句子里真有问题（文字不同或起止差超过 1 秒）的比例 |
| 裁决准确率 | 自动判“现在的文字对”时，真值也是这样的比例，按 kind 分开 |
| 门槛 | 不能发布的视频里有多少是差视频（每 100 词编辑超过 1，或超过 10% 的句子起止差超过 1 秒） |

**主要结论**：

| 主题 | 结论 | 数据 |
| --- | --- | --- |
| v4 → v5（换掉非商用的 MMS_FA） | 文字和计时持平，`text` 标记更准，可以替换 | 文字 0.365 → 0.357 处/100 词；起止超过 1 秒 4.5% → 4.8%；`text` 标记 114 句 28% 有问题 → 273 句 34% |
| 对齐器 | Qwen3-ForcedAligner 最好，不换 | MFA 起止超过 1 秒 22.6%（Qwen 20.0%），严格对应的句子 7.9%（Qwen 4.8%）；VAD 静音吸附 20.0% → 24.6% |
| 误差大的句子的来源 | 主要是分句和人工不同，不是对齐错 | 两个对齐器一致（差 ≤ 0.05 秒）的句子里仍有 1,661 句超过 1 秒，占全部超过 1 秒的 69% |
| 人工切点 | 人工在句间停顿里的切点不固定，0.3 秒级的差异不能直接算错 | 998 个停顿 ≥ 0.6 秒的边界里，人工切在停顿前 20% 的 274 个、后 20% 的 219 个 |
| Parakeet 自动裁决 | `missing`、`added`、`changed`（排除缩写）可以裁决 | 23 / 23、9 / 9、25 / 26 |
| 两个 ASR 都听到、字幕没有的词 | 不能按投票补 | 53 处里人工只补了 4 处（其余是插入的片段、背景人声） |
| 大模型改文字 | 不可靠，不用 | `missing` 判“要补”29 处只有 4 处对；`dropped` 判“该放回去”10 处只有 2 处对；线上判“其实说了”的 57 处里 40 处和它自己的盲听矛盾 |
| 大模型确认“现在的文字对” | 可用 | `missing` 判“不补”30 / 30；`dropped` 判“删对了”20 / 20（置信度 ≥ 0.9）；按盲听判据 34 / 34 |
| 大模型第一版 vs 第二版 | 第二版先盲听、不给 Parakeet 文字，模型才真的在听 | `heard` 和 Parakeet 文字完全相同：52 / 104 → 9 / 104 |
| 盲听转写 vs 模型最后的判断 | 盲听那一步更可靠 | `dropped` 第二轮按盲听判据，评估集 34 / 34；判断和盲听自相矛盾的 8 处也全对 |
| 大模型的稳定性 | 同一处两次判的结果可能不同 | 线上 22 处 `missing` 隔两天重判，6 处 choice 变了，盲听只有 8 处逐字相同 |
| `text` 标记 | 不能自动删，它标的就是时间问题 | 大模型判词对 104 个里 102 个对，但其中只有 34 个时间也对；用 Whisper 锚点检验 273 个一个都过不了 |
| Parakeet 分流 `text` | 不可用 | `pheard ≥ 0.95` 会清掉 121 个，其中 89 个是真问题 |
| 时间修复（`both_inside_1.0`） | 评测上有小幅改善，用户试听后否决 | 被标记句误差中位 1.46 → 1.18 秒；原版在 85 个视频上会时间倒挂 |
| 质量门槛 | 只能拦下一部分差视频 | 228 个视频拦下 10 个，6 个是差视频；52 个差视频大多是整段计时偏或字幕改写多，机器信号分不出 |
| `text` 标记规则本身 | 有用，保留 | 打了标记的句子起止 1 秒内只有 72%，没打的 96% |

**统计口径的坑**（都踩过）：

- 比较两段文字前必须先用 `crosscheck_batch.spoken()` 分词。不分词时 `vote_parakeet.found` 会按字符比，同一份数据算出 23 处和 48 处两个结果。
- 要看“命中了几个词”，不能只看合计比例。
- 两个词写成一个或一个写成两个（`Woo-hoo!` / `Woohoo!`、`Hypertumors` / `Hyper tumors`）要算听到。
- 盲听到的词如果已经在前后字幕里，不算新信息。
- 标记的 detail 引用原文最多 160 字符，对照时要按同样规则截断。
- 同一句上可以有两条起止和 kind 都相同的标记，核对时按列表比，不能按（起止，kind）当字典键。
- 本地结果文件不知道哪些已经写到线上，处理线上前先对照线上当前状态和备份。

**样本量**：评估集上 0 错的 20 处只能说明准确率（95% 置信）不低于约 86%，34 处约 91%，要说明 98% 需要约 150 处全对。所以放开一类自动处理时，除了评估集，还要用户抽听线上样本（`dropped` 第一轮用户听了 6 处，6 处一致）。

## 数据和备份

| 数据 | 位置 | 能否重新生成 |
| --- | --- | --- |
| 音频（wav/webm） | `new/audio/`、`old/audio/`、`eval/audio/`，约 21 GB | 能，重新下载 |
| 模型 | `models/`、Hugging Face 缓存 | 能 |
| Whisper、Parakeet 结果 | `*/batch/whisper/`、`*/batch/parakeet/`、`eval/parakeet/` | 能，但要跑很久 |
| 大模型结果和缓存 | `eval/llm_cache*/`、`new/llm_cache_v2/`、`old/llm_cache_v2/`、`*/dropped_llm.json`、`new/llm_missing_v5.json` | 要重新付费，且结果有随机性，不能完全复现 |
| 评估集真值 | `eval/refined_dump.json`、`eval/truth_listened.json`、`eval/dropped_listened_prod.json` | 听音结果不能重新生成 |
| 线上写入前的备份 | 服务器 `/root/backups/`，本地 `new/backups/` | 不能 |
| 多语言找片结果 | `new/multilang/<lang>_candidates.json` | 能，重新搜索（结果会变） |

不能重新生成的部分（不含音频，约 450 MB，压缩后 83 MB、9,682 个文件）在 2026-12-18 打包备份到 `~/Projects/dictation-studio-backup/align-data-2026-12-18.tar.gz`。以后有新的听音结果、大模型结果或线上备份，要再打一次包。

## 监控 app（`app/`，align_monitor）

Flutter macOS 桌面 app，用来看流水线每个阶段的进度，并一键跑某个阶段。运行：`cd app && flutter run -d macos`。

- 五个阶段卡片：下载音频（`fetch_audio.py`）→ 合并·分句·对齐（`batch2.py`）→ 审查标记（`review_marks_v5.py`）→ `dropped` 确认（`dropped_confirm_batches.py`）→ `missing` 确认（`llm_missing_new.py`）。后两个标“付费”，点运行前会弹确认。
- 进度从文件读，每 3 秒刷新：只数清单（`new/batch/auto_import.json`）里的视频，按“有 wav”“日志最后一条是 ok”去重计数。直接数文件或日志行会超过总数（目录里有清单外的旧 wav，日志里有 skipped 和重复行）。
- 运行时起 `venv/bin/python -I -u scripts/…`，输出显示在下方日志面板，可以停止；付费阶段的密钥从 `dictation-studio-service/.env` 读进子进程环境，不显示。
- 关掉了 macOS sandbox（`macos/Runner/*.entitlements` 的 `app-sandbox = false`），否则不能起子进程、读不到仓库目录。仓库路径写死在 `lib/main.dart` 的 `kAlignRoot`。
- 它只覆盖本地的各阶段，不做线上写入；线上写入仍按第 7 步手动、先 dry run 再确认。

## 优化计划（2026-12-14）

目标：尽量减少人工审核，使大批量引入各种语言的视频成为可能。最终状态是视频自动发布，人工只做抽检，再加上用户反馈兜底。背景音乐盖住人声、多人同时说话、字幕有意改写过的地方，机器始终会有不确定的时候，所以目标不是每个视频都零错误，而是让这类情况足够少，并且能被发现。

### 进度总览（2026-12-19）

| 项 | 状态 | 说明 |
| --- | --- | --- |
| P0-1 链接和单位误报 | 完成 | 在 `review_marks.py` 处理 |
| P0-2 标记去重 | 完成 | |
| P0-3 保存人工审核结果 | 完成（简化版） | 后端 `review_log` + `auto_transcript`，离线计算处理结果 |
| 分句修复 | 完成 | |
| 评估集 | 完成 | 228 个视频 |
| P1-1 第二个 ASR 投票 | 完成，已上线 | Parakeet 自动裁决 `missing`、`changed`、`added` |
| P1-2 能听音频的 LLM 裁决 | 完成，只用于确认 | LLM 改文字不准，不用；只用来确认“现在的文字对”、去掉标记 |
| P1-3 长段补充的分类 | 完成，并入 `missing` | 长内容判“不补”14 / 14 对 |
| P2-1 换对齐器（许可） | 完成，已上线 | v5：Qwen3-ForcedAligner |
| P2-2 交叉校验 | 完成（改了做法） | 没有同时跑两个对齐器，改用 Qwen 离 Whisper 锚点的距离加两个 ASR 听到多少 |
| P2-3 VAD 边界吸附 | 评估过，不用 | 时间变差：起止超过 1 秒 20.0% → 24.6% |
| 换更准的对齐器（MFA） | 评估过，不用 | 评估集上比 Qwen 略差，见 P2 节“MFA 评估” |
| P1-2 `missing` 上线 | 完成，已上线 | 新批次 2026-12-16 删 56 处（剩 100 处）；旧批次 2026-12-19 删 81 处（剩 121 处）；剩下的都是判“该补”或“都不对”的，留人工 |
| P1-2 `dropped` 上线 | 完成，已上线 | 2026-12-18 两轮删 118 处，剩 29 处留人工 |
| `text` 标记 | 只改说明 | 2026-12-17 有 462 处说明改成“词已确认，请检查时间”；不删 |
| 时间修复 | 评估过，不用 | 用户试听后否决（2026-12-18） |
| P3 多语言 | 找片完成 | 2026-12-18 五种语言找片，见 P3 节；还没选定先做的语言 |
| P4 门槛 | 完成 | 在评估集上重新定了 |
| P4 抽检、用户错误报告 | 未做 | |
| 新批次换 v5 | 完成，已上线 | 380 个视频 |
| 旧批次换 v5 | 完成，已上线 | 384 个视频；3 个 `bad_times`（`bbc_ideas:ZMm_0JhYnMs`、`bbcearth:YJT7qCtWxy4`、`the_brain_scoop:74yeRmR2orw`）音频里短感叹句位置不稳定，保持原样 |

### 已确定的约束

- **句子继续首尾相接，长段非语音不做特殊处理**（用户 2026-12-14 确定）。音乐、科普视频里的动物或物体声音有助于理解，保留在吸收它们的句子里。不截断句尾留白，不拆出单独的声音行，重播时也不只放说话部分。
- 因此计时精度用 `spokenStart`/`spokenEnd`（实际说话范围）衡量，不用 `start`/`end`。
- 文档开头列出的规则（不留非发音文字、不同说话人的短句不合并、按句意拆分长句）保持不变。

### 现状诊断（out_v4 这批，140 个视频）

140 个视频、14,663 句，产生审核标记 386 处。只有 29 个视频（21%）没有标记、可以直接标为 refined；有标记的视频，每个视频标记数的中位数是 2，p90 是 6，最多 21。

| 来源 | 数量 | 性质 |
| --- | --- | --- |
| `missing`：赞助链接和单位的读法 | 62 | 误报。字幕写 `brilliant.org/wendover`，Whisper 写 `brilliant .org slash Wendover`；`spoken()` 去掉了点和斜杠，“slash”对不上。另有 1 处是单位（Whisper 听到 “degrees Celsius”） |
| 重复标记（同一视频里 kind 和 detail 都相同） | 12 | 误报 |
| `missing`：其他 | 84 | 文字分歧：Whisper 听到了、字幕里没有 |
| `changed` | 100 | 文字分歧：字幕词换成了 Whisper 的 |
| `dropped` | 13 | 文字分歧：删掉了字幕词 |
| `added` | 24 | 文字分歧：补进了 6 词以上的 Whisper 内容 |
| `text`（对齐低分或疑似说话人名） | 91 | 计时或文字可疑 |

结论：约 3/4 的标记是“字幕和实际发音哪个对”的文字判断，计时类只占约 1/4。所以只换一个更准的对齐器，审核量下降有限；**减少人工的关键是让机器自己裁决文字分歧**。

另外两个问题：

- **人工审核的结果没有保存**。编辑器点 Checked（`VideoManagement.tsx` 的 `resolveReview`）只会删掉这一行的标记，`mark_refined` 也会清空 `review_marks`。人工对每处标记是直接接受、改了文字还是改了时间，都没有记录，阈值没法用新的人工结果持续校准。
- 分句后有 90 句超过 28 词、79 句不足 5 词，原因还没查。初步看，可能是 `segment.py` 和这里的统计口径不同（归一化后的词数和按空格切的词数），也可能是找不到满足 `min_part` 的切分点。

### P0：清掉误报，保存人工结果（几天）

**P0-1 链接和单位的读法。** 改的是 `crosscheck_batch.spoken()` 和 `aligner.words_of()`，两边规则必须一致（前者用于比较，后者用于对齐，说话人确实念了 “dot”、“slash”）：

- 网址：在像网址的词里（含 `.com|.org|.net|.tv|.io|.co|.store` 等后缀，或 `xxx.yyy/zzz`），`.` 读作 dot，`/` 读作 slash。Whisper 的写法 `brilliant .org slash` 要归一化成同样的词序列。
- 单位：`°C` → degrees celsius，`°F` → degrees fahrenheit，以及常见的 km、kg、mph 等，按需要补充。
- `review_marks.SPONSOR` 加一条：带 “xxx.com slash” 形式网址的，视为赞助口播。

**P0-2 标记去重。** `review_marks.marks_of()` 输出前，把 kind 相同、detail 相同、时间重叠的标记合并成一条。

**P0-3 保存人工审核结果。**

- 编辑器点 Checked 时，比较这一行在加载时和现在的状态，自动推断处理结果：`accepted`（文字和时间都没改）、`text_edited`、`time_edited`，或者行被合并、拆分过。不给管理员增加额外的点击。
- 后端新增视频字段 `review_log`：`[{mark, resolution, before, after, at}]`。`save_review_marks` 和 `mark_refined` 清空 `review_marks` 时不清这个字段。
- 这份记录就是后面 P1、P2、P3 校准阈值和评估新方法的数据来源。

**验收**：这批 140 个视频重跑后，链接、单位类 `missing` 和重复标记归零（预计少约 74 处，约 19%），而且其他标记没有增加。人工点 Checked 后能查到对应的 `review_log`。

**P0 实施结果（2026-12-15）**：网址和单位读法没有改 `spoken()`，而是在 `review_marks.py` 里处理（`SPONSOR` 认念出来的网址，`written_otherwise()` 认附近句子里换了写法的网址和单位），这样不影响合并和对齐。另外加了上面第 0 步的 Whisper 自检。

- 线上已有的 private 视频：只删除新规则判为误报的标记，其余标记和字幕都不动。12 个视频共删除 22 处，其中 1 个（`kurzgesagt_in_a_nutshell:yS1ibDImAYU`）没有标记了，标为 refined。备份在 VPS 的 `/root/backups/backup_p0_20261215_091556.json`。
- 新补的 382 个视频（还没导入）：标记从 946 处降到 827 处，可以直接标 refined 的从 94 个增加到 127 个。13 个 Whisper 出问题的视频重新转写后，`storycorps:mOpYMpLEo48` 的 agreement 从 0.358 升到 0.994，`nerdwriter1:NJ97KdTQFww` 的清晰度过了门槛。

**P0-3 实施结果（2026-12-15，后端 commit `2c9bc35`）**：做的是简化版，前端没改。

- 后端：管理员点 Checked（`save_review_marks` 去掉的标记）或标 refined（`mark_refined` 清掉的标记）时，标记追加到视频字段 `review_log`：`[{start, end, kinds, detail, resolution: checked | refined, at, by}]`。没有任何操作会清空这个字段。脚本调用不传 `by`，不会写日志。
- `scripts/import_prod.py` 写入自动精校结果时，同时存一份到 `auto_transcript`。线上已有视频补写了 769 个；另有 13 个老批次 TED 视频的线上字幕和本地结果对不上，没有补。这两个字段都不返回给任何页面。
- 处理结果不在点击时判断，改为离线计算：`scripts/dump_review_log.py`（在容器里导出）和 `scripts/review_outcomes.py`。后者按词对齐 `auto_transcript` 和最终字幕，所以行被合并、拆分过也能比较。每条标记得到 `accepted`、`text`、`time`（起止变化超过 0.1 秒）、`resplit` 中的一个或几个。在用户审过的 `big_think:2EtZHm-gs5o` 上验证：20 条标记里 19 条是 accepted，1 条是 text（“brother man?” 改成 “brother?”），和实际操作一致。

**分句修复（2026-12-15）**：上面诊断里的长句，原因是找不到切分点，不是统计口径不同。新批次 382 个视频里，185 句超过 28 词：140 句有从句切分点，但切出的一段不足 8 词（`min_part`）；45 句根本没有从句切分点。缺空格的只有 2 处（字幕原文 “once.You”、“paces.They”）。

- `segment.py`：句号后紧跟大写字母时补一个空格。原来的切分找不到时退一步：两段各至少 5 词（`min_words`）即可，优先两段都满 8 词；没有从句切分点时，可以在介词前切（`PREP`）；不在括号或引号里切，也不在日期和年份之间切。
- `clean.py`：去掉 `<i>`、`<b>`、`<u>`、`<font>` 格式标签（新批次 5 个视频有）。
- 结果：382 个视频里超过 28 词的句子从 185 降到 3（剩下的都在括号或引号里）；文字完全不变，原来不超过 28 词的句子也不变；新切出的 370 段里只有 3 段不足 8 词。不足 5 词的 305 句大多是对话里的短回应（“Yeah.”、“Why?”），前后换了说话人，按规则不合并。
- 受影响的 133 个视频重跑后，质量门槛和审核标记都没有变化。线上 132 个已更新（备份 `/root/backups/backup_seg_20261215_084002.json`），1 个 public 视频（`big_think:-D0Z1hJ17eU`）按用户决定没动。

### 评估集（P1 之前完成）

把 review_marks 阈值所用的 223 个人工精校视频，加上线上已审核的视频，整理成固定的评估集，每个视频保存：

- 精校前的原字幕、自动精校结果、人工最终结果；
- 每个差异段人工最终采用了哪一边（`merge_features.py` 已能算出来）；
- 每句人工最终的 `start`/`end`，以及能算出来的说话范围。

用一个脚本统一出这些指标：

| 指标 | 含义 |
| --- | --- |
| 文字裁决一致率 | 自动决定和人工最终选择一致的差异段比例，按 kind 分开统计 |
| 错句率 | 自动发布的句子里，人工改过文字的比例 |
| 边界误差 | 说话范围的起止和人工结果相差超过 0.3 秒、1 秒的句子比例 |
| 标记数、可直接发布的视频比例 | 审核工作量 |

之后每项改动都先在评估集上跑，指标不变差才上线。

**评估集实施结果（2026-12-15）**：线上 230 个 public、人工精校过的视频，音频重新下载到本机 `eval/`，用原字幕重跑自动精校（`scripts/eval_fetch.py`、`eval_asr.py`、`eval_refine.py`），228 个跑完，2 个因为没有标点跳过。`scripts/eval_votes.py` 在每处会打标记的地方比较自动结果、Parakeet 的判定和人工版本，共 284 处。

人工版本不一定是对的：changed 类里两个 ASR 一致、人工版本保留了字幕原文的 21 处，用户逐条听过，18 处 ASR 对（例如字幕 “slightly more than that one side”，实际说的是 “some of that far side”）。听音结果存在 `eval/truth_listened.json`，评估时覆盖人工版本。

| kind | 处数 | 自动结果对 | Parakeet 判定“现在的文字对”时确实对 |
| --- | --- | --- | --- |
| `missing` | 96 | 96% | 23 / 23 |
| `added` | 9 | 100% | 9 / 9 |
| `changed` | 37 | 81% | 26 / 29；排除缩写差异后 25 / 26 |
| `dropped` | 26 | 88% | 21 / 24 |
| `text` | 114 | 85% | 46 / 49 |

- `missing`：Parakeet 也没听到 Whisper 那几个词时，文字都是对的。反过来，两个 ASR 都听到、字幕里没有的 53 处，人工只补了 4 处（其余是插入的片段、背景里的话），所以不能按投票补字。
- `changed`：两边只差缩写时（“who'll” / “who will”、“kinda ok” / “kind of okay”），ASR 写的是规范形式，不一定是实际发音，4 处里 2 处字幕对，这类不自动裁决。剩下 1 处错误是 “began” 被换成 “in a central region begin”。
- `dropped`：错的 3 处里，2 处是第二个说话人的小声插话（“Oh, wow...”、“There's a school.”），两个 ASR 都没听到；1 处（`minute_earth:CfNsGppB1Yw` 的 “from cyanobacteria”）两个 ASR 都没听到，人工版本保留了，没听音确认。
- `text`：Parakeet 只能确认词对不对，看不出时间。打了 `text` 标记的句子，起止和人工版本相差 1 秒以内的只有 72%，没打标记的是 96%，所以这类标记有用，保留。Parakeet 也分不出唱的和说的（ze_frank 的歌词被人工删了）。

据此 `scripts/auto_resolve.py` 定了 Parakeet 能裁决的三类：`missing`（Parakeet 也没听到）、`changed`（Parakeet 听到的是 Whisper 的词，且不只是缩写差异）、`added`（Parakeet 也听到了）。评估集上这样裁决 58 处，错 1 处。样本还小，`changed` 的 96% 没到 98% 的目标，需要更多人工结果（`review_log`）确认。新批次 382 个视频按这个规则，833 处里可以去掉 273 处，39 个视频不再有标记。

**应用到线上（2026-12-15，用户决定三类全部放开）**：`scripts/apply_settled_prod.py` 在容器里运行，只处理 private、未 refined 的视频，只删和计划完全一致的标记（kind、detail、start 都相同），支持 `--dry-run`。117 个视频共删除 271 处标记（另外 2 处在已公开的 `big_think:2EtZHm-gs5o` 上，没动），39 个视频标为 refined，全部仍是 private。这些删除不写 `review_log`，因为不是管理员操作的。备份在 VPS 的 `/root/backups/backup_p1_20261215_143856.json`。新批次剩 215 个视频、536 处标记：`text` 263、`missing` 157、`changed` 68、`dropped` 47、`added` 1。

**应用到旧批次（2026-12-16）**：246 个有标记的旧批次视频重新下载音频（`scripts/eval_fetch.py old/`）、跑 Parakeet（`scripts/old_parakeet.py`），都没有失败。`scripts/old_settled.py` 统计线上还在的标记：984 处里 183 处可裁决（`missing` 81、`changed` 78、`added` 24），89 个视频被改动，26 个删完后无标记且过了质量门槛，标为 refined。备份在 `/root/backups/backup_p1_old_20261216_013638.json`。`be_smart:qdNE4WygyAk` 的 21 处标记是旧规则写的，和本地结果对不上，没动。旧批次剩 822 处标记：`text` 468、`missing` 234、`dropped` 77、`changed` 34、`added` 7、`time` 2。

**P2 换对齐器的实施（2026-12-16，做法 1，用户同意）**：Qwen3-ForcedAligner 定句子时间，Parakeet 评两边文字和音频的吻合度，两个对齐器分歧作 text 标记，MMS_FA 不再使用。

- `scripts/qwen_merge.py`：`merge.score` 换成 Parakeet 在那段时间里听到的词占比。`merge.py` 加了两条：`FITS_INSERT`（Parakeet 全听到的短插入要求更高）、`_unit_again`（字幕里已有单位的数字+符号写法时不补，如 1.5°C 和 "degrees Celsius"）。
- `scripts/qwen_align_sentences.py`：流程里用 Qwen 对齐句子，按 50–240 秒的窗口、边界放在 Whisper 锚点之间。Qwen 没有对齐得分，`meanScore` 记 0。
- `scripts/qwen_review_marks.py`：text 标记规则换成两个对齐器说话范围相差超过 0.5 秒。
- `scripts/batch2_v5.py`：以上几步串起来的新流程，输出到 `eval/out_v5`。

在 21 个评估视频上（约 974 句和人工版本对得上）：

| 指标 | v4（MMS） | v5（Qwen+Parakeet） |
| --- | --- | --- |
| 文字和人工版本的差异（edits/100 词） | 0.13 | 0.17 |
| 起止相差超过 0.3 秒 | 32% | 31% |
| 起止相差超过 1 秒 | 5.7% | 5.9% |

文字略差，主要差在合并的短插入：Whisper 多出的词 Parakeet 也听到时，现在的规则会补进去（例如 "I can bring it back down to a three down here" 里的 "down"，人工版本没有）。计时两边基本一样。两个对齐器分歧超过 0.5 秒的句子，起止超过 1 秒的有 18%，没分歧的只有 4%，能用来找有问题的句子。

还没做完：合并的短插入规则要再调，text 标记和质量门槛的新阈值要在全部 228 个评估视频上重新定。

**P2 全部评估视频的结果（2026-12-16）**：228 个评估视频全部跑完，没有错误。

| 指标 | v4（MMS） | v5（Qwen+Parakeet） |
| --- | --- | --- |
| 文字和人工版本的差异（edits/100 词） | 0.36 | 0.42 |
| 起止相差超过 0.3 秒 | 28.1% | 28.6% |
| 起止相差超过 1 秒 | 4.5% | 4.8% |

计时两边基本一样（起止超过 1 秒的：v4 4.5%，v5 4.8%），Qwen 可以换掉 MMS_FA。文字 v5 略差（每 100 词 0.42 对 0.36），差在合并的短插入：Whisper 多出、Parakeet 也听到的词会补进去，而人工版本不补。

两个对齐器分歧（|apart|>0.5）的句子有 790 个，起止超过 1 秒的有 8.9%；没分歧的 9224 句是 4.4%。分歧能用来找有问题的句子，但按现在的分歧率（7.9%）算，标记量会比 MMS 低分（约 0.6%）大得多，阈值要再定。

**P2 调参结果（2026-12-16）**：合并规则、text 标记和质量门槛都在 228 个评估视频上重新定了，只在本地跑，没有写线上。

- `scripts/qwen_decide.py`：v5 专用的合并决定，由 `batch2_v5.py` 装上。`merge.py` 恢复成 v4 的规则，v4 流程不受影响。和 v4 规则相比：
  - 字幕里已有单位的数字+符号写法时不补（"degrees Celsius" 和 460°C）；
  - 同一说法的不同写法保留字幕（gonna/going to、WWII/World War II、sixties/60s）；
  - 改写字幕要求 Whisper 置信度 ≥0.95，且 Parakeet 听到的 Whisper 词比字幕词多 0.6 以上（缩写的情况 0.4）；
  - 6 词以上的纯插入要求置信度 ≥0.97，挡掉背景人声和片段（"Should I help a blind person on the streets?"）。
- `scripts/qwen_review_marks.py`：4 词以上的句子，Qwen 的说话范围离 Whisper 锚点超过 1.5 秒，或者 Parakeet 和 Whisper 都只听到不到 70% 的词，打 text 标记。可以发布的条件是：agreement ≥0.9，且被标记的句子不超过 10%。
- `batch2_v5.py` 的日志改写到 `eval/log_v5.jsonl`。之前 v5 跑的 789 行误写进了 `new/batch/log_v4.jsonl`，已按用户同意删除（删前备份）。

在合并区域上，用人工版本加听音结果当真值数错误：v4 规则用在 Parakeet 的分数上错 277 处，新规则错 237 处，v4 原来的输出错 260 处。两半视频分开测，结果一致（126→120，130→117）。

| 指标 | v4（MMS） | v5 调参前 | v5 调参后 |
| --- | --- | --- | --- |
| 文字和人工版本的差异（edits/100 词） | 0.365 | 0.421 | 0.357 |
| 起止相差超过 0.3 秒 | 28.1% | 28.7% | 28.7% |
| 起止相差超过 1 秒 | 4.5% | 4.7% | 4.8% |
| text 标记（4 词以上的句子） | 114 句，28% 有问题 | — | 273 句，34% 有问题 |
| 不能发布的视频 | 12 个，7 个是差视频 | 5 个 | 10 个，6 个是差视频 |

“有问题”指文字和人工版本不同，或起止相差超过 1 秒。“差视频”指每 100 词编辑超过 1，或者超过 10% 的句子起止相差超过 1 秒，v5 有 52 个。两个门槛都只拦下其中一小部分：剩下的差视频大多是整段计时偏（人工版本按画面切句）或字幕本身改写多，单看机器信号分不出来。

结论：v5 的文字和计时都和 v4 持平，text 标记更准（34% 对 28%），质量门槛和 v4 差不多，MMS_FA 可以去掉。代价是 text 标记从 114 句增加到 273 句（约占 4 词以上句子的 2%）。

**P2 接入和写线上（2026-12-16，用户同意）**：

- `scripts/batch2.py` 现在是 v5 流程（Parakeet 打分、`qwen_decide` 合并、Qwen 对齐、`qwen_review_marks` 标记和门槛），不再加载 MMS_FA。v4 另存为 `scripts/batch2_v4.py`，只用于复现 v4 评估。输出在 `new/batch/out_v5/` 和 `log_v5.jsonl`。
- `qwen_align_sentences.py` 加了一条：Qwen 偶尔把整句压到一个时间点（3 词以上、每词不到 0.06 秒），这时改用 Whisper 锚点。新批次 37,565 句里有 3 句，评估集没有。
- 新批次 382 个视频用 v5 重跑，没有错误。复查标记（含 Parakeet 自动裁决）在 `new/review_marks_v5.json`、`new/refined_clean_v5.json`：670 处、256 个视频，v4 是 554 处、216 个视频。
- 写线上：380 个视频换成 v5 的转写和标记；2 个已公开的（`big_think:-D0Z1hJ17eU`、`big_think:2EtZHm-gs5o`）没动。新标为已精校 43 个，保持已精校 82 个，改回未精校 83 个；带标记的 255 个视频，共 654 处。写前逐个核对没人改过，写后回读和独立核对全部通过。备份：服务器 `/root/backup_v5_20261216_132643.json`，本地 `new/backups/backup_v5_20261216_132643.json`。

**P2 对齐器试用（2026-12-16）**：Qwen3-ForcedAligner-0.6B（MLX 8bit，`mlx-community/Qwen3-ForcedAligner-0.6B-8bit` 固定版本 `0e1a68e9`，Apache-2.0）用 `scripts/qwen_align.py` 在评估集 207 个视频上对齐自动精校出的句子：按 50–240 秒的窗口对齐，窗口边界放在两句 Whisper 锚点之间；Qwen 会丢掉单独的破折号，结果按词匹配回句子。每个视频 2–7 秒，没有一句对不上。`scripts/eval_timing.py` 拿 10,030 句和人工版本比（句与句首尾相接的规则和 `batch2.align` 相同）：MMS_FA 起止相差超过 1 秒的 4.5%，Qwen 4.8%；两个对齐器相差不超过 0.15 秒的句子是 3.7%，相差更大的句子是 9–12%。分歧时取离 Whisper 锚点近的一个并没有更好（4.7%），所以不做“分歧时自动选一边”。结论：Qwen 可以替换 MMS_FA（解决非商用许可），但它只给词的时间、没有对齐得分。合并决定、`text` 标记（`meanScore`）和质量门槛（`low_score_share`）目前都用 MMS_FA 的得分，要换掉，得改用“两个对齐器是否一致”加上 ASR 的词置信度，在评估集上重新定阈值。用户已同意按这个方向（做法 1）继续。

### P1：让机器裁决文字分歧（降低审核量的主力）

**P1-1 第二个 ASR 投票。** 每个视频多跑一个和 Whisper 不同源的 ASR，像 Whisper 一样缓存。候选：

- 本地：Parakeet-TDT-0.6B-v3（25 种欧洲语言）、Qwen3-ASR（52 种语言和方言）。
- 云端：ElevenLabs Scribe 等，按小时计费，价格以官网为准。

每个差异段取三个来源在 `t0`–`t1` 内的文字（字幕、Whisper、第二个 ASR），归一化后比较：

- 字幕和第二个 ASR 一致：保留字幕，不打标记；
- Whisper 和第二个 ASR 一致：采用 Whisper，不打标记；
- 三方都不一致：交给 P1-2。

**P1-2 能听音频的 LLM 裁决。** 只处理投票解决不了的差异段：

- 输入：这段音频（`t0 − 1` 到 `t1 + 1` 秒），三个来源各自的文字，以及前后各一句作为上下文。
- 输出：`{choice: caption | whisper | asr2 | other, text, confidence, reason}`。
- 只有 `confidence` 高时才自动采用，否则仍打标记，`reason` 写进 `detail`，方便人工判断。
- 成本只发生在少数差异段上，不是整段音频。

**P1-3 长段补充的分类。** 6 词以上的 Whisper 补充（`added`），交给 LLM 判断是广告、片尾、开场白还是正文。正文直接补上，广告和片尾去掉，判断不了的才打标记。

**P1-2、P1-3 实施设计（2026-12-16，选型中，还没有调用付费接口）**：

- **候选量**（Parakeet 自动裁决之后剩下的）：评估集 228 个视频剩 `missing` 64、`dropped` 38、`changed` 2，共 104 处，每处截前后各 1 秒，合计约 460 秒音频；另有 `text` 275 处（约 2,850 秒）。新批次 382 个视频剩 `missing` 163、`dropped` 64、`changed` 12、`text` 431。
- **P1-3 的对象要改**：v5 里 6 词以上、`conf < 0.97` 的纯 Whisper 插入不补（`LONG_SURE`），这些不再是 `added` 标记，而是变成了 `missing` 标记。所以 P1-3 处理的是“6 词以上的 Whisper 独有内容”，不管它现在标成 `added` 还是 `missing`。评估集有 26 处，新批次有 55 处。
- **模型**：Claude API 不接受音频输入（只有文字、图片和 PDF；未能从官方文档直接确认，依据是第三方资料），P1-2 不能用。现有的 DashScope 账号（`DASHSCOPE_API_KEY`，跟读功能已在用）可以调用能听音频的 Qwen-Omni 系列：`qwen3.8-omni-flash`、`qwen3.5-omni-plus`、`qwen3.5-omni-flash`、`qwen3-omni-flash`。P1-3 只看文字也能做，可以用已有的 DeepSeek（`deepseek-flash`），但带上音频由同一个 Omni 模型做更简单。
- **一次调用的输入**：这段音频（`t0 − 1` 到 `t1 + 1` 秒，16 kHz 单声道 wav，base64）；字幕原文、Whisper、Parakeet 在这段时间里的文字；前后各一句上下文；标记的 kind。P1-3 再加上所在视频的位置（离开头和结尾几秒）。
- **输出**：结构化 JSON `{choice: caption | whisper | asr2 | other, text, confidence, reason}`；P1-3 是 `{type: body | ad | outro | intro | background | unclear, confidence, reason}`。
- **应用规则**：先只在评估集上跑，按 kind 统计和真值（人工版本 + 听音结果）一致的比例。某个 kind 在 `confidence` 高的那部分达到 98% 才放开；放开前，LLM 的 `reason` 只写进标记的 `detail` 供人工参考。
- **密钥**：只从环境变量读，不写进代码和日志。结果按（视频、起止、文字）缓存，重跑不重复付费。

**P1-2、P1-3 评估结果（2026-12-16，`qwen3.8-omni-flash`，没有上线）**：脚本 `scripts/llm_judge.py`（单次调用）、`scripts/eval_llm.py`（评估集）。结果在 `eval/llm_judge.json`，缓存在 `eval/llm_cache/`。104 次调用全部成功，没有解析失败。每次 30–60 秒（模型先思考），平均输入 606 token（其中音频 30）、输出 5,549 token，几乎全是思考内容。

| kind | 处数 | 真值 | 现在的自动结果对 | LLM 对 | LLM 置信度 ≥0.9 时对 |
| --- | --- | --- | --- | --- | --- |
| `missing` | 64 | 不补 60、补 4 | 60（94%） | 19（30%） | 12 / 45（27%） |
| `dropped` | 38 | 删对 33、该留 5 | 33（87%） | 25（66%） | 18 / 24（75%） |
| `changed` | 2 | | 1 | 1 | 1 / 1 |
| 6 词以上的长内容（P1-3） | 21 | 不补 20、补 1 | 20（95%） | 11（52%） | 7 / 15（47%） |

结论：**LLM 比现在的默认做法差很多，离 98% 很远，不上线，这些标记继续留给人工。**

- `missing`：LLM 在 41 处判“要补”，其中 37 处人工版本没补，几乎都判成 `body`（正文）。这些地方 Whisper 和 Parakeet 都听到了，LLM 也听到了，所以分歧主要不在“说没说”，而在“该不该收进听写稿”：人工精校时多半不补口头的零碎话、片尾的频道名、画外的提问。这是取舍规则的问题，靠听得更准解决不了。
- `dropped`：LLM 在 10 处判“该留回去”，只有 2 处对。
- P1-3：长内容里人工版本几乎都不补（20 / 21）。LLM 判 `background` 的 10 处都对，判 `body` 的 9 处都和人工版本不一致。
- LLM 写下的 `heard` 有一半（52 / 104）和提示里给的 Parakeet 文字完全相同，它很可能是在抄提示里的文字，并没有独立去听。

**该看的指标**：P1-2 的目的是去掉标记、减少人工审核，不需要 LLM 改文字。所以关键是 LLM 说“现在的文字是对的”时有多准，以及这样能去掉多少标记。第一版按这个算：`missing` 判“不补”15 / 15 对，`dropped` 判“删对了”23 / 26 对，长内容判“不补”10 / 10 对。准确率不错，但能去掉的太少（`missing` 64 处只去掉 15 处）。

**第二版（2026-12-16，`llm_judge.judge_v2`，`eval_llm.py --v2`）**：

- 分两次调用。第一次只给音频，让模型先逐字听写，背景声音标成 `[background: …]`，唱的标成 `[sung: …]`。第二次给它自己的听写、取舍规则（`RULES`）、字幕和 Whisper 的文字，不给 Parakeet 的文字。
- `RULES` 照本文档已有的原则写，没有针对评估集里的个别例子调：只补主要说话人自己说的、属于正题的话；口头零碎话和重复、片尾频道名、赞助口播、画外的提问、背景人声和唱歌，即使说了也不补；字幕词只有完全没说时才删。
- 结果在 `eval/llm_judge_v2.json`，缓存在 `eval/llm_cache_v2/`。104 次全部成功。每处平均输入 918 token、输出 4,441 token（两次调用合计），比第一版少。
- 听写和 Parakeet 文字完全相同的从 52 / 104 降到 9 / 104，模型确实在独立听。

| kind | 处数 | LLM 说“现在的文字对”：第一版 | 第二版 | 第二版，置信度 ≥0.9 |
| --- | --- | --- | --- | --- |
| `missing` | 64 | 15 / 15 对 | **30 / 30 对**（视频分两半：10 / 10、20 / 20） | 13 / 13 |
| `dropped` | 38 | 23 / 26（88%） | 23 / 26（88%） | 19 / 20（95%） |
| `changed` | 2 | 1 / 2 | 1 / 2 | 1 / 2 |
| 6 词以上的长内容（P1-3） | 21 | 10 / 10 对 | **14 / 14 对** | 9 / 9 |

LLM 改文字的准确率仍然低：`missing` 判“要补”的 29 处只有 4 处对，25 处是人工没补、模型判成正文的。`dropped` 判“该留回去”的 10 处只有 2 处对。所以 **LLM 只用来确认“现在的文字对”、去掉标记，不用来改文字**。

可用的做法：`missing` 标记（包括长内容）在 LLM 判“不补”时去掉，评估集上 64 处能去掉 30 处，没有一处错。样本只有 30 处，0 错只能说明错误率大概率在 10% 以内，还说明不了 98%。`dropped` 在置信度 ≥0.9 时 19 / 20，没到 98%，不放开。

**新批次试跑（2026-12-16，只在本地，没有写线上）**：`scripts/llm_missing_new.py` 对新批次 Parakeet 自动裁决后剩下的 163 处 `missing` 标记（85 个视频，其中 45 处是 6 词以上的长内容）运行 `judge_v2`。结果在 `new/llm_missing_v5.json`，缓存在 `new/llm_cache_v2/`。

- 163 处全部有回答，没有出错。合计输入约 15 万 token、输出约 50 万 token。
- LLM 判“不补”（标记可以去掉）的有 63 处（39%），其中置信度 ≥0.9 的 33 处。长内容 45 处里有 26 处判“不补”。
- 判“不补”的 63 处按类型分：口头零碎话 27、赞助口播 13、背景人声 13、画外提问 7、开场 1、唱歌 1、正文 1。那 1 处“正文”是 Whisper 写成 "going to want to"，说话人说的是 "gonna wanna"，字幕已经有了。
- 去掉这些标记后，新批次 256 个有标记的视频里，只有 4 个变成没有标记、又过了质量门槛，可以直接标 refined。剩下的标记多是 `text` 类。
- 抽样听音清单：`new/llm_missing_listen.md`，从 63 处里随机抽 20 处（固定随机种子 20261216），每处带 YouTube 跳到该时间的链接。用户听过确认后，才考虑写线上。
- **已写线上（2026-12-16）**：判“不补”的 63 处里，56 处在 32 个 private 视频上，全部删掉（不只是置信度 ≥ 0.9 的 33 处，置信度分布：1.0 有 5 处、0.9 有 33 处、0.8 有 16 处、0.7 有 2 处），4 个视频删完后标为已精校。另外 7 处在已公开的 `big_think:2EtZHm-gs5o` 上，没动。备份 `new/backups/backup_llm_missing.json`（32 个视频删除前的 `review_marks` 和 `is_refined`）。

**线上剩余 `missing` 的重判（2026-12-18，`scripts/judge_missing_prod.py`）**

- 起因：想按“判不补且置信度 ≥ 0.9”的 33 处去删线上 `missing` 标记，重新导出这 33 处所在的 20 个视频的线上状态后，发现这 20 个视频上的 `missing` 只剩 22 处（10 个视频），和这 33 处**完全没有交集**。核对备份后确认：33 处里 30 处在 12-16 就已经删掉了，剩下 3 处在已公开的 `big_think:2EtZHm-gs5o` 上（按规则不动）。这 22 处正是 12-16 时大模型判“该补”或“都不对”的。注意这只是这 20 个视频上的；新批次全部视频线上还有 100 处 `missing`（67 个视频，12-17 导出），12-16 时判的都是“该补”（92）或“都不对”（8）。
- 教训：拿本地结果去处理线上之前，先对照线上当前状态和过去的写入记录（变更记录、备份），本地结果文件不会记得哪些已经写过。
- 用 `judge_v2` 把这 22 处重新判了一次（标记、前后句取线上状态，音频和 Whisper 词取本地；44 次调用，输入约 2 万 token、输出约 5.9 万 token，0 失败）：`whisper`（该补）15、`caption`（不补）6、`other` 1。判“不补”的 6 处里只有 1 处置信度 ≥ 0.9（`big_think:IOmQrv7GLvU` 475.8s 的 “is, is”，0.92）。
- **同一处两次判的结果不完全一样**：12-16 判 `whisper` 的 20 处，这次有 5 处变成 `caption`；判 `other` 的 2 处有 1 处变成 `caption`。盲听转写 22 处里只有 8 处逐字相同。所以模型输出有随机性，单次的判断不能当成确定结论；这也说明只按评估集上验证过的组合（“判不补”、“盲听里没有”）放开是必要的。
- 结论：这 22 处**不自动删**，全部留给人工。试听页 `new/missing_prod_listen_20261218.md`（每处带链接、Whisper 听到的词、当前句子、模型判断），重判结果 `new/missing_prod_judged_20261218.json`。重判时改判“不补”的 6 处也不删：第一次判的是“该补”，两次结论不一致，说明这几处模型本身没把握。

**旧批次 `missing` 判定并写入线上（2026-12-18 判定，2026-12-19 写入）**

旧批次（384 个视频）的 `missing` 标记从没送大模型判过，12-16 只做了新批次。

- 写之前重新导出了线上状态（`/tmp/ds_scripts/round3/state.json`，341 个视频；8.6 MB 的文件直接 `scp` 会传得很慢，要在服务器上先 gzip）。旧批次线上有 202 处 `missing`、90 个视频，其中 2 处所在视频本地没有 out_v5，跳过；其余 200 处（88 个视频）都是 private、没人审过、未精校，线上字幕和本地 out_v5 一致。
- 判定（`scripts/judge_missing_prod.py /tmp/ds_scripts/oldmissing`，`judge_v2`）：200 处全部有回答，0 失败。`caption`（不补）81、`whisper`（该补）105、`other` 14。用量：输入约 18 万 token、输出约 87 万 token。
- 判“不补”的 81 处：类型是口头零碎话 60、背景人声 11、唱歌 4、赞助 2、画外 2、片尾 1、正文 1（那 1 处正文是 Whisper 把 “spotlight” 拆成 “-spot like”，字幕已经有了）。置信度 1.0 有 4 处、0.9 有 32 处、0.8 有 37 处、0.7 有 8 处。6 词以上的长内容 58 处里有 21 处判“不补”。
- 和盲听转写对照：81 处里 65 处的盲听转写里有这些词（≥ 0.8），也就是模型确实听到了，判“不补”是因为按规则不收（口头零碎、背景声等）；2 处盲听里没有；14 处部分听到。这和评估集上的情况一致：分歧在“该不该收”，不在“说没说”。
- 计划（`scripts/build_missing_plan.py /tmp/ds_scripts/oldmissing`）：48 个视频删 81 处，剩 257 处（`text` 195、`missing` 56、`dropped` 3、`changed` 3），0 跳过。5 个视频删完后没有标记，5 个都过了质量门槛。抽样试听页 `old/missing_listen_20261218.md`（10 处，用户没有听，按评估集依据直接写入）。
- 容器里 dry run：48 个视频、删 81 处、剩 257 处、0 跳过、0 失败。用户确认后写入，结果相同；独立核对（`verify_dropped.py`）48 / 48 通过。写入用的是 `dropped` 那套 `apply_dropped.py`/`verify_dropped.py`，它们只按计划比对标记，不看 kind。
- **不标精校**（用户决定，和 `dropped` 一致）：5 个删完无标记的视频保持未精校。
- 备份（48 个视频删除前的 `review_marks`，共 338 处）：服务器 `/root/backups/backup_missing_old_20261218.json`，本地 `new/backups/backup_missing_old_20261218.json`。判定结果和计划存在 `old/missing_prod_judged_20261218.json`、`old/missing_plan_20261218.json`。

**上线方式**：按 kind 逐类放开。每一类在评估集上的文字裁决一致率达到既定门槛（例如 98%，具体数值在评估集上定），才停止给这一类打标记。建议顺序：`missing` → `changed`/`dropped` → `added`。

### P2：用两个对齐器交叉校验计时

**P2-1 换对齐器，同时解决许可问题。** 现用的 torchaudio `MMS_FA` 权重是 **CC-BY-NC 4.0（非商用）**，本产品收费，必须替换。首选 **Qwen3-ForcedAligner-0.6B**：

- Apache-2.0；
- 支持 11 种语言：中、英、粤、法、德、意、日、韩、葡、俄、西；
- 有 MLX 版（mlx-audio），能在 Mac 上跑；
- 官方报告平均时间偏移约 32–37 ms，WhisperX 约 92 ms；
- 有论文报告它在 5 分钟长音频上偏差很大，所以按 30–60 秒的窗口对齐，窗口边界放在 Whisper 锚点上。

上面 11 种之外的语言，需要另找许可允许商用的对齐模型，例如 MFA 或许可明确的 wav2vec2 单语模型，许可要逐个确认。

**P2-2 交叉校验。** 替换期间同时跑两个对齐器，比较每句的 `spokenStart`/`spokenEnd`：

- 相差不超过 0.15 秒：可信，即使 `meanScore` 低也不打 `text` 标记；
- 相差超过 0.15 秒：取和 Whisper 锚点更接近的一个；两个都离锚点很远时，打 `time` 标记（`REVIEW_KINDS` 里已有这一类）。

**P2-3 边界吸附。** 句与句之间如果有静音，用 Silero VAD 找静音区，把说话范围的边界放到静音区里能量最低的点。这只改 `spokenStart`/`spokenEnd` 的精度，句子仍然首尾相接，`start`/`end` 的规则不变。

**验收**：评估集上边界误差不变差，`text` 类标记明显减少。

**P2-3 结果（2026-12-16）**：在评估集上试过，时间变差（起止超过 0.3 秒 40.7% → 55.3%，超过 1 秒 20.0% → 24.6%，中位 0.23 → 0.36 秒），不用。

**MFA 评估（2026-12-16）**：用户要求找比 Qwen 更准的对齐器。文献（Where Words Begin and End 基准）里 MFA 3.4 词边界误差 19 ms，Qwen3-ForcedAligner 30 ms，所以试了 MFA。

- 安装：MFA 3.4.5 装在单独的 conda 环境 `/opt/anaconda3/envs/mfa`（`conda create -n mfa -c conda-forge montreal-forced-aligner`）。pip 装不了，因为它要 kaldi 和 openfst 的程序。运行时要把这个环境的 `bin` 放进 `PATH`，否则找不到 `fstcompile`。模型 `english_us_arpa`（声学模型和发音词典）从 GitHub 下载，要走本机代理 `HTTPS_PROXY=http://127.0.0.1:6268`。
- 做法（`scripts/eval_mfa.py`）：每个视频按 `qwen_align_sentences._windows` 切成同样的窗口（约 50 秒），一个窗口一个 utterance，一个视频一个说话人；MFA 的词按文字匹配回句子，之后的首尾相接和 `PAD` 规则与 `qwen_align_sentences.align` 相同。228 个视频 1,663 个窗口，本机跑 22 分钟，没有一句对不上。
- 比较方法同 P2-3：只比整句文字都落在一个人工句子里的句子（12,090 句），误差 = max(|起点差|, |终点差|)。另外单看“自动句和人工句首尾的词都相同”的 10,022 句（下表“严格对应”）。

| | 全部 12,090 句：>0.3 秒 | >1 秒 | 中位 | 严格对应 10,022 句：>0.3 秒 | >1 秒 | 中位 |
| --- | --- | --- | --- | --- | --- | --- |
| Qwen（v5，线上） | 40.7% | 20.0% | 0.23 | 28.7% | 4.8% | 0.19 |
| MFA | 42.0% | 22.6% | 0.23 | 30.2% | 7.9% | 0.19 |
| MFA，每个词最长 1 秒 | 42.0% | 22.1% | 0.23 | 30.2% | 7.2% | 0.19 |

- 两半视频结论一致（>1 秒：A 半 19.0% → 21.6%，B 半 21.1% → 23.7%）。逐句看，MFA 好 1,765 句、差 1,639 句，其余 8,686 句两者相差不超过 0.05 秒。
- MFA 差在把一段话的最后一个词拉长，盖住后面的音乐或静音（最多 11–14 秒）。给词时长加上限（1.0 秒、0.7 秒）只略有改善，仍不如 Qwen。基准里的录音是干净的朗读，我们的视频有背景音乐和剪辑，结论不同。
- 结论：**不换 MFA**。MFA 只在本地评估用过，许可没再确认。

**误差大的句子主要不是对齐器的问题**：两个对齐器时间一致（相差不超过 0.05 秒）的句子里，仍有 1,661 句起止超过 1 秒，占全部超过 1 秒的 2,418 句的 69%。抽查这些句子，大多是分句不同：自动版本把人工的一句长句拆成了两三句，比的是长句的起止和其中一段的起止。只看严格对应的句子，Qwen 超过 1 秒的只有 4.8%。所以“中位 0.23 秒、超过 1 秒 20%”这个数主要反映分句和人工不同，不是时间对错；人工句子的起止还包括句间停顿怎么分，中位 0.19 秒里也有这部分。要再降，应该先看分句（以及人工的句子起止习惯），而不是继续换对齐器。

**`text` 标记的自动裁决评估（2026-12-17，评估集 273 个 `text` 标记，`scripts/eval_text.py`、`scripts/eval_text_llm.py`）**

- 真相按 `eval_votes.truth_of`：词和人工版本相同且起止都在 0.3 秒内才算“标记可以去掉”。273 个里只有 60 个是这样；真问题大多是时间错（`off` 类 237 个里 171 个词对但时间错），只有 21 个是词错。
- 用 Parakeet 吻合度（`pheard`）分流不行：`pheard ≥ 0.95` 会清掉 121 个，其中 89 个是真问题。Parakeet 只看词，看不出时间放错。
- 时间错的 `off` 句子里，67% 和人工句子首尾的词都相同，不是分句不同造成的，是 Qwen 放错了位置（中位误差 1.08 秒，p90 7.17 秒）。
- 大模型听音频（`qwen3.8-omni-flash`，片段为这一句前后各 1 秒，问“这句的词是不是正好是片段里说的”）：判“词对”104 个，其中 102 个词确实对（98%）。但这 104 个里时间也对的只有 34 个，54 个时间错；能比起点的 89 个里 34 个差超过 1 秒、21 个超过 3 秒。所以**不能按“大模型说词对”删标记**，否则会藏掉时间错误。可以考虑只把这些标记的说明改成“词已确认，请检查时间”，待用户决定。
- 用量：约 41 万 tokens（prompt 7 万、音频 2 万、输出 33 万），每个标记约 1,500 tokens。DashScope 流式请求偶尔挂住，`requests` 要用 `timeout=(10, 30)`，否则单个请求会等很久。

**`dropped` 自动裁决的评估（2026-12-17，`scripts/eval_llm.py --v2`）**

- 评估集 `dropped` 38 个：大模型在置信度 ≥ 0.9 时，判“现在没有这几个词的字幕是对的”20 个，其中 19 个确实对（95%）；`changed` 只有 2 个，样本太少。
- 判错的 3 个，用户听过（2026-12-17）：大模型是对的，评估集标的真相错了。`bbcearth:hBmWMdCmjfw` 109.5s 实际说的是 “this is cool”（不是字幕的 “There's a school.”）；`kurzgesagt_in_a_nutshell:Qsbe1pD8ocE` 109.8s 没有 “in the”；`minute_earth:CfNsGppB1Yw` 98.1s 没有 “from cyanobacteria”。三处的真相改写进 `eval/truth_listened.json`（键是 `channel:video@起始秒`，用投票记录自带的小数）。改完重算（`scripts/eval_llm.py --report --v2`）：大模型判“删对了”时，置信度 ≥ 0.9 的 **20 / 20 全对**，不限置信度 26 / 26 全对。它判“该留回去”的 10 处只有 2 处对。
- 20 个全对，按二项分布（95% 置信）只能说明准确率不低于约 86%。要证明 98%，需要约 150 个全对的样本。评估集不够，线上 `dropped` 151 处、`changed` 17 处。

**`dropped` 线上确认（2026-12-17，`scripts/dropped_confirm_batches.py`）**

线上两个批次全部 `dropped` 标记（来自 2026-12-17 的线上状态导出 `/tmp/ds_scripts/textprod/text_state.json`），每处送大模型听音频（`llm_judge.judge_v2`：先不看任何文字独立听写，再按取舍规则裁决）。只读，不写线上；147 处映射到本地投票记录（线上 151 处里有 4 处所在视频已不在可处理范围）。结果存在 `new/dropped_llm.json`、`old/dropped_llm.json`。

| 大模型的判断 | 处数 | 其中置信度 ≥ 0.9 |
| --- | --- | --- |
| `whisper`：被删的词没被说，删对了（标记可去） | 67 | **55** |
| `caption`：被删的词其实被说了 | 57 | 16 |
| `other`：都不对 | 23 | 14 |

用量：约 79 万 tokens（prompt 10.8 万、音频 0.4 万、输出 67.8 万）。比预估的 22 万高很多，多出来的是输出（推理）部分。

**交叉核对（不花钱，本地）**：

- **Parakeet 提供不了独立证据**：147 处全部是 Parakeet 没听到被删的词（吻合度 ≤ 0.34），包括大模型判“其实说了”的那些。Parakeet 听到的早在 P1-1 就裁决掉了，留下来的都是它没听到的。
- **大模型自己的盲听转写**：判“删对了”的 55 处高置信度里，盲听转写里都没有被删的词（≤ 0.34），55 / 55 自洽。这是同一个模型前后两步一致，不是独立验证。

**反向问题：大模型判“被删的词其实说了”的 57 处里，40 处它自己的盲听转写里并没有这些词**（≤ 0.34），其中 5 处置信度 ≥ 0.9。理由里带推测词（likely、suggests、fits、appears 等）的 19 / 40。例如 `scishow:S7ELHbvqaeA` 386.0s，盲听是 “Species of crabs and octopus complete”，理由写“上下文推断应该说了 deep-sea”。所以**大模型判“该留回去”不可靠**（和评估集一致：评估集里它判“该留回去”的 10 处只有 2 处对），不能用来自动补词。

真正值得看的只有 8 处：盲听转写里确实听到（≥ 0.8）、类型是正文（`body`）、判 `caption`。这些是转写本身可能缺了词的，例如 `harvard_business_review:r3p5OmCceiA` 79.1s 的 “you know”、`pbs_origins:Q0it7KeT2vk` 668.1s 的 “And I am very encouraged by that.”、`bbc_learning_english:KppbV37Ldwg` 24.4s 的一整句引语。

**规模**：这 55 处分布在 45 个视频上，其中 13 个视频删掉后就没有标记了（标 refined 前还要过质量门槛）。另外 32 个视频还剩 125 处标记（`text` 97、`missing` 19、`dropped` 9）。去掉 `dropped` 标记不改字幕，只是不再提醒人工检查。判错的代价是：字幕里本来就缺的几个词，没人再去看。

**结论**：评估集 20 / 20，线上 55 处又和盲听自洽，但还证明不了 98%。`scripts/dropped_confirm_batches.py` 抽了 20 处，带链接写到 `/tmp/ds_scripts/dropped_listen.md`。

**用户听的结果（2026-12-18）**：听了抽样清单的前 6 处，6 处都确认“需要删”，和大模型的判断一致。用户没有继续听剩下的 14 处，认为模型判断的都是对的。记录在 `eval/dropped_listened_prod.json`。

**删除并写入线上（2026-12-18，`scripts/build_dropped_plan.py`、`scripts/apply_dropped.py`、`scripts/verify_dropped.py`）**

- 线上状态在 12-17 改写过 `text` 标记说明之后有变化，所以写之前重新导出了这 45 个视频的状态（`/tmp/ds_scripts/droppedprod/state.json`）。和 12-17 的导出相比，只有 12 个视频的 17 条 `text` 标记说明不同，字幕、自动字幕、标记集合、可见性、精校状态都没变。
- 计划：45 个视频删 55 处 `dropped` 标记，剩 125 处（`text` 97、`missing` 19、`dropped` 9）。删标记不改字幕，不动其它标记，不改精校状态，不写 `review_log`。
- 写入条件（`apply_dropped.py`）：private、无人审过（无 `review_log`）、未精校、字幕 sha1 和确认时一致、标记和计划里的 `prev_marks` 一致；先备份 `review_marks`，写后重读核对。备份路径由参数给出。
- 容器里 dry run：45 个视频、删 55 处、剩 125 处，0 跳过、0 失败。用户确认后写入，结果相同。
- 独立核对（`verify_dropped.py`，只读）：45 / 45 通过，0 异常。核对项：字幕 sha1、自动字幕、private、无 `review_log`、未精校、留下的标记和计划一致、没被删的标记原样不动、删除数量对。
- **不标精校**（用户决定）：13 个视频删完后没有任何标记，其中 12 个过了质量门槛（`quality.publish`），`the_school_of_life:O9INMnsoUxU` 没过。这 13 个保持未精校。
- 备份（45 个视频的 `review_marks`，共 180 处）：服务器 `/root/backups/backup_dropped_20261218.json`，本地 `new/backups/backup_dropped_20261218.json`。
- 核对脚本的一个坑：两条标记的起止和类型可以完全相同（同一句上一条“几乎没听到”、一条“像说话人名字”），按（起止，类型）当字典键会互相覆盖而误报。要按列表比。

**`dropped` 第二轮（2026-12-18，`scripts/dropped_round2.py`）：按大模型自己的盲听转写删**

第一轮删的是“大模型判没被说且置信度 ≥ 0.9”的 55 处。剩下的 92 处（另有 4 处本地没有 out_v5 结果，未处理）换了一个判据，因为评估集显示**可靠的是盲听那一步，不是模型最后的判断和置信度**：

- 判据：大模型先不看任何文字独立听写（`llm_judge.judge_v2` 第一步）。被删的字幕词里，盲听转写中**没有一个是当前字幕缺的**，标记就可以删。
- 两个细节：① 两个词写成一个或一个写成两个，算听到（`Woo-hoo!` / `Woohoo!`）；② 盲听到的词如果已经写在前后字幕里，不算新信息（下一句的 “wasn't”、已经写着的 “the”）。
- 走过的弯路（写下来避免再犯）：比较前必须先分词（`crosscheck_batch.spoken`）。不分词时 `vote_parakeet.found` 退化成按字符比，“No wonder we may,” 和 “viable candidates. Despite our” 这种完全不相干的文本也会因为碰巧有相同字母被算成“听到”，同一份数据算出 23 处和 48 处两个结果。还要看“命中几个词”，只看合计会把“被删三个词里命中一个”当成没听到。

| 档 | 含义 | 线上 | 评估集 | 评估集删对了 | 评估集该留 |
| --- | --- | --- | --- | --- | --- |
| go1 | 盲听没有字幕缺的词，模型判“没被说” | 11 | 26 | 26 | 0 |
| go2 | 盲听没有字幕缺的词，但模型判“其实说了”或“都不对”（自相矛盾） | 52 | 8 | 8 | 0 |
| said | 盲听有这些词、正文：字幕可能真缺词，留给人工 | 13 | 3 | 1 | 2 |
| said_not_kept | 盲听有这些词，但属片尾、推广、口头语、画面外、背景人声 | 10 | 0 | — | — |
| mid | 部分命中，留给人工 | 6 | 1 | 1 | 0 |

- go1 + go2：线上 63 处；评估集 34 处，**34 处全对**。其中 17 处是“盲听听到一部分，但都在前后字幕里”（合并时删掉的重复词），评估集这类 3 处全对。
- `said_not_kept` 评估集上 0 样本，没有准确率依据，**不动**。评估集上 2 处“该留”的都落在 `said`。
- 计划（`scripts/build_dropped_plan.py`，目录作为参数）：56 个视频删 63 处，剩 261 处，0 跳过。写入前重新导出了这 56 个视频的线上状态：全部 private、未精校、无人审过。容器里 dry run：56 个视频、删 63 处、剩 261 处、8 个视频删完后无标记，0 跳过、0 失败。试听页 `/tmp/ds_scripts/droppedprod2/listen.md`。
- **已写线上（2026-12-18）**：写入 56 个视频、删 63 处、剩 261 处，0 跳过、0 失败；独立核对 56/56 通过。沿用第一轮的决定，8 个删完后无标记的视频**不标精校**。备份（56 个视频的 `review_marks`，共 324 处）：服务器 `/root/backups/backup_dropped2_20261218.json`，本地 `new/backups/backup_dropped2_20261218.json`。
- 两轮合计：线上 `dropped` 标记 147 处删了 118 处。剩 29 处留给人工：`said` 13（可能真缺词）、`said_not_kept` 10（片尾等，没有评估依据）、`mid` 6，另有 4 处本地没有结果。

**`text` 标记的时间怎么判断（2026-12-17，`scripts/eval_time_fix.py`、`eval_boundary.py`、`eval_text_time.py`、`eval_mark_detail.py`、`eval_text_rule.py`）**

- 人工版本在句间停顿里的切点不固定：句间停顿 ≥ 0.6 秒、两侧词的时间都经 Whisper 确认的 998 个边界里，人工切点落在停顿的 0–20% 处有 274 个，80–100% 处有 219 个。所以“自动和人工的起止差 0.3 秒”有一部分只是停顿放在哪里的习惯不同，不能直接当错。
- 不依赖人工的判据（`eval_text_time.judge`，只用 review 行里的 Whisper 锚点和 `heard`）：一句的显示窗口要盖住自己被听到的词、不吞邻句的词。
- 窗口开得比第一个词早多少，和人工的误差正相关（可严格对比的 9,887 句）：早开 ≤ 0.3 秒的 6,726 句，超过 1 秒的占 1%；早开 1–2 秒的 543 句，占 25%；早开 2–4 秒的 240 句，占 31%。所以还要加一条：窗口开/关离首尾词不超过 `DEAD` 秒。人工自己早开超过 1 秒的句子有 6.4%。
- 按这个判据（词对：LLM `matches`；时间：盖住词、不吞邻句、`DEAD ≤ 1.0` 秒），**273 个 `text` 标记里一个都不满足**。原因是 `text` 标记本身就是“Qwen 的位置和 Whisper 锚点差超过 1.5 秒”或“两个 ASR 都没听到”，前者必然过不了锚点的时间检验，后者没有锚点。`DEAD` 放到 1.5 秒也只有 2 个满足。
- 只用“盖住词、不吞邻句”（不限早开）的话，大模型判词对的 77 个可比标记里有 43 个通过，但其中 47% 和人工起止差超过 1 秒。看了 6 个例子，都是 Qwen 把窗口开到第一个词之前 2–10 秒（例：`vyZMSZG2Dmk` 第 10 句，窗口 69.68 起，第一个词 73.48 才开口）。对听写来说这是真问题：字幕比人早出现好几秒。
- 所以结论：**`text` 标记不能靠“词对 + 时间对”自动删掉**，它标出的正是时间问题。方案 1 仍然成立：把大模型确认词对的标记的说明改成“词已确认，请检查时间”。
- 顺带发现一个可能真正修时间的做法（未采用，待定）：被标记的句子，若 Whisper 锚点比它的说话范围靠里超过 1 秒，就把说话范围换成锚点（`eval_time_fix.both_1.0`）。被标记句子和人工的误差中位 0.80 → 0.53 秒，超过 1 秒的 48.6% → 39.9%；全评估集不变差；变好/变差在两半视频里都是 38/13 和 17/5。这会改字幕时间，属于流水线改动，要先在全部视频上验证并由用户决定。
- 全部视频上的检查（2026-12-18，本地）：766 个视频、65,600 句里，这条规则会改 813 句。但其中 **85 个视频会出现时间倒挂**（一句的开始晚于结束，下一句又早于上一句），评估集上没遇到。例子都在视频开头，比如 `bbc_learning_english:1niTruE-PNs` 第 0 句：说话范围 0.00–4.16，锚点 7.34–10.86，换成锚点后开始变成 7.19、结束还是 4.31。原因是锚点落在了说话范围之外（这句的词其实在后面才被听到），规则只检查了“锚点比说话范围靠里”的一端。
- 修正版 `both_inside`（2026-12-18，`eval_time_fix.py`）：只在锚点完全落在原说话范围以内时才换。全部 766 个视频上倒挂为 0，改 445 句（门槛 1.0 秒）。评估集（228 个视频、10,022 句可比句）上：

| 规则 | 被标记句 >1 秒 | 被标记句误差中位 | 变好 / 变差 |
| --- | --- | --- | --- |
| 不改（base） | 56.9% | 1.46 秒 | — |
| `both_1.0`（原版） | 45.7% | 0.75 秒 | 55 / 18 |
| `both_inside_1.0`（修正版） | 52.6% | 1.18 秒 | 33 / 7 |

- 结论：修正版安全，但收益比原版小一半（被标记句的误差中位只从 1.46 降到 1.18 秒）。它只缩句子的时间范围，不动字幕文字，风险低。
- 试听与决定（2026-12-18）：线上改动超过 5 秒的 34 句生成了试听页（`scripts/time_fix_listen.py` → `/tmp/ds_scripts/time_fix_listen.md`，每句给“现在”和“修复后”两条链接，附被砍掉那段里 Parakeet 听到的词）。用户听了前 6 句，判断**线上现在的时间已经比较准，不需要挪到修复后的位置**。**决定：不采用时间修复**，`both_1.0` / `both_inside_1.0` 都不进流水线，也不写线上。线上字幕时间一句没动过。以后除非有新的证据（例如用户报告某类句子时间明显不对），不再提这条修复。

### P3：多语言改造

现有流程很多地方写死了英语，引入新语言前要按语言抽象出来：

| 位置 | 写死的地方 | 改法 |
| --- | --- | --- |
| Whisper 转写 | `language='en'` | 用视频的字幕语言 |
| `batch2.process` | `not_english`、`no_punctuation` 两条跳过规则 | 按语言判断；分句改用 SaT 后，不再依赖标点 |
| `spoken()`、`aligner.words_of()` | 只保留 a–z、`num2words` 英文读法、年份读法 | 按语言选字母表和数字读法；Qwen3-FA 直接支持它的 11 种语言 |
| `segment.py` | 缩写表、连词表、“句号后跟大写字母”、按空格计词 | 改用 **SaT / wtpsplit**（MIT，85 种语言，不依赖标点，可以限制句长）；中日韩没有空格，句长按字数和秒数限制，每种语言单独配置 |
| `clean.py` | 声音描述词、说话人标签的正则 | 按语言配置词表 |
| `merge.py` | 话语标记表（you know、I mean…）、填充词 | 按语言配置 |
| `review_marks.py` | `SPONSOR`、`NOT_NAME` | 按语言配置 |
| `new/select.py`、`new/clarity.py` | 只选英语；clarity 门槛 0.96 是用英语测出来的 | 按语言选片，门槛在各语言上分别测定 |

**长句拆分**：SaT 给出候选切分点后，句子仍超过上限的，由 LLM 在词的位置上选切分点。LLM 只决定在哪里切，时间仍然用对齐结果。

**两条跨语言约束（2026-12-18 从一份外部方案吸收，用户确认采纳）**：

1. **字幕归一化保留显式原文映射**：`clean.py`/`merge.py` 现在把字幕归一化后靠 diff 对回原文，容易在改动大的地方对错。改成归一化时保留字符索引/token 映射，能随时映射回原文；归一化文本只用于对齐，不写库。
2. **显示单位和对齐单位分层**：不要把"前端高亮的词"和"对齐模型给出的最小时间单位"混为一谈。中文按分词显示、底层可以是字/音素；日语用 SudachiPy 分词、不预设一定有 mora 时间戳；韩语按空格分 eojeol。底层模型没给可靠边界，就不要平均切分或插值伪造精确时间戳。每种语言独立 benchmark（边界 MAE、覆盖率、文本匹配率）后才上线，不以"能跑通"为达标。

**第一步是每种语言先搭评估集，再改代码**（用户 2026-12-18 确定）。英语的评估集来自线上 230 个人工精校过的公开视频，其他语言线上几乎没有视频，所以要先从 YouTube 找片。

**找片（2026-12-18，`scripts/find_zh_videos.py --lang zh|ja|ko|es|fr`）**

- 做法：每种语言 7–10 个面向学习者的搜索词（如 “slow chinese comprehensible input”、“慢速中文 听力”），每个词取前 40 条结果（`yt-dlp --flat-playlist` 的 `ytsearch40:`），去重后只留 300–900 秒的（英语库 83% 在这个范围，中位 535 秒），再逐个视频读一次 `-J`，只留**有该语言人工字幕轨**（`subtitles`，不算 `automatic_captions`）的。只读，不下载。
- 一个重要发现：很多面向学习者的中文视频只有英文字幕，或者字幕烧在画面里，没有中文字幕轨。所以“有本语言的人工字幕轨”必须作为硬条件。
- 结果（候选按观看数排序，保存在 `new/multilang/<lang>_candidates.json`）：

| 语言 | 时长合适的 | 有本语言人工字幕 | 频道数 | 观看数中位 | 改造难度 | 第二个 ASR |
| --- | --- | --- | --- | --- | --- | --- |
| 韩语 | 74 | **59** | 16 | 2.7 万 | 中：按空格分 eojeol，但形态变化多 | Parakeet 不支持，需要 Qwen3-ASR |
| 中文 | 89 | 49 | **23** | 2.7 万 | 高：无空格，要分词，显示单位和对齐单位分层 | 同上 |
| 西班牙语 | 78 | 35 | 10 | 11.8 万 | 低：有空格，接近英语 | Parakeet 支持 |
| 日语 | 65 | 30 | 19 | 15.9 万 | 高：无空格，SudachiPy 分词 | Parakeet 不支持 |
| 法语 | 101 | 18 | 7 | 6.3 万 | 低：有空格 | Parakeet 支持 |

- 说明：这是一轮搜索的样本，不是 YouTube 上的总量。换搜索词或直接按频道翻视频列表还能找到更多；这里的数字用来比较各语言的相对多少。中文候选里 jiayouchinese 一个频道占 14 个，其余分散。
- Qwen3-ForcedAligner 支持这五种语言（中、英、粤、法、德、意、日、韩、葡、俄、西）。
- 还没决定先做哪种语言：推荐中文（资源第二、频道最分散、用户能亲自听对错），资源最多的是韩语，最容易改的是西班牙语。

### P4：自动发布门槛和抽检

- 用评估集校准 `publish` 门槛，目标定成“自动发布的视频里，错句率不高于既定值”，取代现在凭经验定的 `agreement`、`low_score_share`。
- 人工从逐处审核改为按比例抽检（例如每批 5%），抽检结果同样写进 `review_log`。
- 用户在听写页提交的错误报告（`users/error_reports.py`，`/user/video-error-reports`）汇总到同一份数据里，某个视频的报告多了，就自动退回人工审核。

### 执行顺序

P0 → 评估集 → P1 → P2 → P3 → P4。P0 和评估集不依赖新模型，可以马上开始。P1 投入产出最高。P2 里的许可替换必须在大规模商用之前完成。

### 候选工具（2026-12 调研）

| 工具 | 用途 | 许可 | 说明 |
| --- | --- | --- | --- |
| Qwen3-ForcedAligner-0.6B | 强制对齐 | Apache-2.0 | 11 种语言，有 MLX 版 |
| SaT / wtpsplit | 分句 | MIT | 85 种语言，可限制句长 |
| Silero VAD | 静音检测 | MIT | 有 MLX 版 |
| Parakeet-TDT-0.6B-v3 | 第二个 ASR | CC-BY-4.0 | 25 种欧洲语言，原生输出词时间戳 |
| Qwen3-ASR | 第二个 ASR | Apache-2.0 | 52 种语言和方言 |
| ElevenLabs Forced Alignment、Speechmatics alignment、Rev.ai Alignment | 云端强制对齐（输入音频和已知文本） | 商用 API | 省事；FA-Bench 上 ElevenLabs 的词级精度一般 |
| MFA（Montreal Forced Aligner） | 强制对齐 | 需确认 | 每种语言都需要发音词典；2026-12-16 在评估集上试过，比 Qwen 略差，不用 |

不采用：

- torchaudio `MMS_FA`、ctc-forced-aligner 的默认模型、CrisperWhisper、Scicom Where-Words-Begin-and-End：都是非商用许可。Scicom 精度最高，可以用来在内部生成参考答案。
- ffsubsync、alass：只能修整体或分段的偏移，做不到逐句。
- WhisperX：不分句，带数字或符号的词对不上，句级功能还没完成。

参考资料：

- Qwen3-ASR / ForcedAligner 技术报告：https://arxiv.org/abs/2601.21337
- Qwen3-ForcedAligner（Hugging Face）：https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B-hf
- mlx-audio：https://github.com/Blaizzy/mlx-audio
- FA-Bench：https://arxiv.org/abs/2609.32396
- Where Words Begin and End：https://arxiv.org/abs/2610.17782
- ASR 方法用于强制对齐的对比：https://arxiv.org/abs/2406.19363
- torchaudio MMS_FA（许可说明）：https://docs.pytorch.org/audio/main/generated/torchaudio.pipelines.MMS_FA.html
- wtpsplit / SaT：https://github.com/bminixhofer/wtpsplit
- Silero VAD：https://pypi.org/project/silero-vad/
- Parakeet v3：https://arxiv.org/abs/2509.14128
- ElevenLabs Forced Alignment：https://elevenlabs.io/docs/overview/capabilities/forced-alignment
- Speechmatics alignment：https://docs.speechmatics.com/speech-to-text/batch/alignment
- Rev.ai Alignment：https://docs.rev.ai/api/alignment/



## 变更记录

每次改规则或写线上，在这里加一行（最新的在上面）。

| 日期 | 改动 | 线上 | 备份 |
| --- | --- | --- | --- |
| 2026-12-19 | 旧批次 `missing` 删除并写入线上：200 处送大模型判，48 个视频删判“不补”的 81 处（剩 257 处），不标精校；dry run 干净，写入 0 跳过 0 失败，独立核对 48/48 通过 | 已写 | 服务器 `/root/backups/backup_missing_old_20261218.json`，本地 `new/backups/backup_missing_old_20261218.json` |
| 2026-12-18 | `text` 标记试听页（`scripts/text_listen.py` → `new/text_confirmed_listen_20261218.md`）：从 451 处“词已确认”的标记里抽 20 处，待用户听，决定这类标记能不能删 | — | — |
| 2026-12-18 | 文档补全：大模型裁决层、只删标记的写入流程、评测结论汇总、数据和备份、监控 app | — | — |
| 2026-12-18 | 多语言找片（`scripts/find_zh_videos.py`）：中 49、日 30、韩 59、西 35、法 18 个有本语言人工字幕的 5–15 分钟候选，存 `new/multilang/` | — | — |
| 2026-12-18 | 线上剩余 22 处 `missing` 重判（`scripts/judge_missing_prod.py`）：只有 1 处“不补”且置信度 ≥ 0.9，不自动删，全部留人工；发现原计划的 33 处 12-16 已删 | 没写 | — |
| 2026-12-18 | 监控 app `align_monitor`（`app/`）；数据打包备份；删掉 `venv_qwen` 和 service 里两个 WhisperX 死文件；仓库推到远端 `nasuf/dictation-studio-align`（public） | — | `~/Projects/dictation-studio-backup/align-data-2026-12-18.tar.gz` |
| 2026-12-18 | `dictation-studio-align` 成为 git 仓库：只跟踪 `scripts/`、`docs/`、顶层小配置，音频/模型/数据缓存被忽略。这份文档从 `dictation-studio-service/docs/` 移过来（它在 service 里从未被跟踪）。service 只保留手动精校（`transcript_service.py`、后台编辑器、review_log），没有自动精校代码，行为不变 | — | — |
| 2026-12-18 | `dropped` 第二轮删除并写入线上：56 个视频删 63 处（剩 261 处），判据是“大模型盲听转写里没有被删且字幕缺的词”（评估集 34/34）；不标精校；写入 0 跳过 0 失败，独立核对 56/56 通过 | 已写 | 服务器 `/root/backups/backup_dropped2_20261218.json`，本地 `new/backups/backup_dropped2_20261218.json` |
| 2026-12-18 | 时间修复（`eval_time_fix.both_inside_1.0`，线上会改 211 个视频 445 句）：用户试听改动最大的 34 句里的前 6 句，认为线上现在的时间更好，决定不采用 | 没写 | — |
| 2026-12-18 | `dropped` 标记删除并写入线上：45 个视频删 55 处（剩 125 处），不标精校；dry run 干净，写入 0 跳过 0 失败，独立核对 45/45 通过 | 已写 | 服务器 `/root/backups/backup_dropped_20261218.json`，本地 `new/backups/backup_dropped_20261218.json` |
| 2026-12-18 | 用户听 `dropped` 抽样清单前 6 处，6 处都确认“需要删”，和模型一致 | — | — |
| 2026-12-17 | `dropped` 线上确认（`scripts/dropped_confirm_batches.py`）：147 处送大模型听，67 处判“删对了”（55 处置信度 ≥ 0.9，和它自己的盲听转写一致；Parakeet 在这里提供不了独立证据）；判“该留回去”的 57 处里 40 处和盲听矛盾，不可用来补词 | — | — |
| 2026-12-17 | `dropped` 评估的 3 个判错是评估集真相错了（用户听过），改正后大模型判“删对了”置信度 ≥ 0.9 时 20 / 20、不限置信度 26 / 26 | — | — |
| 2026-12-17 | `text` 标记评估：Parakeet 分流不可用；大模型判词对 104 个里 102 个词对，但只有 34 个时间也对，不删标记 | — | — |
| 2026-12-17 | `text` 标记的时间判断：用 Whisper 锚点检验，273 个标记一个都过不了（它们本身就是锚点不吻合才标的）；采用方案 1：只改说明，不删标记 | — | — |
| 2026-12-17 | 方案 1 批次确认（`scripts/text_confirm_batches.py`）：线上 1,270 处 `text` 标记送大模型听音频，462 处（36%）确认词对，涉及 305 个视频 | — | — |
| 2026-12-17 | 方案 1 写入线上：305 个视频的 462 处 `text` 标记说明改成“词已确认，请检查时间”，只改 `detail` 文字，不动起止/类型/字幕 | 已写，核对 305/305 通过 | 服务器 `/root/backup_text_detail_20261217.json.gz`，本地 `new/backups/backup_text_detail_20261217.json.gz` |
| 2026-12-17 | `dropped` 自动裁决评估：置信度 ≥ 0.9 时 19/20 对（95%）；3 个判错的真相待用户听（12-18 用户听过，是评估集的真相错了，见上面一行） | — | — |
| 2026-12-16 | MFA 3.4.5 在评估集 228 个视频上和 Qwen 对比：起止超过 1 秒 22.6% vs 20.0%（严格对应的句子 7.9% vs 4.8%），不换；误差大的句子主要是分句和人工不同 | — | — |
| 2026-12-16 | P2-3 VAD 边界吸附在评估集上试过，时间变差，不用 | — | — |
| 2026-12-16 | P1-2 第二版在新批次 163 处 `missing` 上试跑：63 处判“不补”可去掉，4 个视频可标 refined；抽样 20 处待用户听 | 没写 | — |
| 2026-12-16 | P1-2 第二版（先独立听写、写明取舍规则、不给 Parakeet 文字）：`missing` 判“不补”30 / 30 对，`dropped` ≥0.9 时 19 / 20 | — | — |
| 2026-12-16 | P1-2、P1-3 在评估集上试 `qwen3.8-omni-flash`（104 处），比现行规则差，不上线 | — | — |
| 2026-12-16 | 旧批次 384 个视频换成 v5：新标 refined 9 个、保持 53 个、改回未精校 112 个；322 个视频共 1,162 处标记 | 已写，`verify_v5.py` 384/384 通过 | 容器 `/tmp/backup_old_v5_20261216_200624.json` |
| 2026-12-16 | 删除大模型判“不补”的 56 处 `missing` 标记（32 个视频，不限置信度），4 个视频标为已精校 | 已写，核对 0 异常 | 容器 `/tmp/backup_llm_missing.json`，本地 `new/backups/backup_llm_missing.json` |
| 2026-12-16 | 文档按 v5 重写正文；线上写入脚本移入 `scripts/prod_v5/` | — | — |
| 2026-12-16 | 旧批次 387 个视频开始用 v5 在本地重跑（`scripts/old_v5.py`）。13 个不动：10 个精校后被人改过，2 个已公开，`be_smart:qdNE4WygyAk` 对不上 | 还没写 | — |
| 2026-12-16 | 新批次 380 个视频换成 v5：新标 refined 43 个、保持 82 个、改回未精校 83 个；255 个视频共 654 处标记 | 已写，`verify_v5.py` 380/380 通过 | 服务器 `/root/backup_v5_20261216_132643.json`，本地 `new/backups/` |
| 2026-12-16 | `qwen_align_sentences.py` 加“压扁的句子”改用锚点 | 随上一条 | — |
| 2026-12-16 | v5 合并规则（`qwen_decide.py`）、`text` 标记和门槛（`qwen_review_marks.py`）在 228 个评估视频上定稿；`batch2.py` 换成 v5，v4 存为 `batch2_v4.py` | — | — |
| 2026-12-16 | 旧批次 P1 自动裁决：984 处里去掉 183 处，26 个视频标 refined | 已写 | `/root/backups/backup_p1_old_20261216_013638.json` |
| 2026-12-15 | 新批次 P1 自动裁决：117 个视频去掉 271 处，39 个标 refined | 已写 | `/root/backups/backup_p1_20261215_143856.json` |
| 2026-12-15 | 分句修复，132 个视频更新 | 已写 | `/root/backups/backup_seg_20261215_084002.json` |
| 2026-12-15 | P0：网址和单位误报、标记去重；12 个视频删 22 处 | 已写 | `/root/backups/backup_p0_20261215_091556.json` |
| 2026-12-15 | P0-3：后端 `review_log`、`auto_transcript`（commit `2c9bc35`） | 已上线 | — |

## 附录：v4 规则（只用于复现评估）

v4 用 torchaudio 的 MMS_FA（CC-BY-NC）同时做两件事：合并时给两边文字打分，以及对齐句子时间。代码在 `scripts/batch2_v4.py` 和 `scripts/aligner.py`，输出 `batch/out_v4/`。和 v5 的区别：

- **合并打分**：`sc`、`sw` 是把这边文字强制对齐到这段音频（前后放宽 0.3 秒）得到的平均 CTC 得分，不是 Parakeet 听到的比例。
- **合并决定**（`merge.decide`）：没有 `unit_again` 和 `flat()` 两条；改写字幕只要求 `conf ≥ 0.8`、`sw − sc ≥ 0.4`（压缩说法 `conf ≥ 0.85`、不比较 `sc`）；长插入没有 0.97 的要求。
- **对齐**：MMS 发射概率按 20 秒一块算（前后各带 1 秒），所有句子的词连成一串、句间插星号 `*` 吸收非文字的声音。词内字母相隔超过 0.4 秒时只保留得分高的一部分；每个词最长 0.6 秒加每字母 0.12 秒。句子开头或结尾离 Whisper 锚点超过 1 秒的，只在锚点前后 0.6 秒的窗口里重新对齐。
- **句子得分**：`meanScore` 是句内各词 CTC 得分的平均，低于 0.3 的词记 `weakWords`；`low score` 标志是 `meanScore < 0.5`。
- **`text` 标记**：至少 4 词、`meanScore < 0.4` 的句子；但 Whisper 听到 80% 以上、开头离锚点不超过 0.3 秒、结尾不超过 0.5 秒、且 `meanScore ≥ 0.2` 的不标。
- **发布门槛**：`agreement ≥ 0.90` 且 `low_score_share ≤ 0.10`。

## 系统现状和路线图（2026-12-19 更新）

### 现状

自动精校系统现在是“机器做大部分、人工兜底小部分”的状态，不是失控。已经做了的优化是系统性的、可复现的：

| 方面 | 做了什么 | 效果 |
| --- | --- | --- |
| 文字校正 | Whisper + Parakeet 两个 ASR 交叉验证，合并时按规则决定用哪边 | v5 和人工版本的差异约 0.36 处/100 词，比 v4 略好 |
| 时间对齐 | Qwen3-ForcedAligner 对齐，再用 Whisper 锚点复核 | 和人工句子首尾都对应的句子：中位偏差 0.19 秒，起止超过 1 秒约 4.8%；MFA 和静音吸附都试过，更差 |
| 审核标记 | 按规则自动打 `text`、`missing`、`changed`、`dropped`、`added` 标记 | 标记的句子 34% 确实有问题，没标记的句子错误率低得多 |
| 自动裁决 | Parakeet 投票能确定的标记自动去掉；大模型确认“不补”的 `missing`、盲听确认没说的 `dropped` 也去掉；`text` 只改说明 | Parakeet 新旧批次去掉 454 处；`missing` 去掉 137 处（新批次 56、旧批次 81，评估集 30 / 30）；`dropped` 去掉 118 处（评估集 34 / 34，用户抽听 6 / 6） |
| 质量门槛 | `agreement ≥ 0.90` 且被标记句子不超过 10% 才能直接发布 | 拦下了大部分差视频 |
| 流程 | 每步有评估集对比、写入前空跑、写入后独立核对、备份可回滚 | 新旧批次都已上线，没有写坏过 |

**线上剩余标记**（private 视频，2026-12-19；由 12-17 的线上导出减去之后的三次写入算出，不是新导出的）：

| kind | 新批次 | 旧批次 | 合计 | 能不能再自动处理 |
| --- | --- | --- | --- | --- |
| `text` | 424 | 898 | 1,322 | 其中 451 处已确认词对（另有 11 处没有锚点），能不能删取决于用户试听 |
| `missing` | 100 | 121 | 221 | 不能，都是模型判“该补”或“都不对”的 |
| `dropped` | 7 | 26 | 33 | 不能：29 处判据不够（`said` 13、`said_not_kept` 10、`mid` 6），4 处本地没有结果 |
| `changed` | 12 | 5 | 17 | 暂时不能，样本太少 |
| 合计 | 543 | 1,050 | 1,593 | |

### 还没做的（优先级从高到低）

1. **`text` 标记能不能删**：占剩余标记的 83%。评估集说被标记的句子有不少时间和人工差 1 秒以上，但用户试听时间修复时觉得线上时间是准的。试听页 `new/text_confirmed_listen_20261218.md` 从 451 处“词已确认”的里抽了 20 处，等用户听完决定这 451 处怎么处理。其余 `text` 标记（词没确认的、“几乎没听到”的、疑似说话人名的）不在这次范围内。
2. **新视频一键跑完**：大模型这一层（`missing` 判“不补”、`dropped` 第二轮的盲听判据）还是按批次手动跑的单独脚本，没接进主流程。下次导入新视频前要接上。
3. **删完无标记、未精校的视频**：`dropped` 两轮 21 个、旧批次 `missing` 5 个，按用户决定保持未精校，以后统一决定。
4. **自动发布和抽检（P4）**：还没做用户错误报告汇总和按比例抽检。要放心自动发布，需要这层兜底。
5. **多语言支持（P3）**：现在只支持英语。2026-12-18 五种语言找片完成（见 P3 节），下一步是选定语言、挑 10–15 个视频搭这个语言的评估集。
6. **人工审核**：上表里不能自动处理的部分。新批次的 22 处 `missing` 有试听页 `new/missing_prod_listen_20261218.md`。

已经结束、不再做的：换更准的对齐器（静音吸附和 MFA 都比 Qwen 差）、时间修复（用户否决）、大模型改文字（不可靠）。`text` 标记方案 1（只改说明）已上线：1,270 处送检，462 处（36%）词被确认。
