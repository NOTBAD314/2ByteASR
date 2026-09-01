# Recognition 管线架构（ASR 三路仲裁）

> 深入转写/仲裁/断句/输出时读本文。总览见根目录 `ARCHITECTURE.md`。
> 本文事实源：代码 + 2026-08 各轮工程报告（已归档于 `docs/reports/archive/`）中仍被当前测试锁定的部分。

## 运行入口与队列接口

```text
2ByteASR.bat / 2ByteASR.exe
  → quick_start.py                （环境探测、启动跟踪、PySide6 主窗口）
  → twobyteasr.ui.MainWindow      （PySide6；tkinter 仅作启动失败兜底弹窗）
  → twobyteasr.service.run_media_queue   ← UI 与字幕核心之间的唯一队列接口
  → moss_firered_pipeline.process_media  （11 阶段媒体流程）
```

**边界规则（不可破坏）**：`service.py` 是 UI 与字幕核心之间唯一的队列接口。未来更换界面必须继续调用服务层，
不得从 UI 直接调用模型或字幕规则。UI 只消费 `PipelineEvent` 结构化事件，不得解析控制台文字判断状态。

## 模块职责（转写/文本核心）

| 模块 | 只负责 |
|---|---|
| `twobyteasr/service.py` | 队列、取消、失败隔离、覆盖策略和结构化事件（headless 编排） |
| `twobyteasr/runtime.py` | 每批任务唯一的 `RuntimeContext`、作用域与旧变量兼容镜像 |
| `moss_firered_pipeline.py` | MOSS/FireRed/声纹组合及 11 阶段媒体流程（根目录大模块，冻结历史布局） |
| `twobyteasr/pipeline_runtime.py` | 通用并行调度、最终阶段调用顺序、事务输出与报告收尾 |
| `twobyteasr/asr.py` + `asr_schema.py` | FireRed-AED 与 Qwen3-ASR 文字证据；结果 schema 契约（见下） |
| `twobyteasr/correction.py` / `correction_safety.py` | 校对门面、多 ASR 共识、数字保护与编辑裁决 |
| `twobyteasr/polishing.py` | 云端受限校对（只读提示词约束：不改说话人/时间戳/词序） |
| `twobyteasr/segmentation*.py` / `grouping.py` / `cue_cleanup.py` / `text_rules.py` | 断句、对齐、孤字清理、文本规范 |
| `twobyteasr/domain_terms.py` / `glossary_*.py` | 游戏术语发现、多词库合并、学习候选（仅从稳定人工编辑学习） |
| `twobyteasr/timing.py` / `output.py` | 时间轴量化、最终校验与 SRT/TXT/分轨/复核轨输出 |
| `twobyteasr/cache.py` / `reporting.py` | 媒体身份与阶段缓存（签名含影响输出的参数）、任务报告 |
| `subtitle_core.py` | 兼容门面：共享只读常量与旧公开 API；**新算法不得放这里** |

## 性能依赖图

```text
统一 16k 音频
  ├─ MOSS（GPU，长素材最多双路分块） ─┐
  ├─ FireRedVAD（CPU，与 MOSS 并行） ─┼─ 主播主稿
  └─ FireRed-AED（GPU） ───────────────┘
          └─ Qwen3-ASR（与 FireRed 并行，VAD 短块 batch=8；API/本地 1.7B 可选）

主播主稿 → 云端模型受限校对 → 云端模型全文断句 → 本地时间轴保护 → 事务输出
```

MOSS 与 FireRed/Qwen 不全部重叠运行：四个 GPU 负载同跑虽未超 14GB 显存，但争用使墙钟时间比两组顺序更长
（结论以真实墙钟基准为准，不做纯单阶段速度优化）。

## ASR 结果 schema 契约（P9A-R7.2 起冻结）

- 转写结果走 `asr_schema.py` 的显式 schema；FireRed 证据与 Qwen 复核各占 canonical 计数，
  不允许管道中途静默吞掉一路结果（历史 bug：frozen Qwen 在 finally 中吞结果）。
- 四个根文件 `quick_start.py` / `subtitle_core.py` / `moss_firered_pipeline.py` / `auto_asr.py`
  通过构建 ID 互相校验一致性（启动横幅形如 `2026.08.10-v7.18-asr-result-schema-v2`）。
  改任何一个文件的契约时必须同步四文件与横幅版本。
- 会话复用：同一队列内本地 ASR 模型（Qwen3-ASR）会话懒加载、跨素材复用、队列结束统一释放；单素材不保留。

## 修改边界（长期约束）

- 模型阶段只返回证据，不直接写最终字幕文件。
- 云端模型不得改动说话人、时间戳或原文字序；本地保护失败时回退 ASR 原文。
- 会改变模型输出的参数必须进入对应缓存签名。
- 新增并行必须有串行回退，并验证真实墙钟时间。
- 性能开关入 `twobyteasr_settings.json` 并写入任务报告快照。
- `RuntimeContext` 是每队列唯一事实源；`subtitle_core.py` 的 `RUNTIME_*` 同名属性仅为旧入口兼容镜像，
  新代码不得从门面复制这些可变值。

## 已知技术债（摘录，全表见 `docs/KNOWN_ISSUES.md`）

- `subtitle_core.py` 仍是兼容门面；阶段模块经它共享只读常量，目标是最终移除剩余 `import *`。
- `moss_firered_pipeline.py` 约 17 万字符的单文件，冻结历史布局，拆分需专门一轮。
