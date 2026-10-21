# 0113 — 大陆无代理下载：国内固定来源、第三方镜像作最后备用、换源不重下

日期：2026-10-14。状态：Accepted（真实大陆宽带实测；未打包、未发布、未进日常程序）。修订 [0107](0107-model-source-identity-and-install-transaction.md) 中“第三方 HF 镜像只能手动选择”一条，其余不变。

## 问题

用户反馈“模型全部下载不了”。在真实大陆家庭宽带、不经代理的线路上实测（2026-10-14，Cloudflare `loc=CN`）：`huggingface.co` 被 DNS 污染、连接超时；Canary-Qwen 的 tokenizer 与 Fun-ASR Nano 只声明了 Hugging Face 官方来源，所以必然失败。其余模型的 ModelScope 来源跟随可变的 `master`，上游一改就会校验失败、落到被挡的 Hugging Face。换来源时，前一来源已校验的完整文件也会重下。

普通用户不知道 Hugging Face、ModelScope 是什么，也不应该需要自己去下载窗口改“下载源”。

## 决定

- **来源清单与锁定文件分开**：`scripts/model_download_sources.json` 只能为某个模型补“哪个仓库、哪个提交”，不能增删文件、不能换哈希；文件与 SHA-256 仍以 `dependencies.lock.json` 为准。锁里已固定的提交或已声明不兼容的来源优先。不写进锁定文件，是因为更新清单对整段 `models.<key>` 求“模型契约摘要”，改动会让更新对话框误报“模型有新版本”。每个固定提交都按 ModelScope 公开元数据逐文件核对过（`scripts/verify_model_download_sources.py --allow-network`）。
- **AUTO 顺序**：已核对的 ModelScope → Hugging Face 官方 → hf-mirror.com。hf-mirror.com 是第三方镜像，不是官方来源；只在前两者都失败后才用，界面和回执照实标注。它返回的每个文件仍须等于锁定 SHA-256 才会安装，所以它最多能让下载失败，不能让错误文件被装上。2026-10-14 实测它对文件请求返回 302 到 Hugging Face 自己的签名 CDN。
- **显式选择不变**：用户在下载窗口明确选了某个来源，就只用这个来源。
- **换来源不重下**：换到下一个来源前，先沿用其他来源暂存里“内容哈希等于锁定值”的完整文件；不拼接不同来源的半截文件（与 0107 一致）。
- **部分相同的国内副本也用**：某模型在 ModelScope 上只有部分文件与锁定相同（Fun-ASR Nano 除 `model.pt` 外的 9 个），来源清单可列出这些文件；AUTO 先从 ModelScope 取它们，其余文件再走后续来源。仍是逐文件按锁定哈希收下整文件。
- **运行环境“慢”也算不可用**：CUDA 版 PyTorch 约 3 GB。官方源连得上但明显慢（测速低于 2 MB/s 且国内镜像快 3 倍以上）时，整套运行环境直接走带锁定哈希的国内镜像；官方够快时保持官方优先。
- **区分“被挡”和“不稳”**：没有任何进展的失败只重试一次，让被挡的来源尽快换掉；已经下到数据或已经成功给过文件的来源，遇到超时/断线/限流时从断点续传、退避重试（有上限）；AUTO 全部来源失败后，对因网络暂时异常失败的来源再试一轮。

## 影响与边界

- 海外用户：ModelScope 可用时行为不变；不可用时仍先走 Hugging Face 官方。
- 隐私：最后备用时，hf-mirror.com 会看到请求了哪些公开模型文件；不发送凭据（下载器禁止隐式 token / netrc）。
- 没有一个来源能保证所有大陆线路都可达。Fun-ASR Nano 没有与锁定版本相同的国内来源，大陆只能靠第三方镜像；它不稳定时会失败，并给出可操作的说明。
- 运行环境（uv、Python、PyTorch、PyPI）的国内备用来源另见 10-13 的计划；macOS 的启动文件与带哈希的 pip 安装使用 `download_sources.bootstrap_urls()` / `pip_index_urls()`。

实施与实测见[本轮计划](../exec-plans/active/2026-10-14-mainland-download-reliability.md)。
