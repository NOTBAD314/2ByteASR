# Windows 安装版模型准备与小屏实机验收

## Goal
从真实安装版工坊修复无开发工具的模型自举，冷下载并验证全部界面本地模型；修复小屏/DPI 窗口可操作性，交付独立 QA Setup 与逐项证据。

## Non-goals
不改宿主显示/代理/PATH/Python、安全策略、日常包、用户数据、默认 Provider；不调用收费 API，不推送，不清理既有修改。

## Acceptance criteria
- SenseVoice 首个安装版闭环不要求预装 uv/Git/Python，工具固定来源与校验，运行库在私有可写目录。
- 清单来自 MODELS/lock/worker；每项下载、依赖、加载、推理、重启复用及网络测量分项记录。
- 取消/中断/网络故障/损坏/重复/磁盘与权限失败保留证据，不能虚报完成。
- 设置/工坊/详情/进度与共用窗口在小屏可移动缩放关闭、固定底部按钮；真实 Windows 与模拟 DPI 分列。
- 独立重打包、安装后复测，记录构建/哈希/路径；宿主与干净 VM 分列 PASS/FAIL/BLOCKED/NOT VERIFIED。

## Current state
2026-09-27 18:52：基线安装版在系统目录 PATH 下实录复现缺 uv/git。新生产自举已完成私有 uv 0.11.7 / Python 3.10.19 / main 依赖和 SenseVoice 冷下载，正式 adapter 对合成音频返回真实英文文本；这仍为源码结果。r1 已独立安装，但验收驱动误点禁用修复按钮，未进入准备，保留 FAIL。正构建 r2 从安装版重测。大量既有修改的入场 patch/status 已保存。宿主有开发工具不能充当干净 VM。

## Tasks
- [x] 宿主隔离核对、旧安装版 SenseVoice 缺 uv/git 复现及机器记录；VM 另列阻塞。
- [ ] 复用现有私有自举，修复生产调用链及阶段/错误显示，SenseVoice 冷准备。
- [ ] 全模型生产入口闭环与恢复/速度记录。
- [ ] 共用窗口约束与响应式修复、实机点击验收。
- [ ] 重建独立 QA Setup、安装版全链复测、文档与分块提交。

## Verification strategy
生产工坊按钮和正式下载器/worker；独立 profile 的真实桌面与 frozen 审计；缺工具 PATH 仅为宿主隔离测试，不等同干净 VM。原始日志/机器可读结果放 tmp/installer-models-qa-20260927；交付汇总与构建证据另保留。

## Findings
- setup_model_backend.ps1 dot-source 开发 setup_environment.ps1，统一 Assert-Prerequisites uv/git/ffmpeg/ffprobe，写安装根 .venv-main。
- downloader 亦硬编码安装根 .venv-main；已有 Nemotron 私有 uv/Python 和 runtime registry 可复用。
- TWOBYTEASR_TEST_ROOT 已隔离文件与 QSettings，但 runtime registry 仍能回退到宿主 Desktop 开发环境，需封闭后再准备。
- Setup /AUDIT=1 有独立 AppId、无快捷方式；仍需核对旧审计注册、CloseApplications 和保存安装位置行为。
- 严格 PATH 的实测发现 Get-FileHash 自动加载失败；改为 .NET 流式 SHA256。PS5.1 中文脚本须保留 UTF8 BOM，加入语法检查。
- 设置等窗口原最小尺寸大于小视口，共用容器未限制父窗口可见区。已添加逻辑坐标约束/角落缩放控件/中间滚动。连续开关发现 i18n 使用 id(widget) 导致 Python 地址复用串文案，改为唯一 token 并销毁清理。

## Decisions
先以 SenseVoice 顺序冷准备作样本。日志区分真实网络与故障注入，速度统一 MiB/s（网络字节/下载阶段墙钟）。只修改 QA 文件。

## Progress
- 19:05 r2 安装版 SenseVoice：下载/依赖/正式 adapter 加载/推理全部 PASS；空 QA 根仅系统 PATH，私有 cu128 runtime，准备 113.235s，首次加载+推理 37.687s。证据 installed-r2-cold/sensevoice-cold-result.json（文本完整）。已启动其余 12 UI 本地项顺序冷准备；辅助 VAD/ECAPA 随 MOSS 纳入，共 15 资源。未测项不能汇总通过。
- r2 新 QA AppId ModelQA20260927，安装位置 tmp/installer-models-qa-20260927/r2-installed；Setup dist/installer-models-qa-20260927-r2/setup/2ByteASR-QA-Setup-0.2.6-test.1.exe，SHA256 a392d589487db6128b2cbe923066d72ed2a8eee1d301554f1c8a2b5fa03e21a5；源码指纹 7b6dfd457a1076cd36bb48acc6c3bee3e90eda3c10b53700cecf0e205943c867，构建前后相同。Setup helper 的单元素参数展开出现 ISCC 多脚本错误，改用完全明确的等价 ISCC 参数成功构建，后续修 helper。
- source-ui-r4：280 检查 PASS，截图实际显示 X 和固定底部；640x400 工坊改为列表+独立详情入口，主要下载按钮可见。安装版 UI 尚待复测。
- VM 用户提供一次性凭据后已打通 vmrun（不存凭据）。机器无 uv/Git，Python 只有 Store 占位，4核/8GB/VMware显卡/约93GiB空闲；QA Setup 传输进行中。会话0 WinForms1024x768与CIM3638x1893有差异，真实交互会话 Qt 区域仍待确认，不能提前宣称显示矩阵完成。
- source-retry/result.json：SenseVoice GUI 复用准备 PASS，正式 adapter 加载/推理 PASS，文本 Hello this is a local speech recognition test The weather is sunny today。冷权重 936291369 bytes 的原始日志/下载侧车保留；不要把复用耗时算网络吞吐。
- source-ui-r3/result.json：4 种真实 Windows 逻辑窗口大小，每种设置/进度各 10 次，280 项命中、包含、关闭检查 PASS；物理分辨率未改变，Qt DPR=1.75，非用户指定 100/125/150% 组合。渲染截图发现设置 X padding 和工坊窄高布局仍需下一轮修正。
- tests-r3.log：i18n、顶层窗口和下载来源相关 33 tests PASS；首轮模型工坊与旧迁移假设测试仍需重跑/核对。downloader 8 tests 已 PASS。
- r1 Setup SHA256 452a1790ec0667ff52d24e14c7960db8ef5701b95b86d76a33fbbc25dbbe9c20 为诊断构建，不是最终交付身份。

## Blockers
vmrun 在提权后能列出测试机，但 getGuestIPAddress/checkToolsState/captureScreen 都要求 VM 密码；用户登录 Windows 后重试仍一样。Computer Use 截图经一次恢复仍报 E_NOINTERFACE。窗口矩形截屏被别的窗口遮挡，未用作 VM 证据。干净 VM 安装及真实显示模式矩阵仍 BLOCKED / NOT VERIFIED。
