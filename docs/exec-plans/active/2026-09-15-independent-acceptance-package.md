# 独立验收包与 tmp 清理

## Goal
按用户最新指令生成当前源码的独立完整验收包，并清理tmp中可明确重建且无占用的文件。

## Non-goals
不提升默认包，不改生产功能/测试，不push，不触碰用户README修改、用户数据/配置、旧37环境、唯一原稿/视频/验收基线及原始失败记录。

## Acceptance criteria
- [ ] 独立完整onedir构建成功，记录HEAD/SourceSHA/EXE SHA及文件清单。
- [ ] Build Truth零差异，冻结进程启动、P0正常UI缓存重放及保存新进程重开通过。
- [ ] 已知短cue/重叠/严格播放/AI三稿限制随包说明，不声称通过此前失败门。
- [ ] tmp起止同口径计量，删除前核对绝对边界/所有权或生成缓存性质/占用/重解析点，逐项记账。
- [ ] 更新状态和打包文档，分块提交，默认包/用户修改保持。

## Current state
入口HEAD 6a9e072748b4ac36e698a2878cdce92c375a687c，SourceSHA f4207a1c16a207df89bf1efbad670ca75da2c3f3dbfc1752a82bb64ee755c58a（597输入），刚完成同版本314文件2753通过。用户明确追加要求构建独立验收包，允许交付带已知限制的人工验收构建；此前功能门不因此改判通过。

## Tasks
1. 版本/存储起始审计，准备隔离build/work/cache和已有合成缓存。
2. 复用.venv-main及现有spec构建独立完整目录，运行包内验收。
3. 保留输出与必要证据，清理可重建tmp，结束审计和交接。

## Verification strategy
生产源码不变，复用刚完成2753项完整回归；补冻结Build Truth、进程内离线自检、正常UI保存/重开，不把缓存验收称为新增模型调用。性能已知失败保留。

## Decisions
直接以现有PyInstaller spec指定独立dist/work/cache；不运行会覆盖默认目录的build_desktop_exe.ps1 -Clean。旧37环境的禁删约束继续有效。新请求授权清理tmp中的明确生成缓存，但保留数据/基线/原始失败和备份。

## Findings
默认完整包仍8cd1730，仅回归脚本与最终源码不同；新包必须重新构建并零差异验证，不能复制旧EXE冒充。

## Progress
已核对入口HEAD及用户README修改，开始版本与存储取证。

## Blockers
无阻止生成独立验收包的外部阻塞；已知功能验收限制继续保留在CLI原活动计划。
