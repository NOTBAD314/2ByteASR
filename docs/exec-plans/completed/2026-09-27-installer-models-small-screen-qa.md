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
2026-09-28 00:05：最终 r9 安装版宿主13本地入口全覆盖，12项真实加载/样本输出/重启复用PASS，Omni权重PASS、原生Windows推理BLOCKED。16资源本轮冷下载78,766,011,396 bytes，完整网络度量16/16。无开发工具VM的r9安装、SenseVoice冷准备183.453秒/真实文本/重启复用PASS；原VM3638×1893/300%恢复后真实保存、拖动、缩放、关闭PASS，337项UI检查PASS。指定矩阵6/9 PASS、3种系统未应用NOT VERIFIED。独立安装包、逐项JSON/CSV、84.6MB原始证据包与截图已交付dist/installer-models-qa-20260927-r9。2026-09-28用户要求归档，本轮记录封存；Omni平台、3种物理DPI条件和计时缺失转入KNOWN_ISSUES，不宣称全验收通过。

## Tasks
- [x] 宿主隔离核对、旧安装版 SenseVoice 缺 uv/git 复现及机器记录；VM 另列阻塞。
- [x] 复用现有私有自举，修复生产调用链及阶段/错误显示，宿主及干净VM SenseVoice冷准备。
- [x] 全模型生产入口覆盖、16资源冷下载、12项真实任务/重启与恢复/速度记录。
- [x] 共用窗口约束与响应式修复、原VM300%真实保存/拖动/缩放/关闭、6种物理显示组合。
- [x] 重建独立QA Setup、最终r9安装版全链复测、文档及本轮独立文件分块提交。
- [ ] Omni原生Windows推理：上游fairseq2没有Windows支持，需上游兼容发行版或单独设计并验收Linux/WSL后端。
- [ ] 1366×768/150%、1280×720/125%、150%的实际显示条件：来宾系统未应用，需支持这些模式的环境。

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
先以 SenseVoice 顺序冷准备作样本。日志区分真实网络与故障注入，速度统一 MiB/s（网络字节/下载阶段墙钟）。故障破坏仅针对 QA 副本；生产修复保留用户既有修改，不碰正式模型/工程/配置。

## Progress
- 2026-09-28 清理完成：100个本轮候选目录已移除/只留占用字体归档，历史archive302个重复副本已删，实际空闲量增加204.51GB；360字体160.53MB未强行删除。有效r9安装、16模型、6环境、Setup与证据保留；6运行库离线检查和安装版SenseVoice/Nemotron/Canary复验PASS。完整路径/哈希/空间/残留见archive/2026-09-28-installer-models-qa，旧tmp引用按补充manifest或最终evidence.zip恢复。
- 2026-09-28 归档清理：用户授权清理tmp/dist/archive无用文件。保留最终r9 Setup、证据、实际安装、有效QA模型及registry引用的运行库；先归档唯一脚本/日志并校验，再删除r1–r8、重复分片/权重、构建与失效环境。历史archive仅删除能逐SHA证明已有内容卷副本的恢复测试/锁定残留，历史唯一恢复卷与用户资产保留。清理不把Omni/DPI开放项改成PASS。
- 00:05：r9 Build Truth890输入/879原文件/464编译模块零差异；全13入口复测及重启有独立结果，Nemotron父子UTF8真实任务通过。SenseVoice真实GUI暂停→退出→重启重试复用427,819,008bytes；r9共享下载器7项进程范围故障注入通过。Qwen/Omni先检查172.2GB可用与两份权重+30GiB预留后补完整冷计量，分别4,703,055,333bytes/52.439s网络、31,205,174,710bytes/386.421s网络，16资源冷观测全部完整。归档取回时VM停运导致Tools断开，恢复专用VM后成功复制最终截图与日志；原显示已恢复，临时防休眠结束，无QA下载/助手进程残留。宿主原生失败与旧构建模型失败不计入最终PASS；所有仍不可验证项详列交付说明。
- 23:00：r9 Setup SHA256 f9e4a73038d49da01c141f8bdaffd46ff3215e597fff2fc6a49032db0b311728，992719540 bytes；SourceSHA d419dbb89ea7b9fd7fb4a53bd2f42182e815c5009198cfd772ecf92f9692ccf8，Git d0e013a dirty。新增原生验收保护：输入桌面必须与 QA 线程桌面相同，鼠标坐标的窗口必须属于该 QA PID，拖动期间持续核对前台归属。宿主 r8 两次原生拖动失败和其他应用占画面证据保留，不认作按钮修复 PASS；后续原生输入以专用 VM 为准。
- r8 VM 冷 SenseVoice 120.984s、真实文本 PASS，重启复用及原生鼠标拖动/缩放/保存/遮罩 PASS。实际显示矩阵已核对 1920x1080 全三档、1366x768 100/125%；剩余组合运行中。设置在 640x400 逻辑父窗口的实机截图显示 X/固定保存取消完整、中间滚动。原 VM 3638x1893 是驱动保留模式（index 29），结束须恢复 300% 并再测原视口。
- r8 正式下载器同一固定 SenseVoice model.pt 的冷公网对比：单连接 936291369 bytes / 102.937s = 8.674403 MiB/s；四连接相同字节 / 28.766s = 31.040709 MiB/s；实际域名 us.aws.cdn.hf.co，均 0 复用/0 重试。network-baseline-r8/result.json。r9 下载器文件未变，交付须核对哈希而非将总准备耗时当下载速度。
- r7 缺损恢复：备份并移走 SenseVoice staging，破坏/移走两个小配置；安装版从完整目录 SHA 认证复用 936291369-byte 健康权重，只下载小配置。Nemotron 接入共享下载器后做新冷下载与真实分段 PASS（36.047s）；历史独立 downloader 不足以精确计量，保留原证据并以该次新测补充。r7 全条目重启复用 PASS。r8 7 个下载故障注入、337 项实机 Qt 窗口、工程保存重开 PASS；原始 Build Truth 工具对 wheels 清单重定位误报，已修正映射，879 raw/464 compiled/890 inputs 无差异。
- 22:10：r5 Setup SHA256 ca7699344fb8561e4877cc7607b9ec767d86e9e1d21a0e7c397a7d1ece969f5f，源码指纹 5bb8f4cd779d97476b4420f74a9482f6eee01e6557c3553488eaad772c77b891。11 个本地 UI 条目的正式加载/真实输出 PASS；Nemotron 原始失败保留，修复 PS5.1 Get-Content UTF8 后生产入口 22.062s PASS，不能用它替换 r5 失败。Canary 独立 NeMo 3.0/Transformers 4.57.1 worker 已实测英文输出，辅助 tokenizer 在 r5 安装版再次冷下载。Omni 原生 Windows 官方依赖不支持，明确文件就绪与推理不可用。
- r5 真正 VM 冷准备 186.109s，未手装 uv/Git/Python。发现诊断线程从冻结资源导入空 psutil namespace，主运行库补明确 psutil 7.2.2，可选 observer 缺模块时记录 diagnostics_unavailable；r6 冷 VM 复测待执行。r5 健康权重因小配置缺损被无谓重下，已修复为逐文件 SHA 认证后从完整目录复用到 staging，37 项下载/恢复回归 PASS；r6 安装版零大权重网络复测待执行。
- r5 宿主窗口 337 项 PASS；VM 原生输入因前台保护 BLOCKED，保留证据。r6 QA 前台激活只针对自己 PID，临时关联输入线程后解绑，仍逐次核对 HWND；源码原生鼠标移动、缩放、保存、遮罩与键盘 PASS。VM 9 种实际显示组合待 r6，必须核对真实 DPR/物理尺寸。r5 下载器 7 个真实回环 HTTP 故障注入用例 PASS，与真实公网性能分账。
- 21:20：r4 Setup SHA256 4c1ff692233b172b75d59879658d7c09b48775a72d99f72b87b8a8c8d563e55f，源码指纹 29a523064b3bcaf692fea6a5d6869ed2aa3e5eeaf66b1d43eec64cb3015f5004。VM r4 原生鼠标完成设置移动、角落缩放、底部保存；证据 guest-native-r4-result.json/desktop.png。VM 显示矩阵部分请求的分辨率/缩放没有实际应用，必须按实际 Qt DPR/区域重分类，不能信标签。原 VM 3638x1893/300% 最后须恢复。
- r4 所有 15 权重资源已完成，MOSS/VAD/ECAPA、FireRed AED/LLM、Whisper、Qwen/Aligner、Nano 均已有安装版真实输出；Nemotron r3 有真实 CUDA 加载/forward/分段回执，r4 batch 因预检尚在 checking 时过早判断按钮禁用而停止，修正 QA 等待后需复测。Omni 真实后台继续、重开、暂停和 r4 续传已完成；不等同原生 Windows 推理通过。
- r5 源码：12 个资源经生产 download_models → validate_prepared_model → adapter/worker 完成真实样本输出。新增 GLM 独立 Python 3.12/Transformers 5.14.1；修复 runtime registry 对未知 role 错回 main 的问题并只恢复 QA 注册表。readiness 与安装根、代码、模型契约、运行库、设备绑定，避免源码回执冒充安装版验证。
- r5 源码：共用 SpringDialog 使用局部事件循环和输入隔离，使原生遮罩点击可达且不穿透；未保存修改遵守保存/放弃/继续编辑，嵌入弹窗只拖卡片不拖主窗口。337 项 source headed 检查 PASS，原生桌面点击仍待 r5 安装版验证。80 个适配离线 wheels 的 442656087 bytes 已逐个核对官方 PyPI/PyTorch 发布 SHA256，进入下一包。
- Nano 的 ModelScope master 与锁定 HF revision 权重不同，r4 正确拒绝后 HF_MIRROR 成功；r5 明确排除不兼容源并记录原因。下载失败与运行中也写测量账本；历史中断未记录精确网络字节的条目只列下界，不能事后编造。
- 19:38：r2 在干净 Windows 11 VM 首次 SenseVoice 准备 148.921s，正式 adapter 加载推理 28.532s，真实合成语音文本正确；guest-cold-r2-result.json。宿主 r2 Paraformer、Whisper、Qwen Aligner 亦已有正式输出；FunASR Nano 原校验清单 5 个错误 SHA 使实际下载失败，依据固定 revision 上游 Git/LFS 元数据修复并标注校验来源。Qwen ASR 缺 6 个 tokenizer/processor 文件、FireRed AED 缺 dict/BPE，已补清单。全部 15 资源需 73.3418 GiB；13 本地 UI 条目，10 云 API 不适用。
- r2 Qwen 首分片下载中对已确认 QA PID 265392 及其子进程执行中断，保留 qwen-interruption.json 和约 4GB 分片。r3 加模型 OS 锁、同 URL/大小/SHA/线程布局身份的跨清单阶段恢复；8 个生产下载器 HTTP 实测测试 PASS。r3 编译进行中，源码指纹 f3056c4c1c9d512f0ce10374779616aee076e1339413ae4c1bc09c8914061fed。
- VM 原交互 Qt 可用区 1213×583、DPR 3.0；设置按钮命中 FAIL 与屏幕全黑同时出现，进程表存在登录/锁屏界面。用户现已解除锁屏，重新验收中，尚不把该失败标记为修复。主机原显示 3840×2160 / 175%，未更改。
- 19:05 r2 安装版 SenseVoice：下载/依赖/正式 adapter 加载/推理全部 PASS；空 QA 根仅系统 PATH，私有 cu128 runtime，准备 113.235s，首次加载+推理 37.687s。证据 installed-r2-cold/sensevoice-cold-result.json（文本完整）。已启动其余 12 UI 本地项顺序冷准备；辅助 VAD/ECAPA 随 MOSS 纳入，共 15 资源。未测项不能汇总通过。
- r2 新 QA AppId ModelQA20260927，安装位置 tmp/installer-models-qa-20260927/r2-installed；Setup dist/installer-models-qa-20260927-r2/setup/2ByteASR-QA-Setup-0.2.6-test.1.exe，SHA256 a392d589487db6128b2cbe923066d72ed2a8eee1d301554f1c8a2b5fa03e21a5；源码指纹 7b6dfd457a1076cd36bb48acc6c3bee3e90eda3c10b53700cecf0e205943c867，构建前后相同。Setup helper 的单元素参数展开出现 ISCC 多脚本错误，改用完全明确的等价 ISCC 参数成功构建，后续修 helper。
- source-ui-r4：280 检查 PASS，截图实际显示 X 和固定底部；640x400 工坊改为列表+独立详情入口，主要下载按钮可见。安装版 UI 尚待复测。
- VM 用户提供一次性凭据后已打通 vmrun（不存凭据）。机器无 uv/Git，Python 只有 Store 占位，4核/8GB/VMware显卡/约93GiB空闲；QA Setup 传输进行中。会话0 WinForms1024x768与CIM3638x1893有差异，真实交互会话 Qt 区域仍待确认，不能提前宣称显示矩阵完成。
- source-retry/result.json：SenseVoice GUI 复用准备 PASS，正式 adapter 加载/推理 PASS，文本 Hello this is a local speech recognition test The weather is sunny today。冷权重 936291369 bytes 的原始日志/下载侧车保留；不要把复用耗时算网络吞吐。
- source-ui-r3/result.json：4 种真实 Windows 逻辑窗口大小，每种设置/进度各 10 次，280 项命中、包含、关闭检查 PASS；物理分辨率未改变，Qt DPR=1.75，非用户指定 100/125/150% 组合。渲染截图发现设置 X padding 和工坊窄高布局仍需下一轮修正。
- tests-r3.log：i18n、顶层窗口和下载来源相关 33 tests PASS；首轮模型工坊与旧迁移假设测试仍需重跑/核对。downloader 8 tests 已 PASS。
- r1 Setup SHA256 452a1790ec0667ff52d24e14c7960db8ef5701b95b86d76a33fbbc25dbbe9c20 为诊断构建，不是最终交付身份。

## Blockers
来宾授权通道已完成最终r9安装、模型与原生交互验证，截图/日志已取回。原生Computer Use不可用改走vmrun+来宾受PID/输入桌面保护的Windows鼠标，未冒用源/offscreen替代。仍开放：Omni原生Windows依赖上游不支持；指定3种物理显示组合在当前来宾没有选项/缩放控件禁用，实际DPR不符，NOT VERIFIED；部分早期依赖安装阶段缺独立计时（JSON为null），不能把准备总时长当依赖耗时。额外未抽测镜像、无CUDA来宾GPU推理、复杂语音质量/长时压力不在本轮PASS范围。
