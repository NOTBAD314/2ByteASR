# 2026-09-29 当前满意版本的 Windows 安装发布准备

## Goal
冻结当前实际工作区（含既有未提交生产修改），沿用 PyInstaller + Inno Setup，交付可追溯的 Windows x64 测试版安装包、校验和及中文发布/安装/验收材料；仅在渠道和授权明确时发布并核对下载字节。

## Non-goals
不扩展功能、不重新设计 UI、不升级 1.0、不覆盖日常 EXE/原 dist/启动器，不修改正式配置、工程、模型缓存或全局工具/代理/显示。可选 GIMP 不打包。旧 active 功能计划不在本轮继续实施。

## Acceptance criteria
- 当前文件快照、脏工作区清单、日常入口身份和保护哈希落盘；构建输入可重放。
- 独立 staging/work/output/install；版本沿用 0.2.6-test.N；程序 PE/metadata/Setup 一致。
- 安装位置可选、快捷方式/卸载/升级成立，普通权限启动，用户数据保留。
- 实际 staging、安装器解出内容和安装目录通过用户数据/密钥/个人路径检查；默认前后缀空，不嵌入个人模型。
- Qt/字体/FFmpeg/mpv/Node/Chromium/模板/私有环境脚本及现有离线 wheels 随包，第三方许可范围明确。
- 最终安装器安装后的进程验证身份、媒体/工程/编辑/多片段/字幕与视频导出，失败不覆盖成功输出。
- 可用干净 VM 上无预装 Python/Git/uv 冷启动、至少 SenseVoice 冷准备/短语音识别、重启/升级/卸载；无条件实测项明确未验。
- MOSS 多人短素材仅在合适硬件实测；所有模型入口逐项检查，实际运行范围逐项记录。
- 独立 release 目录提供安装包、SHA256、中文说明、首次使用指南、构建验收报告和可复用命令。
- 下载渠道/权限明确才上传；校验实际下载文件与最终交付一致。

## Current state
入口 HEAD c1569b6 / feature/subtitle-studio，存在大量既有脏修改。根启动器指向 dist/2ByteASR；日常源指纹 4410a390…7629de、EXE 0dc701ba…34e54f0 待本轮核验。旧版本 0.2.6-test.1；现存 Setup 落后于日常。已有私有 uv/Python 引导与80个 wheels 清单，不能回退旧源码式安装器。

## Tasks
- [x] T1 工作区/日常入口保护、源码快照、工具与发布渠道盘点
- [x] T2 最小发布阻断修正、干净发行配置与许可清单、独立冻结构建（公开再分发材料缺口另列）
- [x] T3 最终 Setup 构建、内容卫生与构建身份核对
- [x] T4 完成现有条件下安装版宿主隔离验收及逐模型状态；干净VM按用户确认明确NOT VERIFIED
- [x] T5 发布材料、最终文件校验、保护哈希复核
- [ ] T6 已授权渠道发布/真实下载核验，或集中列出缺少的发布授权

## Verification strategy
逐文件 offscreen 自动测试与真实 Windows 私有桌面/VM 进程内验收分列；测试都用新 tmp 根和配置。宿主 PATH 限制不冒充干净电脑。旧包结果只作历史，不移植为本包通过。生产代码变更后重新构建并验收新包。

## Findings
- build_desktop_exe.ps1 默认输出日常 dist 且 -Clean 删除旧输出，本轮不能直接调用默认参数。
- build_frozen_setup.ps1 接收独立 PayloadDir/ReleaseDir，现成 frozen ISS 使用最低权限并保留用户数据。
- RELEASING/CI 仍描述旧源码式安装流程，不能据此触发旧构建覆盖新产物。
- 上轮 VM 依赖一次性凭据且不存储；本轮先只读确认可访问性，不接管桌面或修改显示。

## Decisions
新安装包暂定 0.2.6-test.2；构建标识另带日期与源码摘要。保留历史 open 计划与失败边界，不做治理扩张。发布前第三方再分发证据和敏感扫描均以实际载荷为准。

## Blockers
用户确认暂不能提供 VM 访问，本轮明确 NOT VERIFIED，不启动/接管 VM。公开渠道尚待最后确认；未发现签名证书；GPL 对应源码材料及 Remotion 分发范围未关闭。继续完成本地安装包与已具备条件的验证。

## Progress
- 已核对当前最新日常记录、版本文件、冻结 spec/Setup 脚本、离线 wheels 与私有运行库引导架构；开始保护性快照与发行输入审计。

- T1：已保存 1730 文件/110.57MB 入口快照及完整 git diff/status，日常两入口/实际 EXE/metadata/配置哈希落盘。实际入口脏状态252条；不提交/丢弃旧修改。
- T2：新增 build_release.py 和 check_release_payload.py；版本0.2.6-test.2，保留80 wheels/442,656,087 bytes，不含模型。移除4个随包示例/验收脚本的个人路径；没有改产品功能。快照r1用于发现遗漏，最终r2为912源码输入/14,826资源/1,561,787,106 bytes，SourceSHA 15f4ac760bc2cdbf4943302f4d568708367b1641064ba689b23046fdf55809d8，PyInstaller构建中。
- 宿主实测 Windows10 Pro22H2 build19045、Ryzen7950X/63.1GiB/RTX5070Ti16GB、普通权限。ISS最低版本设19045；此安装器修改独立于已冻结应用源码，最终ISS另存证据，不用旧Setup。
- GitHub NOTBAD314/2ByteASR为PRIVATE且当前权限ADMIN；有旧v0.1.5 Release。不改可见性。未发现签名证书。
- 只读找到G盘一台有效Windows11 VM，目前停止；缺来宾访问方式，已异步询问，继续本地工作。
- 第三方：已补Node官方完整LICENSE、GPLv3文本、mpv版权说明，冻结环境Python许可证自动收集。具体GPL工具对应源码/构建材料及Remotion分发范围尚未关闭，当前不能宣称公开再分发就绪。
- 首轮定向测试74 PASS/1旧结构断言FAIL，另1误写测试文件名收集失败；构建脚本在该轮期间修改，所以不认作最终源码不变的一轮。最终定向用例另行执行。旧发布源卫生2项仍存在（诊断合成WAV及不入包audit历史路径），实际载荷另做独立扫描。

- r2冻结/Setup/安装验证：EXE aae03c71…76f6f，Setup e95942a1…1d58c；912输入/901原文件/476编译模块Build Truth零差异；实际Setup安装exit0，16,573载荷文件逐SHA一致，中文/空格安装路径；55字幕编辑/导出、重启10、多片段37门通过，子程序cwd安装目录/系统PATH。
- 实际载荷敏感扫描仅命中dotenv17.3.1两个官方README的78字符省略号PEM示例；官方npm tarball SHA512与锁一致、两文件逐SHA完全相同，不是个人密钥。完整扫描与判读单独保留，不删除原命中记录。
- **新实证发布阻断**：r2启动在安装根生成2byteasr-startup.log和reports/startup-trace.jsonl。仅修改quick_start/startup_trace，将冻结GUI及安装包外部worker追踪写入user_data_root/logs；冻结启动失败不再指向未随包旧setup_2byteasr.bat。4条路径测试及4条BuildIdentity测试通过，r3重新快照/构建中；r2测试不能代替最终r3通过。
- agy未登录，按技能回退当前助手本地读图；无外部视觉通过结论。
- MOSS回归准备了OpenSLR官方LibriSpeech两名真人说话人6930/1320，A-B-A-B拼接20.78秒，来源/原文件哈希/已知身份区间保存在本轮QA。只验短样本身份保持，不推断自然多人对话准确率；音频不入安装包。
- r3重新构建后，实际Setup安装16573文件与载荷逐SHA一致；55+10字幕、37多素材、29+20 MP3/配置保存重开通过；2秒H264/AAC字幕成片60帧完整解码。启动日志均在隔离用户数据，不再写安装根。旧test.1覆盖升级及实际卸载exit0，6类测试用户文件逐SHA保留。
- **第二个实证阻断**：r3在中文/空格路径的全空模型环境，GUI成功下载校验uv0.11.7、Python3.10.19及离线CPU torch，但uv的`--constraint`参数即使以单一正确OS参数传递仍按空格拆分，依赖安装21秒失败；界面正确归因“依赖安装失败”。原始日志保留。实际uv离线dry-run证明相对于固定managed cwd的role/signature约束路径成功且读取相同约束。只将两处约束参数改为该相对路径，r4重新冻结/构建/安装/验收；不修改依赖锁、模型策略或功能。
- r4：仓库外实际Setup安装与16573载荷文件逐SHA一致，源码912/原文件901/编译476零差异；108定向自动用例通过，宿主真实GUI 55/10/37/29/20通过。SenseVoice全空环境工具/解释器/依赖/模型权重均成功，但加载失败；正确显示model_loading，不冒报下载失败。
- **第三个实证阻断**：SentencePiece Windows wheel的原生文件打开对中文路径报NOT_FOUND，377341字节tokenizer实际存在且模型校验PASS。只在隔离FunASR worker中通过Python Unicode文件IO读入原始protobuf再交给原生解析器，不修改第三方安装文件或权重。真实中文空格目录Tokenizer训练/加载、缺文件保留错误共2测试通过；用安装版刚准备的私有Python/同一已校验模型执行修正源码worker，短语音真实转写成功。仍需r5重新构建与安装后冷准备，不能以该源码探针或r4 GUI通过交付r5。
- r5最终载荷：912历史指纹输入/901原文件/476编译模块零差异，SourceSHA `b1a9ce5a…3b283d3`，EXE `79aa3ae3…3f10d13`。历史指纹未包含sensevoice_worker，因此额外核对根目录/workers两份worker均为`baecb1ec…cad96e`，完整14826输入manifest SHA `68cd3926…e3aab8`；不以与r4相同的历史指纹冒充同一构建。完整来源清单覆盖本轮修正。
- 一次Inno压缩执行会话中断，无sha256的部分文件改为`.incomplete`保留，未交付；同一r5载荷重新生成r5b完整Setup：993126546 bytes，SHA `9c64952be8f0540786c3919d82ac63a246ab08630f4e2dfa733366ba43c857b6`。仓库外新的中文空格目录实际安装exit0，16573文件逐SHA一致，仅两份卸载器元数据额外项。
- 最终r5：110定向自动测试PASS（旧源码卫生两项仍单列，非全仓库全绿）；实际GUI 55/10/37/29/20通过；同包2秒60帧H264/AAC成片完整解码，三份SRT回读；旧test.1→最终包覆盖升级、卸载均exit0，六类合成数据逐SHA保留。冷启动/日志根分离验证在最终包复做。
- 最终r5 SenseVoice CPU：全空用户/工具/环境/模型目录，系统PATH，87.125秒完成工具/依赖/权重/真实加载准备，随后5.97秒语音正式adapter转写PASS；新进程重开复用5秒及再次识别PASS。没有复制开发venv或原有模型缓存，无付费API。MOSS独立CUDA冷准备结果见下。
- 非阻断追溯债务：历史SourceSHA应后续补入SenseVoice worker；本轮完整快照manifest及补充worker哈希已覆盖，未扩张治理代码。测试隔离运行后安装树可见Python字节码/PowerShell模块分析缓存，未混入构建载荷；普通只读安装树完整模型流程仍属未验范围，不宣称所有运行缓存路径已实机覆盖。

- 最终MOSS：全空工具/双运行库/模型目录823.562秒准备MOSS、FireRedVAD、ECAPA，3个加载回执PASS。正式worker对两名LibriSpeech真人20.78秒A-B-A-B输出4段/2身份并保持返回身份；实际GUI识别保存18字幕（6/12）、2条轨及2份SRT，11项MOSS门PASS。旧综合脚本随后过时E手选优先断言失败，整脚本保留FAIL；当前E专项55+10通过，不顺手更改旧测试。首次独立MOSS控制器漏隔离模型根/ffprobe的结果作废，修正控制器后核对真实模型路径与时长重新通过，不把旧缓存当冷准备。
- T5最终交付目录`releases/0.2.6-test.2`只复制r5b完整Setup及明确的发布附件清单，不复制源码、日志、样本、模型或.incomplete。生成逐文件SHA256SUMS、机器可读manifest、中文发布/安装/构建验收/模型范围和复现命令；交付后重新核对安装器大小/哈希、附件卫生、7项受保护文件与入口1730文件无丢失。
- T6保留开放：现有GitHub仓库PRIVATE，不能把管理权限等同于公开授权；尚无上传或可验证远程下载。最后集中确认渠道与公开/私有范围。第三方具体对应源码材料/Remotion适用范围、未签名与用户已确认的VM未验均明列，不能宣称对外发布完成。


## 2026-10-02 首次公开准备边界（覆盖旧操作前置）

作者已授权原private main普通更新及0.5.0私有draft/prerelease准备，不再以Remotion/GSAP邮箱回复作为这些动作的前置；本轮不查询、催促或发送邮件。main已实际更新 f8053faf，草稿401637986已保存；26附件已全部上传，服务端SHA/大小全核验，最终状态见已归档新计划/回执。Windows修复与Mac首轮CPU流程结项，不新增CI/模型硬件测试、不恢复Docker/VM，不重做全面审计。GPL-3.0-only/原媒体链保留，未采用AAC实验或链接例外。旧未确认作者许可证/“Mac未生成”/“Windows无密钥未通过”不再作为当前事实。

具体完整附件仍缺的组合权利/准确CS按平台列在 releases/first-public-0.5.0-20261002/SATURDAY_CHECKLIST.zh-CN.md，不能用C或不等邮件关闭；独立C可先公开的内容范围与旧Git/refs/87Actions/31产物的远端对象操作授权分别判断。旧历史、tag/分支、Actions、可见性、Publish本轮不改。此计划原有真实源码/权利问题保持开放；首次公开准备的完成标准由2026-10-02-first-public-0.5.0承载，不把旧“等待邮件/邮箱”作为全局阻塞。
