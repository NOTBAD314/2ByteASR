# 2026-10-21 没填 API Key：AI 断句与校对默认关闭，开始前提醒

## Goal

用户反馈（2026-10-21 15:00）：“很多用户不想填 AI 断句的 API Key，所以最好也能本地运行（在有字级时间戳的情况）。没填 API Key 就默认关闭 AI 断句、AI 校对那些；也要弹出提示或警告，例如只有主力转写而没有字级时间戳，或者没填 API Key 无法启用 AI 断句，确定要继续吗。然后实测一下这样也能成功输出字幕吗。”

1. 没填 API Key 的步骤（AI 校对、AI 断句）在界面上显示为关闭，并说明“没填 API Key，先关闭；填好 Key 后自动打开”；这时用本地规则断句（MOSS 自然语句 + FireRed / Qwen3 对齐的字级停顿）。
2. 点「开始生成字幕」时，如果有步骤因为没 Key 用不了，或者这次没有字级时间戳（只有主力转写的句段时间），先弹窗说明限制并问“确定要继续吗”，可以继续、去填 Key 或取消；可勾“以后不再提醒”。
3. 实测：没有任何 Key，真实窗口、真实本地模型，分别在有字级时间戳和没有字级时间戳两种情况下跑完并导出字幕。

## Non-goals

- 不改识别结果 schema、`.2byteasr` 工程格式、settings schema；已保存的 `enable_ai_polish` / `use_ai_grouping` 仍是用户的选择，不因为没 Key 被改写（填上 Key 后按原选择打开）。
- 不改 AI 断句 / AI 校对 / 本地断句算法本身；不新增本地大模型。
- 工作台里用户主动点的 AI 功能（AI 断句菜单、词库 AI 校对、翻译等）维持 10-15 的“没 Key 先说明”做法。
- 不打包进日常、不发布（需要用户同意）。

## Acceptance criteria

1. 没有任何 Key（默认设置）：AI 设置窗口里“字幕校对使用 AI”“全文断句使用 AI”显示为关闭且不能打开，旁边写明原因；首页 AI 卡片写明“AI 断句和校对已关闭”。已保存的开关值不变。
2. 在 AI 设置窗口的密钥框填入 Key（或别处保存了 Key）后，对应开关自动恢复成已保存的选择；取消对话框时恢复原样；只缺其中一步的 Key 时只关那一步。
3. CLI 账号登录、本机回环等不需要 Key 的服务不受影响。
4. 开始识别时：
   - 没 Key 的步骤：弹窗写“没填 API Key，无法启用 AI 断句 / AI 校对，这次用本地规则……”；
   - 没有字级时间戳（字级时间轴关闭、云端只回句段时间等）：弹窗写“只有主力转写，没有字级时间戳……”；
   - 两种都没有问题时不弹；按“取消”不开始任务；“去填 API Key”打开 AI 设置；“以后不再提醒”按同样的情况记住。
   - 测试根目录（`TWOBYTEASR_TEST_ROOT`）下不弹，只写日志，避免离屏测试卡住。
5. 实测：没有任何 Key 的隔离配置，真实窗口 + 真实本地模型：(a) 有字级时间戳（FireRed）跑完、弹窗只提 Key、导出 SRT；(b) 没有字级时间戳跑完、弹窗两条都提、导出 SRT。看一遍字幕内容和每条长度。
6. 新文字有十一种界面语言的译文；相关单元测试通过。

## Current state（动手前，2026-10-21 15:20，基于日常来源 `fbc8b5b`）

- 10-15 一轮已做：开始识别时没 Key 的步骤自动改用本地规则（`persist_ai_configuration(local_without_key=True)` → `_text_ai_local_roles` → `_run_settings_snapshot` 只关这次任务的开关），日志写“没填 API Key：这次用本地规则断句……”；当时决定**不改开关默认值**，界面上两个开关仍显示开着。
- 10-21 新手引导一轮把首页 AI 卡片改成“还没填 API Key · 推荐 DeepSeek / 翻译和断句要用”（黄色），不再说“不填也能用”。
- 本地断句已存在：`grouping.fallback_group` 保留 MOSS 句子，超过 12 字或 5 秒的用 FireRed 字级停顿、标点重切（`cues_from_resegmented_texts(comfort_max_chars=12)`）；没有字级时间时 `segment_content_timeline` 只能按句段时间估算。
- 开始前唯一的确认框是“本次识别会上传音频”（`_confirm_run_disclosure`），测试根目录下不弹。字级时间戳来源只在 `run_disclosure()` 的文字说明里，没有可判断的字段。

## Tasks

- [x] M1 判断哪一步缺 Key（`text_ai_roles_without_key`）；AI 设置里的开关按 Key 显示/禁用、说明文字；保存、取消、方案切换都保留用户原来的选择；首页卡片文字。
- [x] M2 `run_disclosure` 加 `word_timing` 字段；开始前的确认框（继续 / 去填 API Key / 取消 / 以后不再提醒）。
- [x] M3 译文；单元测试。
- [x] M4 `verify_no_key_local_headed.py` 支持真实素材与新弹窗；真实窗口跑有 / 没有字级时间戳两种。
- [x] M5 文档：PROJECT_STATE、RECENT_CHANGES、KNOWN_ISSUES、CODE_MAP、architecture/recognition；计划移入 completed。

## Findings

- 本地断句早就在：开始识别时没 Key 的步骤自动走 `grouping.fallback_group`（10-15 一轮）。这次缺的是界面上看得出来、开始前问一句。
- 字级时间戳确实有差别（同一段 2 分钟实况、同一份本机 Qwen3-ASR 主稿）：开 FireRed 时每条字幕的起止跟着语音走，停顿处自然断开（“勾引纳努特吗？”“还有A吧”单独成条），40 条里 23 条有实测字词；关掉时每条按约 3 秒平均分，跨过停顿也连在一起（“啊 还是换种风格来吧还有”）。
- 语速快、几乎不停顿的地方，本地规则仍会切在词中间（“就凭你还想阻止｜我？”“银河｜联军”）：本地修复的打分里 12 字舒适上限压过标点加分。改打分要动断句保真那一串检查，本轮没改，记入[已知问题](../../KNOWN_ISSUES.md)。
- SenseVoice 主稿和 FireRed 在嘈杂实况里文字对不上（字锚覆盖 0–85%），对不上的那段只能按句段时间估算；换本机 Qwen3-ASR 主稿后对得上的多。
- 第一次实测用的 `艾尔登法环 DLC 直播.mp4` 其实是以前合成的 60 秒纯音调视频，SenseVoice 正确地认不出字；改用你的视频 `[NOTBAD]前段.mp4` 前 2 分钟（复制到 tmp，原文件没动）。
- 四次任务状态都是“部分完成”：检测到多位说话人需要确认（既有设计），与 Key 无关。
- 验收脚本本身的漏洞：`home-release-flow` 场景在没有测试根目录时，QSettings 换成 ini 文件发生在主窗口模块导入之后，`main_ui_helpers` 仍拿着原来的类，把 `paths/last_media_directory` 写进了真实注册表（10-15 那轮的同一脚本应该也有）。前后注册表导出对比发现后已逐字恢复（与运行前导出完全一致）；脚本改为在导入界面前换好，并在每次运行前后比对真实注册表，有变化就判失败。

## Decisions

- 开关“显示关闭”而不是改写已保存值：老用户填了 Key 的选择不受影响；新用户没 Key 时界面诚实，填上 Key 就自动用上 AI（沿用 10-15 的原则）。
- 缺 Key 时开关禁用而不是可以打开：打开了也跑不了，禁用 + 说明比“开着但实际没用”更清楚；密钥框仍然显示，填入 Key 立即可用。用户自己关掉的开关不锁，也不显示说明。
- 提醒框放在“本次识别会上传音频”之前；分析用途的识别（工作台内部）不问；测试根目录下只写日志。“以后不再提醒”按“缺哪几步的 Key + 有没有字级时间戳”分别记住。
- 不改本地断句打分（见 Findings），另作后续。

## Blockers

## Acceptance（逐条核对，2026-10-21 16:15）

1. 通过：真实窗口（5 次）首页卡片“AI 断句和校对已关闭”、AI 设置里两个开关关闭且禁用、下方写原因；已保存的开关值仍是开（报告里这次任务记为关）。截图 `01a-ai-settings-no-key.png`。
2. 通过：真实窗口在密钥框填入 Key 后两个开关立即恢复成开（`01b-ai-settings-key-typed.png`），按取消后恢复关闭、未保存 Key；只缺一步、用户自己关掉的开关由单元测试覆盖。
3. 通过（单元测试：CLI 登录不算缺 Key）。
4. 通过：真实窗口里有字级时间戳时提醒框只写缺 Key，没有时两条都写（`01c-run-limits-box-1.png`）；先按取消不开始任务、日志写“已取消”，再点开始按继续生成后正常识别；“去填 API Key”、“以后不再提醒”、分析用途、测试根目录由单元测试覆盖。
5. 通过：没有任何 Key、你的视频前 2 分钟，SenseVoice + FireRed（48 项，两次）、SenseVoice 无时间轴（44 项）、本机 Qwen3-ASR + FireRed（45 项）、本机 Qwen3-ASR 无时间轴（44 项）都识别完成，完成页导出 SRT/ASS/TXT/JSON，工作台编辑、剪切、保存重开、导出四种字幕和视频都成功。字幕内容与长度见 Findings。
6. 通过：14 条新文字的英、日、韩、西、德、法、葡、意、俄与繁中；`i18n_locales.py check` 通过；新测试 22 项通过。

## Progress

- 15:26 读完现状（10-15 计划、`ui.py` AI 面板、`run_disclosure`、`grouping.fallback_group`、`verify_no_key_local_headed.py`），写计划。代码在 `tmp/no-key-local-20261021/source`（分支 `claude/no-key-local-segmentation-20261021`，基于日常来源 `fbc8b5b`）。
- 15:38 M1–M3 代码完成：`SwitchControl.set_forced_off`（显示关闭并锁住，`isChecked()` 仍是保存的选择）；`ui.text_ai_roles_without_key` + `MainWindow._sync_ai_switches_with_keys`（由 `_refresh_ai_summary`、密钥框/地址变更、开关切换触发）；AI 设置里开关下方的说明；首页卡片“AI 断句和校对已关闭”；`run_disclosure()['word_timing']`；`_confirm_run_limits` / `_run_limit_lines`（在“上传音频”确认之前）。14 条新文字的 10 种译文（`i18n_locales.py add` + 繁中手写），`check` 通过。新测试 `tests/test_no_key_switches_and_run_limits.py` 22 项通过。开始实测前备份了真实 `HKCU\Software\2ByteASR` 与 `%LOCALAPPDATA%\2ByteASR` 文件清单（`tmp/no-key-local-20261021/evidence/`）。
- 15:45 真实窗口 (a)：界面检查全过，但素材是以前合成的纯音调视频，SenseVoice 认不出字、任务失败（素材问题）。提醒框太窄、折行难看，加宽。
- 15:52–16:03 改用你的视频前 2 分钟：(a2) SenseVoice + FireRed 48 项、(b) Qwen3-ASR 无时间轴 44 项、(a3) Qwen3-ASR + FireRed 45 项、(b2) SenseVoice 无时间轴 44 项，全过。16:01 提交 `d6c8fb2`。
- 16:04 前后对比发现验收脚本把 `paths/last_media_directory` 写进了真实注册表（见 Findings），已恢复成运行前的值（导出与运行前一致）；脚本修正并加真实注册表比对，16:08 (c) SenseVoice + FireRed 再跑 48 项全过、真实注册表无变化，提交 `ca39c79`。`%LOCALAPPDATA%\2ByteASR`（除缓存、模型、日志、运行环境）文件清单前后一致。
- 16:12 相关 30 个测试文件逐个跑，与基线工作树（`fbc8b5b`）比对失败名单：新增只有 `test_cli_upgrade_diagnostics` 3 项（用 SimpleNamespace 假窗口调 `_refresh_ai_summary`）→ 改成 `getattr` 可选调用后 25 项通过；`test_round42_studio_recognition` 两边在同一处卡住（`test_studio_recognition_start_failure_lands_on_chip`，基线原先缺字体连导入都失败）、`test_run_reentry_guard` 两边都超时（已知）；其余失败两边相同。最终代码上 11 个关键文件重跑，只剩与基线相同的 3 项旧失败。
- 16:15 文档更新，计划移入 completed。没有打包进日常。
