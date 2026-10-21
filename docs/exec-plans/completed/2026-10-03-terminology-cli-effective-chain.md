# 2026-10-03 术语实际生效与 CLI 诊断

## Goal
打通规范词持久化、稳定词库绑定、任务快照、本地确定性纠错、已有工程预览应用和真实 CLI 诊断。

## Non-goals
不更换 ASR 主流程，不改远端或 Release，不修改真实用户工程/词库/登录/模型缓存，不覆盖已有未提交内容。

## Acceptance criteria
用户要求 A–H：新库即时首页可选、多库/改名/恢复；BerLIN/S0PP 原样和 case-only edit；中文相邻英文 ID 安全替换和确认别名；冲突/未启用/幂等反例；离线生效；Studio 可预览/取消个别/一次撤销、工程及版本围栏、保存导出/时间保护；真实结构 426 终态与动态最低版本；统一 CLI 路径和有效 AI 配置。

## Current state
原工作区大量用户未提交修改，已保存 1743 文件 SHA 基线到隔离工作区 source-before.json。修复先在当前源码镜像完成，回写须逐文件验证原内容仍等于基线并备份。

## Tasks
- [x] 先补失败回归，沿生产入口定位。
- [x] 规范词/稳定 ID/通知与首页共享本批状态。
- [x] 本地术语解析器、任务内容快照和生产阶段接入。
- [x] Studio 预览/选择/撤销、时戳映射与过期结果拒绝。
- [x] CLI 错误、状态、实际路径及用户确认更新。
- [x] 定向测试、实际 GUI/生产路径、当前 EXE 身份和本地验证构建。
- [x] 文档与本地交付、准确未验范围。

## Findings
- 首页 ui.MainWindow._build_settings 的 game_box 仅内置/历史，未使用词库目录。
- ui.MainWindow._resolve_glossary_binding 每次 content/toggle 信号把 enabled_glossary_ids 覆盖为单内容集合；会覆盖既有多库启用。
- subtitle_core.add_learned_mapping 对规范词使用 content_only，Latin 大小写在存储前丢失。
- CLI 模型枚举成功被当成 authenticated/READY；失败后旧账号成功文案残留，嵌套 426 未分类。

## Decisions
在相关模块增量修改；稳定旧键作为词库 ID，显示名分离，歧义不猜；对原数据只读，不恢复无证据的大小写。源码镜像与原用户工作区隔离，用户修改保持。

## Blockers
无实施阻塞。真实 Grok 已证实 426；升级由用户在产品中确认执行，升级后成功仍未验证。

## Progress
完成项目入口、当前状态、活计划与相关架构/验证规则读取；并行实施 storage/UI、runtime、CLI，主代理负责首页与 Studio。

## Final verification

当前任务（2026-10-03，术语实际生效与 CLI 诊断）：已将当前脏工作区的相关增量逐 SHA 备份并回写，日常 dist/2ByteASR 已提升为 0.5.0/local-terminology-cli-fix-20261003。词库创建/改名通知、稳定 ID、多库与保存开关恢复贯通；规范词大小写/0 原样，确认别名本地执行，任务固定 ID/修订/内容。Studio「批量替换→应用术语库」逐项预览、一次撤销、过期工程/文本拒绝，派生词戳不升级为声学精确时间。Grok 实际路径 C:/Users/12/.grok/bin/grok.exe、版本 1.0.5，真实最小请求收到 426，当次服务端要求至少 1.0.13（应用按响应动态解析最低版本），2.797 秒终止/0 重试；未升级或改登录。安装/凭据依据/真实请求状态分列，更新需用户确认目标且与业务/探测互斥。AI saved/draft/task 使用生产角色快照解析。

源码、冻结候选和日常根启动器分别 69/69/69 项实际 GUI 检查，每个另有新进程恢复 5 项、正常退出；覆盖生成媒体的实际预览、保存重开、TXT/SRT/ASS/JSON 合并与分轨输出。178 项扩展相关回归通过，1 项既有分批断句缓存测试在未改原源码同样失败，不宣称全套通过。未做新整段 ASR 推理或升级后 Grok 成功测试。Build Truth 986 输入、原文件和编译模块零差异；EXE SHA 41b2b4893e0575ba6da1f7ff581145524b6b22f4e132dc400ad1c0446029b58b，SourceSHA a5f3e52796e819243260dc8edf38530d6a81a18874d0e43fae4d827aa01cab9e。完整旧日常包在 releases/local-terminology-cli-fix-20261003/previous-daily/2ByteASR；用户词库/工程/登录/模型原数据保持，未远端发布。交付在 C:/Users/12/Documents/Codex/2026-10-03/new-chat/outputs/2ByteASR-修复交付；见本计划。

178 passed / 1 known baseline failure，原源码反事实回执已保留。源码及日常旧载荷完整备份；不提交已有脏工作区、不上传、不发布。
