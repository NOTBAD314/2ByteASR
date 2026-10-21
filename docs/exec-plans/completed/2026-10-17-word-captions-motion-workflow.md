# 逐词字幕、卡拉 OK 与动效套用流程

## Goal
2026-10-17：用户反馈工作台动效只在示例上有效、不能方便地批量套用，Motion Library 打不开；要求加入按字级时间显示的逐词字幕与卡拉 OK，并授权自主重设计。把选择效果、确定范围、预览真实字幕、套用、撤销与导出连成可用流程。

## Non-goals
不改识别结果、工程版本或设置格式；不触碰用户数据、现日常安装或公开发布；不重做 AI 主题生成、播放引擎或整个工作台。

## Acceptance criteria
- [x] 中文按字/时间单元、英文按词同步；提供整句、逐词出现、卡拉 OK 显示，使用已有时间证据；缺时间时明确说明处理方式。
- [x] 动效库能打开；清楚展示真实用途；选择、预览与套用动作明确，无静默失败。
- [x] 当前/多选/同说话人/全部范围正确；动效操作只改变动效，保留文字、时间、字体、颜色、位置与其他字幕；撤销/重做、保存/重开有效。
- [x] 实时预览与实际导出在起始/中段/结束符合选择；短句、标点、英文、缺字级时间、改过文字与剪切后字幕有检查。
- [x] 真实窗口验证入口、范围、状态与小屏布局；本人查看截图与渲染帧。
- [x] 相关测试通过或严格区分既有失败；更新现状、近期变化、架构、目录；分块提交本轮改动。

## Current state
共享工作区位于 feature/subtitle-studio，有约 2000 个既有变更（含模块搬移），本轮不回滚、不整体暂存。现日常为 daily-20261017-home-c，源码与发布载荷不相同。

本轮实现和源码验收已完成，文档与独立分支保存本轮范围；不替换日常程序。

## Tasks
1. 核对用户反馈、现代码、成熟产品官方操作方式，留下本轮修改前基线。
2. 实现可复用的语音时间单元与逐词显示，在预览/输出共用。
3. 整理动效面板、库和范围套用事务，修复所有权与反馈。
4. 单测、真实窗口、实际输出验证，修订文档并提交。

## Verification strategy
测试与媒体全部使用 tmp/word-motion-20261017 内的合成工程和隔离数据。Qt 测试逐文件 offscreen；真实窗口在隔离环境运行；查看不同时间实际帧，并检查保存重开与撤销。发布/替换日常不属于本轮。

## Findings
- 动效库按钮实际调用 WebThemeBrowserDialog；StudioStyleController 中调用 self.window()，控制器不是 QWidget，需复现该异常。
- 现有 karaoke_highlight 与 typewriter 片段不能视作完整的逐词功能；待核对时钟、范围和各渲染器。
- agent-reach Exa 未配置；通用 web 工具返回 404，使用已安装的搜索连接器读取官方资料。

## Decisions
- 将语音同步显示与整句入退场分开；动效批量操作不复制当前字幕的其他外观。
- 参考 Premiere 的明确作用范围与样式复用、Resolve 的词级高亮模板；使用现有 Qt 和渲染栈。

## Blockers
暂无。

## Progress
- 2026-10-17：建立计划，完成入口与代码路径初查；实施和验收尚未开始。
- 2026-10-17（核心里程碑）：字词时间计划、三种显示模式、不可变效果配置与范围事务、新面板草稿/明确应用、预设库入口及确认选择已实现。新核心测试 8 项、新 UI 测试 2 项通过；TypeScript 编译通过。相关 effect DSL 8、scene 10、motion 4+5、布局 5、套件布局 8 项通过。旧样式面板文件 4 项断言通过后原生崩溃，待改前基线对照。尚未完成实际窗口与输出验收。
- 现有预览根因：CaptionScene 只读 recipe motion，不消费 cue.effect_id；原动效面板修改的是后者。新快照桥接这两路；修改范围使用内容摘要生成独立 effect ID，避免共用内置 ID 影响范围外字幕。
- 源码里程碑使用独立 Git 索引与本地 codex/word-captions-motion-20261017 分支保留，当前共享工作区分支及用户暂存区不变。该分支的父提交只保存本轮涉及文件的改前内容，供准确比较；源码运行验证仍在共享工作区进行。
- 2026-10-17（运行与输出里程碑）：修正预设库卡片上旧示例残影、预览文字裁切；浅色主题的字幕预览用中性视频底色。修正 TrustedSubtitle 在 640px 输出仍用 1920px 字号导致的大字竖排；词语完整行占位，逐词显示不居中跳动。补上片段导出词序、冻存 ASS、切分后的声学区间、保存的自定义编排覆盖旧原生动效，以及普通外观编辑保持各条效果的检查。
- 2026-10-17（收尾）：状态、近期变化、架构、验证说明与 ADR 0128 已更新，文档目录 build/check 通过（1287 份，0 错误）。最末预览底色的真实窗口证据在 `headed-final-stage/`，11/11 通过、正常退出，已查看库截图。独立分支保留改前基线和两块实现提交；共享分支与原暂存区保持原样。

## Verification results

- 新测试：`test_word_motion_workflow.py` 13 项，`test_motion_workflow_ui.py` 4 项通过。涉及非等距中英/标点、短句、缺失与改字、切分、片段、冻结快照、四种范围、外观保持、自定义存取、撤销与保存。
- 相关回归：effect_dsl 8、caption_scene 10、p8b_applied_motion 4、p9b_motion_semantics 5、subtitle_layout_controls 5、package_layout 8、advanced_renderer 5、studio_state_freeze_sharing 2、p9a_r3_stability_motion 17，通过；共 81 项（含新测试）。TypeScript `tsc --noEmit` 通过。
- 已有问题单列：`test_round27_style_panel_rework.py` 4 项断言通过后，进程以 `3221226505 / 0xC0000409` 退出；将本轮 13 个已修改文件替换为保存的改前内容，通过 import finder 在同一环境对照，仍是 4 项通过后同样退出。没有把它计入通过数。原始日志在 `tmp/word-motion-20261017/final-checks/`。
- 真实窗口：`scripts/verify_word_motion_headed.py` 在独立数据与私有 Windows 桌面，正常打开工程、选择/应用/撤销/重做、打开库、保存重开和播放，11 项通过且正常关闭。葡萄主题 `headed-r3`；奶油主题 `headed-final`；1500×900 与 1100×720 逻辑窗口，实际系统缩放 175%。本人查看实际 PrintWindow 截图与多时刻字幕覆盖图。
- 生产导出：`headed-r3/word-motion.mp4`（15 秒、640×360、30fps、H.264），普通 ASS、Graph、TrustedSubtitle 渐变三条路线；查看 13 个首/中/尾时刻。`excerpt-mixed.mp4`（1.0–8.5 秒）与 `excerpt-gradient.mp4`（13.5–14.7 秒）接续已有词序。三组同一时刻字幕区逐像素平均差分别 0.129、0.000、0.205（0–255），符合仅编码差异；记录在 `excerpt-comparison.json`。无声合成视频与人为给定的非等距时间用于核对渲染，不冒充新录音识别/听审。
- 限制：源码验证，不是已发布或已换入日常；未跑 macOS/冻结 EXE/新录音人工听审。HTML 网页主题明确跳过、保留作者动画；旧版复杂动效可访问，未逐一核准美术效果。动态效果用 ASS 或压制视频，SRT 不携带动画。

## References
- [Premiere：套用样式](https://helpx.adobe.com/ca/premiere/desktop/add-text-images/stylize-text/apply-linked-and-track-styles.html)
- [DaVinci Resolve 20 新功能：Animated subtitles](https://documents.blackmagicdesign.com/SupportNotes/DaVinci_Resolve_20_New_Features_Guide.pdf)
- [CapCut：字幕样式](https://www.capcut.com/resource/types-of-captions)
