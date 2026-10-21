# 2026-09-30 首次公开发行实际内容审计

## Goal
基于实际候选 Setup、安装树、源码及本地 Git 对象，交付脱敏报告、机器可读组件清单、许可整理交接及可复跑只读脚本。分别评价源码公开与二进制分发。

## Non-goals
不改 UI/运行逻辑/README/根 LICENSE，不替换依赖、不重打包、不发布或推送、不改可见性、不重写历史、不删除旧包或用户数据。已可用 Setup 为基线，不重做全量功能验收。

## Acceptance criteria
- 候选身份含路径、字节数、SHA256、包内版本与构建来源；无法证明的对应关系明确记录。
- 扫描覆盖源码/资源、本地可见 refs 历史、构建输入、冻结归档、安装树与嵌套归档；排除/失败范围明确。
- 组件按 A/B/C/D/E 区分，准确版本证据与许可证据分开，列集成方式、义务、目标兼容性和待查事项。
- 报告不含原始秘密，不外发项目/日志/凭据；交接指向具体版本原文及最小修正路径。
- JSON 可解析且字段校验通过；只读脚本在样本及实际树运行；候选包前后哈希一致。

## Current state
入口 feature/subtitle-studio / 3623f6f39ed2e8e8de3bd6bfd3b7a455a40f0b15；大量既存未提交改动保留。至少两个 test.2 Setup。品牌候选与后来的 daily EXE 不同；不能以版本号或 HEAD 声称对应。根 LICENSE 当前 Apache-2.0。

## Tasks
- [x] M1：固定候选与安装/源码证据链，记录仓库基线
- [x] M2：实际文件/冻结/历史敏感信息审计与发行组件提取
- [x] M3：对应版本上游许可核查、组合兼容性及材料覆盖
- [x] M4：报告/JSON/交接、校验及内部状态更新

## Verification strategy
静态只读枚举、SHA256、Git blob 扫描、归档读取及本地二进制 version/buildconf 探针。临时文件仅 tmp/public-distribution-audit-20260930。优先复用既有安装树并核对候选；如需新安装，仅隔离审计目录及既有 AUDIT 参数。不开产品真实用户配置，不调用付费推理。

## Findings
- 发行文档已注明 GPL-enabled FFmpeg、Remotion 自定义许可和公开分发门未关闭，须用实际二进制/原文复核。
- installer/2ByteASR-frozen.iss 的 LicenseFile 指向根 LICENSE；未来许可文件需同时核对 stage/spec/installer。

## Decisions
- 报告按用户明确要求存 docs/reports/archive/，不进入 README；审计本身不代表许可问题已修复。
- 保留原工作区及 index，里程碑提交仅包含本次新增文件或本次文档增量。

## Blockers
审计交付无执行阻塞。R01–R09发行许可/来源/公开范围问题仍开放；完成本计划只表示本轮审计完成，不表示源码或安装包获准公开。

## Progress
- 已检查项目入口、状态、发行相关计划、实际构建配置和候选目录。
- M1：品牌 Setup SHA256=0d2796a1a2e1de154aa8be02ec1a7b907a2f69386c9660dc81fe0a744c88878c；993146272字节。安装树16578载荷逐SHA一致，仅额外卸载器2文件。14831构建输入原快照逐SHA一致；当前有home_studio_entry.py/product_brand_audit.py/ui.py三处差异。metadata记录3623f6f+dirty，不存在已证明对应的干净commit。
- M2：5633源码/资源、18176本地Git对象、16578载荷文件、84压缩归档/41732成员、2323冻结目录项已取证；构建树和3个大型Git blob已补扫。未对密钥做网络有效性测试。另用官方SHA核验的临时InnoUnp直接解包Setup，16578项载荷逐SHA一致，额外6安装器文件已扫描，原包保留。未确认有效作者秘密，但历史媒体语义与远端旧附件仍未全部核验。
- M3发现：PyAV官方wheel与25个av.libs二进制匹配；FFmpeg8.1.1报告LGPLv3，却动态链接x264/x265，上游8.1.1-2补丁移除了GPL配置检查。QtDataVisualization/VirtualKeyboard为GPLv3或商业许可，实际包存在。FireRed有5处实质修改。模型许可字段与固定卡片存在差异，不以锁文件声明代替授权。
- M3：核对16个模型固定revision、257份实际npm清单、80个离线wheel及对应哈希；实际字体/资产、定制渲染许可与现有材料分列。未闭合的编解码/Chromium传递许可、源码取得、商业或素材授权明确标为待查。
- M4：[脱敏报告](../../reports/archive/2026-09-30-public-distribution-audit/REPORT.md)、[604条机器清单](../../reports/archive/2026-09-30-public-distribution-audit/components.json)、[许可整理交接](../../reports/archive/2026-09-30-public-distribution-audit/LICENSE_HANDOFF.md)及关键原文/扫描证据已归档。JSON解析/字段/ID及链接通过；扫描器通过合成凭据脱敏、嵌套归档、流边界及输出防覆盖检查。Setup原件前后哈希核对，原HEAD/index保留。不重跑业务UI/识别/导出，不制造新包已验收的结论。
- 提交采用独立临时index和本地`codex/public-distribution-audit-20260930`分支；M1为3d919a224671538e18ae3e036f67229a1d0af304，当前开发分支与既有工作区不切换、不回滚、不推送。

## Acceptance review
- 身份、实际解包/安装树与源码快照链：完成；干净commit和可复现构建明确尚未建立。
- 敏感信息/归档/历史扫描：完成本轮列明范围，未验证凭据有效性；全部媒体、隐藏远端对象、旧附件另列未知。
- A/B/C/D/E清单及版本/许可原文：完成分层记录，普通机器识别项没有误标已核实。
- 兼容性、缺材料、源码与二进制分别结论：完成；开放项交接后续，不替代权利人/法律判断。
- 工具/交付校验和文档同步：完成；不改根LICENSE/README或运行逻辑。
