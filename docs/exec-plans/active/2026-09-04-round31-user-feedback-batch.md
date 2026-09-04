# 2026-09-04 三十一轮：用户实测七项反馈（识别引擎×2 + 词库 UI + 剪辑面板×3 + FLV 字幕不显示）

## Goal

新 EXE（5dce367）用户实测反馈七项全闭环。三十轮剪辑对位用户已确认无问题（✅ 验收通过）。

## 用户反馈（2026-09-04 晚，附四张截图，agy 读图留档 tmp/review/round31-user/）

1. **SenseVoice 识别失败**，且光准备模型就花 30s。图1 可见报错文案
   "识别未完成 · 识别失败，请检查模型与运行日志"。
2. **本次识别词库 UI**：五个复选框行文本被压成几像素切片（行高/裁剪 bug）显示不全；
   要求改成下拉式；不要默认选中"洛克王国世界"。
3. **Qwen3-ASR-1.7B**：识别二十分钟后所有识别过的字幕完成后又消失了；
   "这个要开启时间戳功能"。
4. 剪辑面板（图2）：收起/展开后"设置"点击无任何效果；设置是不常用功能不应这么显眼；
   收起后只剩"分析录播"，应显示空白但有分隔的剪辑候选区。
5. 候选卡（图3）：证据行"弹幕高峰…"一个字占一行（标签容器宽度塌陷）且截断丢字
   （agy 实证：只剩"弹/幕/高"竖排，"峰"丢失）。
6. 候选卡（图3）："为什么值得剪"下面内容文字要大一点且白字（现在吃力）。
7. FLV 工程（图4）："我在视频层创建了字幕后这普通字幕并没有显示出来"——cue 存在
   （列表+时间轴+红色播放头穿过）、选中态正常（变换框 8 锚点在画布上），但画面上
   **没有任何字幕字形**。

## Non-goals

- 不动三十轮已验收的剪辑对位链路。
- 不重做剪辑助手召回逻辑（二十九轮刚定稿，本轮只修呈现与面板行为）。

## Acceptance criteria（全部达成 ✅）

- [x] ①SenseVoice：frozen 子进程路由（`sensevoice_worker.py`，main venv 一次进程跑完
      所有块；真模型冒烟：装载 2.28s/推理 343ms/RTF 0.068）；主力路径异常不再被
      吞成空结果（`backend_override` 时透传）；spec 双位打包。
- [x] ②词库：QComboBox 可勾选下拉（矮窗口不再压成切片）+ 默认不选任何词库 +
      setModel 后维持 -1（agy 抓出的"显示首项 vs 摘要说未选"矛盾已修）。
- [x] ③消失：快速分析最终带时间轴 cue 留在工程（仅当无正式字幕/现有即上次分析稿；
      正式识别仍整体替换）；Qwen3 超 25s 单区间强制切分（45s 片不再透传成巨型 cue）。
- [x] ④面板：候选区常驻（空态=分隔线+占位说明）；唯一设置入口=低显眼「分析设置」
      折叠钮；每次点击都有视觉+状态变化。
- [x] ⑤证据：LLM 字符串载荷四层矫正（analyzer/validate/from_dict/卡片），单字一行
      与 [:3] 截断根除。
- [x] ⑥排版：highlightReason/highlightEvidence 13px 白字；时间区间与标题去重。
- [x] ⑦字幕隐身：`_ensure_renderer_when_visible`（隐藏期不提交 NONE 结论，可见后
      补一次重算），showEvent+window_activity 两入口接入；FLV 真机 hide/show 循环
      sub-text 恢复实证。
- [x] 测试：round31 新增 6 项绿；p68 契约同步（词库默认不选）；headed 9/9；
      agy 评审 6.0→8.3→**9.2/10**（三轮，含真 bug 抓取）；回归 69 绿+6 存量失败
      （p68 已录 KI）+2 存量（KI-15）。

## Verification（已执行）

- 单测 `tests/test_round31_user_feedback.py` 6/6：字符串矫正、45s 切分、面板状态机、
  分析稿保留（含"正式字幕不被覆盖"反向用例）、渲染器恢复重试。
- headed `scripts/verify_round31_feedback_headed.py` **9/9**：面板空态/候选卡证据整句/
  折叠展开/词库默认不选/FLV hide→show 后 sub-text 恢复。
- worker 冒烟：`sensevoice_worker.py` + models/SenseVoiceSmall + FLV 真语音
  （953-958s 段）转写成功。
- agy 三轮：6.0（抓出 combo 显示矛盾=真 bug）→修复→ 8.3（抓出时间三重重复）→修复
  → **9.2/10 终审通过**（记录 tmp/review/round31-agy-panel*.txt）。
- 回归：round29/p63/p68/studio_project/asr 系列/service 层 129+ 绿；p68 六项与
  p63 两项失败 stash 对照=HEAD 存量（KI 已录）；test_studio_ui 已知顺序崩溃不变。

## Progress

- 2026-09-04 全部七项闭环。EXE 待重建（sensevoice_worker 需随包，dist 现包无）。

## Blockers

- 无。待用户真机验证：SenseVoice 快速分析（EXE 重建后）、Qwen3 增量 cue 粒度、
  剪辑面板观感、词库下拉、alt-tab/最小化后字幕不再消失。

## Findings（根因全部定案，日志/探针实证）

- **①SenseVoice**：EXE frozen 宿主无 torch/funasr；`transcribe_funasr_reference`（asr.py:817-890）
  在宿主进程 import funasr 必炸，异常被 `asr.py:1362-1372` 吞成 `return []` →
  `MODEL_FAILED empty_result` →"识别失败"。审计元数据 `.venv-moss/moss_worker` 是
  硬编码假值（moss_firered_pipeline.py:3756-3757）。"30s 准备"=增量 pass
  24.6s 空跑+装载。`.venv-main` 有 funasr 1.4.1+torch 2.11 → 仿
  `_transcribe_qwen_worker` 走 main venv 子进程可修。
- **②词库 UI**：`studio_media_flow.py:750-780` 裸 QCheckBox 竖排；压扁根因=
  ModalHost 高度钳制 `ui.py:3190`（主窗口矮时 sheet 被压到 minimumSizeHint 以下，
  底部行成切片）。默认勾选=工程绑定 ∪ 主页全局记忆（`ui.py:6690`），非硬编码。
- **③消失+时间戳**：快速分析模式 final cue_delta 用磁盘旧 cues（analysis 分支
  `studio_project.py:1825-1836` 不写 cues）→ `studio_media_flow.py:1018` 删光
  provisional → `ui.py:3933` 重开工程。管线其实产出 438 条带时间轴 cue 但只进 TXT。
  Qwen3：`return_time_stamps=False` 硬编码×2（worker:55、asr.py:1434）；字级时间戳
  需未下载的 Qwen3-ForcedAligner-0.6B（现成 aligner 路径 asr.py:472-560 待模型）；
  45s 增量片整体透传（asr.py:1004 只在合并下一段时限长）=一条 40s 大段 cue。
- **⑤证据一字一行**：LLM 把 danmaku_evidence 返回成**字符串**，
  `[str(item) for item in str]` 拆成单字列表（analyzer:627 + validate:185 +
  from_dict:252 同病），卡片 `[:3]` 截 3 字 →"弹/幕/高"。
- **⑥字号颜色**：highlightReason=text_secondary 灰、无字号（studio_theme.py:429）。
- **④面板**：`_apply_stage` 的 `show_candidates = stage==candidates AND
  has_candidates`——无候选时两个 tab 点击都无视觉变化（"点击无效"）；收起后
  candidates 区整体消失只剩分析录播。
- **⑦字幕隐身**：`hideEvent`（studio_ui.py:2363-2392）撤销所有权+隐藏原生字幕；
  复显时 `showEvent` 虽调度 ensure_active_subtitle_renderer，但用户日志实证
  window_activity 单发在页面隐藏窗口期执行→提交 NONE，暂停态无 playhead 事件
  自愈=字幕永久隐身（studio-open.log 21:18:53.99-54.00 完整序列：transform_hide→
  HIDE_STEP 全套→window_activity owner=none visible=False，截图播头 955804 即
  此刻之后 66ms）。mpv/libass 本身在该 FLV 上渲染正常（mpv.com 探针 SUBTEXT 命中；
  dev 合成工程全流程 create→edit→commit→position-edit 37/37 稳定 NATIVE）。
- 剪辑对位：用户确认长视频对位已好（三十轮验收 ✅）。

## 本轮实现范围

- 修：①②③④⑤⑥⑦（全七项）。
- 记录不做（见 Findings 与 PROJECT_STATE 下一步）：字级时间戳 Qwen3-ForcedAligner-0.6B
  （模型未下载，现成 aligner 路径待模型）、frozen 增量会话每 chunk 冷启动 2.4s 的进程
  复用、MOSS 审计元数据假值（moss_firered_pipeline.py:3756）、ModalHost 高度钳制
  （ui.py:3190）系统修、识别对话框控件宽度锯齿。

## Progress

- 2026-09-04 计划建立；agy 读图四张完成（tmp/review/round31-user/agy-read-1/2.txt）。
- 2026-09-04 七项根因全部定案（见 Findings）；开始实现。

## Blockers

- 无。
