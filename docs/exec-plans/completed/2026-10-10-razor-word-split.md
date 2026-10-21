# 2026-10-10 剃刀切分退回比例估算：恢复真实字级切分，重做切分预览

最后更新：2026-10-10 晚（已换进原日常入口；限制见 Blockers 与 KNOWN_ISSUES）

## Goal

Studio 剃刀切字幕时，文字归属由本工程保存的真实字级时间决定；预览与实际切分共用一套计算；预览直接画在字幕块内和固定位置，不再用大浮窗遮住波形；鼠标移动时跟手。

## Non-goals

- 不改识别结果 schema、`.2byteproj` 工程版本、settings schema。只在已有的 `studio_state.caption_timeline` 回执里继续用原有字段。
- 不在 Studio 里新增“按需调用 FireRed/Qwen 重新对齐一小段”的模型流程（见 Blockers）。
- 不改合并工具的卡片（只记录）。
- 不改视频轨剃刀（Ctrl+K、视频片段剃刀）。

## Acceptance criteria

- [x] 用户截图那条字幕（洛克！看月下决斗！_1，“主播投的是对面的没挡眼睛的哥哥”）在多个位置切分，文字按 FireRed 字级时间分配，不再显示“文字按比例估算”。
- [x] 查清并写明为什么原本的字级切分会退回估算（具体代码路径和工程数据证据）。
- [x] 字级证据的几类丢失路径都修好：AI 校对删语气词后的整段丢弃、同音字替换、FireRed 重叠/重复 token、Studio 改字后回执不再匹配、已切过的回执为空。修好后仍缺对齐的段落明确显示“缺少字级对齐”。
- [x] 预览与提交共用同一结果（切点、文字分界、前后文字、字词分配）；提交时若与预览不一致则拒绝而不是重新分配。
- [x] 字的开头、结尾、两字间停顿、句首、句尾：不漏字、不重复、无负时长或意外零长度；同一停顿内移动不跳字。
- [x] 连续切分、撤销、重做、保存重开后，文字、字词回执、时间一致。
- [x] 片段移动、裁短、波纹删除后仍在当前工程时间上正确预览与切分。
- [x] 不同字数的替换或手动改字后，不拿旧下标冒充字级切分。
- [x] 新预览：字幕块内直接显示前后两段与分界字；细切线；时间尺上有切点时间；固定位置的精简信息；波形不被遮挡；悬停只画局部，不写工程、不产生撤销记录。
- [x] 多说话人重叠：只切目标轨道的字幕，拖动时不跳到其他说话人。
- [x] 回归：切分/裁剪快捷键、Ctrl 拖动双边修剪、多选拖动与吸附、选集空隙、空隙删除、字幕与影音轨独立操作、撤销/重做、保存重开、时间轴缩放。
- [x] 实际 EXE 中操作并截图：鼠标移动时切点与前后文字同步变化，波形可见。
- [x] 文档：PROJECT_STATE / RECENT_CHANGES / KNOWN_ISSUES / architecture studio / ADR。

## Current state / Findings

证据：`%LOCALAPPDATA%\2ByteASR\Projects\2026-10-09 20-09-41 洛克！看月下决斗！_1__c3f0…\`（只读复制到 `tmp/razor-split/`）。

1. 预览卡上的提示只看 `SplitPreview.timing_source`：`resolve_split` 调 `cue_words` 拿不到字词就走 `estimated_text_allocation`（字数 × 时长比例）。卡片和提交都走这条分支，所以不是文案问题。
2. 该条字幕的证据 `segment:2` 有 16 个 FireRed 实测字（`caption_arbitration.acoustic_words`，“呃主播投的是对面的没挡眼睛的哥哥”）。识别时 AI 校对只是删掉开头的“呃”，`polishing.py` 对任何文字变化都写一条 `terminology_normalization` 回执（`requires_acoustic_alignment: True`）。`cue_word_alignment.cue_words` 遇到这种回执就把**整段证据跳过**（包括没被改动的实测字），剩下的 `segment:3` 拼不出这句 → `text_changed_or_inside_multi_character_token`。这段跳过逻辑在工作区未提交改动里（`git diff` 可见），配合识别侧“删字也写回执”造成回归。
3. 同一工程 64 条里 15 条拿不到字词：1 条上面原因；10 条是同音/近音替换（FireRed “队位/本息/电击/护甲”，最终文字“对位/本系/电系/互砸”），旧逻辑要求逐字完全相同；2 条是 FireRed 同一字记两次且时间重叠（“然然后”“两两边”），旧逻辑只要有重叠就整条放弃；1 条（“了一龙”）确实对不上。
4. 打开工程时 `ensure_independent_captions` 把当时 `cue_words` 的结果冻结进 `caption_timeline.instances`；之后 Studio 只读回执。回执 `text` 与字幕文字不同（改过字）就不再返回字词；回执为空的（例如用估算切过的两段）永远为空。用户另一工程“未命名工程 8”193 条中 112 条没有字词（64 文字不同、25 词库映射、23 重叠）。
5. 用户实际做过一次切分（autosave）：6448ms 附近按比例给了“主播投的是对面的 | 没挡眼睛的哥哥”切在 5858ms；按实测，5858ms 在“对”（5513–6060）发音中。
6. 旧拖动预览每次移动都 `update()` 整个时间轴静态缓存，并在拖动经过时可能改到其他说话人的字幕（`_cues_by_start` 不分轨道）。

## Tasks

- [x] 字级证据（`cue_word_alignment.py`）：抽出证据读取；有文字改动回执时只用 FireRed 实测字；同一行重复/拉长 token 不再整条放弃；完全匹配之外加字符对齐（替换段整体不可切、新增文字与两侧合并、原样少于一半判缺失）；独立字幕改字后对自身实测字重新对齐；回执为空时按记录的时钟偏移从证据重算。
- [x] 回执时钟（`studio_caption_timeline.py`、`caption_source_receipts.py`）：`evidence_clock_offset_ms` 在冻结/识别结果建立时记录，移动、波纹、切分、合并维护；打开工程时 `recover_caption_words` 为旧回执补字（`studio_project_controller.py`）。
- [x] `studio_timing.describe_split`：返回分界前后字、已开始发音的字、实测边界、缺对齐原因；切点前无字/后无新字返回 `SplitBlocked`。
- [x] 切分提交（`studio_cue_controller.split_at`）：与预览比较，不一致拒绝；拆分回执保留父对齐来源（`caption_replacement_receipts`）。
- [x] 时间轴（`studio_timeline.py` + 新 `timeline_razor.py`）：悬停预览、局部重绘、字幕块内两段与实测字条、细切线、时间尺切点标签、表头格状态、吸附字界（“吸附”开关/Alt）、只在本轨换目标、锁定轨不切、Esc 取消（经页面 Esc 路由 `cancel_selection_gesture`）。
- [x] 测试：改写 5 项旧断言（契约变更），新增 `tests/test_razor_word_split.py` 15 项与时间轴交互 5 项；真实窗口脚本 `scripts/verify_razor_split_headed.py` + 进程内场景 `twobyteasr/razor_split_audit.py`。
- [x] 相关测试文件改前改后逐项比较：119 个文件，无新增失败（65 项既有失败两边相同）。
- [x] 打包候选与原日常入口实际窗口检查、换入（暂存根目录构建，排除另一任务的半成品）。
- [x] 文档：PROJECT_STATE / RECENT_CHANGES / TASKS / KNOWN_ISSUES / architecture studio / ADR 0101。

## Decisions

- 替换过的字（同音字、词库改写）沿用原发音的整体时间，不在内部切开，也不按比例细分；只有它的外侧边界可用作切点。
- 删除型改动（去语气词、去口吃重复）不影响其余字的实测时间，视为精确字级。
- 缺少字级对齐时仍允许切分（不阻断编辑），但预览与提交消息都明确写“缺少字级对齐”，文字分界标为估算；不再叫“按字词分配”。
- 媒体切点（鼠标位置/吸附结果）与字幕文字分界（实测字边界）分开显示；已开始发音的字归前段。

## 第二轮（同日深夜，用户反馈）

反馈：预览大字跟着切线左右分开，鼠标越往左前段越看不清，要求居中、按字分割；所有字幕块文字从左排，要改；合并工具也去掉大卡片重做；改完直接在日常入口测试。另说明 FireRed 与实际字幕基本相同。

- [x] 剃刀大字：整句居中（`timeline_razor.paint_split_text` / `split_text_layout`），分界标记在字间移动；过长时省略远离分界的两端，分界旁的字保留。
- [x] 时间轴字幕块与翻译块文字居中（`studio_timeline` 静态绘制）。
- [x] 合并工具：新 `timeline_merge.py`，动态层；删除 `_paint_tool_card` 等卡片代码与其测试；旧 `scripts/verify_razor_merge_headed.py` 标为已取代。
- [x] 合并相邻规则 `studio_timing.merge_neighbor_allowed`：跳过与锚点时间重叠的其他说话人；时间轴拖动与 Shift+Q/W 共用（保留现有“与下一条合并”可跨不重叠说话人的约定）。
- [x] 测试：时间轴交互新增 3 项（合并预览状态、邻居规则、分界居中排版）；真实窗口场景加 9 项（大字居中像素、合并锚定/拖动/波形/结果/撤销/悬停配对/Esc），源码 32 项通过（`tmp/razor-split/headed2-source-2`）。
- [x] 27 个最相关测试文件与上一轮比较无新增失败；相关 119 个文件整轮复跑与上一轮逐项比较：无新增失败，65 项既有失败相同（`releases/local-razor-word-split-20261010/evidence/round2/tests-round2-vs-round1.txt`）。
- [x] 与 AI 词库校对页改动合并打包（校对页工作阶段打包 `build/proofread-merge-r3` 并换入；r1/r2 因其 `quick_start.py` 退出问题重打）。r1、r2、r3 候选各跑 32 项通过；换入后原根入口 `2ByteASR.exe` 32 项通过，启动器与 GUI 退出 0（`evidence/round2/root-entry-result.json`、`root-entry-bridge.json`）。日常 EXE SHA256 `092D8411…CC68B540`，构建 2026-10-10T14:32:40Z，源码指纹 `0c8d8f2c…`；上一版（剃刀第一轮日常版）保存在 `releases/local-proofread-open-search-20261010/previous-daily/`。

## Blockers

- Studio 内没有可按段调用的声学对齐流程（只有整段识别），本轮不新增；仍缺对齐的段落只显示真实状态。
- 未验：实体鼠标在真实桌面操作、英日界面、多屏/其他系统缩放（受控 175% 与小窗离线截图已看）；合并工具卡片未改。

## Progress

- 2026-10-10 晚：复现（离线 Studio 窗口与用户截图一致），定位上面 1–6。
- 同晚：新匹配器在用户工程只读副本上：“洛克”64 条中 63 条有实测字词（旧 49；剩“了一龙”，FireRed 听成“切到一楼两”）；autosave 里已被估算切开的两段经恢复也拿回字词；“未命名工程 8”193 条 81→169（剩 24 条为文字与 FireRed 实际不同或数字格式化）。
- 同晚：离线测量（64 条工程，1600×1000）：悬停每次移动处理+重画中位 2.5 ms；旧拖动预览每次重建整个时间轴缓存中位 9.9 ms。
- 同晚：源码真实窗口（私有桌面、隔离设置、工程副本，`tmp/razor-split/headed-source-5`）22 项通过：每 45 ms 一步扫过整句共 77 次移动，文字分界只在实测字开始处变化；4 个位置波形区逐像素对比，除切线 ±3 px 外 0 像素变化（切线本身 162–174 像素）；点击结果等于悬停预览；第二次切分；Esc 取消；两次撤销/重做；保存重开；解锁 V1 后波纹删除 500 ms，预览用移后的字时间；改字（“的”→“那个”）重新对齐为整体替换段；改成无关文字显示缺少对齐。移动处理中位 0.6 ms、重画中位 3.4 ms（175% 缩放、3840×2090）。
- 同晚：相关 119 个测试文件逐文件运行，与改动前副本（`tmp/razor-split/baseline-src`，我的文件取改前版本）逐项比较失败名单：无新增失败，65 项既有失败两边相同；`test_p8c_r5_closure` 两边都超时、`test_first_media_plan_hex_round`/`test_studio_ui` 两边都在退出时崩溃（既有）。
- 同晚：打包。第一个候选 `build/razor-r1` 打包时另一工作阶段正在改 `glossary_proofread.py`/`recognition_result.py`/`ui.py`，不换入。第二个候选 `build/razor-r2` 用暂存根目录：共享工作区副本，那三个文件和 `i18n.py` 取当前日常 r7 版本；逐文件比对打包后与 r7 只差本轮 14 个模块，冻结模块来自暂存根。候选 22 项通过；换入 `dist/2ByteASR`（r7 保存在 `releases/local-razor-word-split-20261010/previous-daily`），原根入口 `2ByteASR.exe` 再跑 22 项通过，启动器与 GUI 退出 0。已通知另一工作阶段。
- 同晚：真实验证例子（日常 EXE，`evidence/root-entry-operations.jsonl`）：工程“洛克！看月下决斗！_1”第 2 条，FireRed 字时间 主4060 播4260 投4660 的4940 是5180 对5513 面6060 的6260–6593 没6593 挡6940 眼7100 睛7220 的7300 哥7420 哥7500–7620（ms，证据时间 = 工程时间，偏移 0，无帧量化——切点按整数毫秒，文字分界取实测开始时间）。鼠标在 6448 ms：“的”（6260–6593）正在发音，归前段 → 预览“主播投的是对面的｜没挡眼睛的哥哥”，点击后两条字幕 4067–6448“主播投的是对面的”、6448–7617“没挡眼睛的哥哥”，后段首字回执 6593。比例估算会给“主播投的是对面的没挡｜眼睛的哥哥”。
