# 2026-10-13 模型运行环境下载：国内备用来源与系统代理

## Goal

用户反馈 0.7.0 第一次下载模型时卡在“工具准备失败：uv HTTPS download failed”：curl 连 github.com 两次各 20 秒超时。模型工坊的“下载源”只管权重，权重之前的运行环境（uv、私有 Python、PyTorch、PyPI 包）全部写死海外地址，没有国内备用；Windows 自带 curl 也不读“系统代理”。

本轮让大陆无代理的普通 Windows 能把运行环境准备完，且备用来源不降低校验：

1. uv：GitHub 失败后依次改用 Astral 自己的下载站和国内 PyPI 镜像上的同版本 uv；每个来源都核对锁定 SHA-256，解出的 uv.exe/uvw.exe 再核对一次。
2. 私有 Python：默认来源失败后改用国内镜像（uv 用自带的 SHA-256 校验）。
3. PyTorch 与 PyPI 包：官方源失败后改用国内镜像，但只在“每个包都有锁定 SHA-256”的条件下安装（`--require-hashes`）；锁表由脚本从官方源生成。
4. 用户只开了“系统代理”时，把 Windows 代理设置传给 curl 和 uv，与权重下载（requests 本来就读系统代理）一致。
5. 失败提示说清楚是“运行环境下载连不上”，以及能做什么。

## Non-goals

- 不改模型权重的来源顺序（决定 0107：AUTO = ModelScope → HF 官方，HF 第三方镜像只能手动选）。
- 不改官方路径的安装命令与结果；官方源能用时行为不变。
- 不改运行库身份（签名）、registry、`.2byteasr`、设置等用户数据契约；不改 `dependencies.lock.json` 中会进入更新清单环境摘要的字段（`runtime`、`managed_bootstrap`、`environments`、`python`）。
- 不发布新版本、不上传、不推送。
- 不动 `reports/`、`2ByteASR Projects/`、`%LOCALAPPDATA%\2ByteASR`。

## Acceptance criteria

- 隔离目录从零运行 `setup_managed_backend.ps1`，在“GitHub / Astral / PyPI 官方 / PyTorch 官方都连不上”的模拟条件下（死代理 + 只放行国内镜像），uv、Python、PyTorch、PyPI 依赖都改从国内镜像取得并完成，环境 `pip check` 通过；日志能看出每一步换了哪个来源。
- 篡改任一备用文件（uv 压缩包、Python 包、wheel）会被拒绝，不会装上。
- 只设系统代理（不设 `HTTPS_PROXY`）时，curl/uv 子进程拿到代理；用户已设 `HTTPS_PROXY` 时不覆盖。
- 全部来源失败时，工坊显示中文说明（连不上哪类来源、可开代理 TUN 或设 `HTTPS_PROXY`、已校验文件保留）。
- 旧安装留下的 uv 回执与运行库继续有效，不重下。
- 相关测试通过；新增测试覆盖来源顺序、SHA 拒绝、代理继承、锁表完整性。
- 大陆真实网络、无代理的复验需要用户或反馈者执行，本机（Mihomo TUN、出口日本）不能代替。

## Current state（2026-10-13 晚）

- 0.7.0 已发布；`scripts/setup_managed_backend.ps1`、`install_managed_backend.py`、`dependencies.lock.json` 与发布提交 e2c410ff 相同。
- uv 0.11.7 实测：`python install --mirror` 会改用镜像并按自带 SHA-256 拒绝错误文件；约束文件里的 `--hash` 会被校验，`--require-hashes` 下缺哈希的包会被拒；本地目录依赖不能进入 `--require-hashes`。
- 已确认存在：清华/阿里/中科大/腾讯 PyPI 镜像上的 `uv-0.11.7-py3-none-win_amd64.whl`；npmmirror 上 uv 使用的 Python 3.10.19（20260211）与 3.12.13（20260414）；南大 PyTorch 镜像 `cu128` 索引。这些探测经本机 TUN，只证明文件存在。

## Tasks

- [x] M1 uv 多来源 + Python 镜像 + 系统代理 + 错误提示 + 诊断探测；测试
- [x] M2 PyTorch/PyPI 包锁表生成脚本、锁表、镜像安装路径与安装后核对；测试
- [x] M3 隔离从零端到端（模拟海外不可达）：CPU 版通过；CUDA 版见 Progress。篡改拒绝、旧回执兼容由测试覆盖
- [x] M4 文档：RECENT_CHANGES、KNOWN_ISSUES、architecture/packaging.md、PROJECT_STATE；`document_library.py build/check`
- [x] 提交：本地分支 `fix/runtime-download-fallback` = `d37a2b77`（父为公开发布提交 `e2c410ff`，只含本轮 11 个文件）；未推送。共享工作区里同样的改动未提交（其中 `model_workshop.py` 另有其他会话未提交的云端 MOSS 卡）
- [ ] 打进下一个安装包（0.7.1 或下一版）并发布；需要你决定
- [ ] 大陆真实网络、无代理复验（用户/反馈者）

## Findings

- 运行环境四步的默认来源：uv = github.com；Python = releases.astral.sh（uv 0.11.7 内置）；CUDA PyTorch = download.pytorch.org（CPU 版随安装包附带）；其他包 = pypi.org。
- 10-12 下载审计在 Mihomo TUN、出口日本的机器上完成，未覆盖这条故障。
- `twobyteasr/update_manifest.environment_contracts` 把 `managed_bootstrap` 计入每个角色的环境摘要；把备用来源写进该字段会让更新对话框误报“运行环境需求有变化”，所以来源与锁表放独立文件。
- uv 0.11.7 实测：`uv pip` 遵守 `NO_PROXY`，`uv python install` 不遵守（第一次端到端用“死代理 + NO_PROXY”模拟失败的原因；改用只放行国内镜像的本地代理）。下载私有 Python 先 releases.astral.sh、后 github.com。
- `--require-hashes` 要求把整个闭包列成 `==` 需求，只装所选模型子集时用不了；本地目录（MOSS 源码）也不能进入该模式。改为：闭包全部钉版本并带哈希的约束文件（uv 默认校验）+ 装完核对 `pip freeze` 全在锁表内。
- 安装包只附带 setuptools 80.9.0，不带 wheel 0.45.1；MOSS 构建需要 wheel，所以不能用 `--no-index` 离线构建，改为在成功的镜像上用 `--build-constraint`（两者带官方哈希）构建。
- 主环境有 6 个只有源码包的依赖（FunASR 带入的 jieba、oss2、crcmod、sox、textgrid、antlr4-python3-runtime），都是旧式 setup.py，构建只要 setuptools。
- 国内镜像同步滞后：starlette 1.8.0 在 2026-10-13 07:54 UTC 发布，当晚阿里云没有、清华/腾讯/中科大已有。第一次 CPU 端到端正好遇到：MOSS 环境在阿里云失败、换清华成功。锁表改为只选发布满 7 天的非固定依赖。
- PyTorch 镜像：南大对未缓存文件（CPU 版、cu126 torchaudio 元数据）多次 40 秒超时；上交（重定向到 `s3.jcloud.sjtu.edu.cn`）四种 CUDA 组合都很快解析，约 47 MB/s。改为上交在前；CPU 版随包附带，不走 PyTorch 镜像。

## Decisions

- 备用来源只在官方失败后使用，且必须有官方来源给出的 SHA-256：uv 用锁定值，Python 用 uv 内置值，PyPI/PyTorch 包用本轮生成的锁表。没有哈希的包不从镜像装。
- 系统代理只在用户没有设置任何 `*_PROXY` 环境变量时补上；代理端口连不上（代理软件已退出但设置残留）则按直连。
- 官方失败后整个环境一次改走镜像（PyTorch + 包 + MOSS 依赖同一次解析），不再逐步回到官方，避免官方/镜像混装出锁表外的版本。
- 修订放在基于公开发布提交 `e2c410ff` 的本地分支，而不是在共享工作区直接提交：工作区里同一文件还有其他会话未提交的改动（如 `model_workshop.py` 的云端 MOSS 卡）。

## Blockers

- 大陆无代理真实网络复验（需要用户/反馈者）。

## Progress

- 2026-10-13 晚：根因确认，计划建立。
- 实现：`scripts/runtime_sources.json`（新）、`scripts/runtime_package_hashes.json`（新，生成）、`scripts/build_runtime_package_hashes.py`（新）、`setup_managed_backend.ps1`、`install_managed_backend.py`、`model_workshop.py`（只改失败提示）、`model_download_diagnostic.py`（加国内来源探测）、`installer_model_qa.py`（探测数 ≥4）。
- 测试：`tests/test_runtime_download_fallback.py` 13 项通过（来源清单与锁定版本一致、锁表覆盖 15 个环境且与当前依赖一致、官方成功时命令不变、官方失败后整个环境走带哈希的镜像、表外包不发布、来源耗尽退出码 75、Python 镜像、MOSS 镜像构建、随包 CPU 版不走 PyTorch 镜像；真实 PowerShell + curl 对本地服务器：死来源/篡改/404 后取到正确文件、`.partial` 不残留、分类 runtime_network/checksum、系统代理传递/用户代理优先/死代理/绕过/直连）；`test_model_workshop.py` 18 项通过（新增 1 项）。在基于 `e2c410ff` 的工作树里同样通过，另有下载来源、下载审计、缓存、清理、离线依赖、CTC 入口共 6 个文件全部通过。
- 共享工作区里相关文件的既有失败与本轮无关（断言对象是本轮没改的 `setup_environment.ps1`、`setup_model_backend.ps1`、`download_models.ps1`、已退役的 `prepare_optional_models.py`、更早改过的完成文字、子进程 GBK 解码）。
- 端到端（隔离目录、安装后布局：只带清单内 80 个 wheels；本地代理只放行国内镜像，其余一律拒绝）：
  - CPU（`2BYTEASR_CPU_ONLY=1`，`sensevoice,moss`）：exit 0，162 秒。uv 来自阿里云；Python 3.10.19/3.12.13 来自 npmmirror（uv 先试 releases.astral.sh、github.com 均被拒）；main 环境 78 个包来自阿里云；MOSS 环境在阿里云缺当天发布的 starlette 1.8.0 而失败、换清华成功（73 个包），MOSS 源码随后构建。两套环境导入通过。此次用的是加“满 7 天”规则之前的锁表。
  - CUDA（RTX 5070 Ti，cu128，最终代码与锁表）：exit 0，225 秒。PyTorch 来自上交（`s3.jcloud.sjtu.edu.cn`），其余来自阿里云；main 78 个包、MOSS 73 个包 + 源码。两套环境 `torch.cuda.is_available()` 为真并实际运算。代理日志：放行 aliyun/sjtu/npmmirror，拒绝 download.pytorch.org 14 次、github.com 9 次、releases.astral.sh 9 次。
  - 第一次尝试用“死代理 + NO_PROXY”模拟，`uv python install` 不遵守 NO_PROXY，结果无效；第二次发现南大 CPU 文件超时，于是加“随包 CPU 版不走 PyTorch 镜像”、上交在前。
- 解析检查（`uv pip install --dry-run`，带完整哈希约束）：main/MOSS/Canary/GLM/FireRed-LLM 的 cu128 都能从阿里云 + 南大解析；cu126/cu128 的 main 与 MOSS 都能从清华 + 上交解析。
