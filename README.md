<div align="center">

<img src="docs/assets/readme/icon.png" width="96" alt="兔白字幕的角色图标：紫发兔耳少女">

# 兔白字幕 · 2ByteASR

### 免费的字幕软件，识别、校对、翻译、剪辑、导出一次做完

Windows 和 Mac 都能用。下载模型后，本机识别可以离线运行。

[下载 1.1.1](#下载) · [功能](#功能) · [常见问题](#常见问题) · [使用指南](docs/product-guide.zh-CN.md)

[English](README_EN.md) · **中文** · [日本語](README_JA.md) · [한국어](README_KO.md)

</div>

<img src="docs/assets/readme/workbench-zh.webp" width="100%" alt="奶白绿主题的字幕工作台：左边是字幕列表，中间是动画短片画面和中英双语字幕，下方时间轴上五个角色各占一条字幕轨">

<sub>示例影片：[Sprite Fright](https://studio.blender.org/films/sprite-fright/) © Blender Foundation · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)</sub>

## 功能

| 识别 | 校对 | 翻译 | 剪辑 | 导出 |
| :---: | :---: | :---: | :---: | :---: |
| 本机或云端 | 多模型对照 | 双语字幕 | 按字切分 | 字幕或成片 |

<table>
<tr>
<td colspan="2" valign="top">
<img src="docs/assets/readme/feature-review-zh.webp" width="100%" alt="审核模式：同一句列出 MOSS 写的“虚迷”和 FireRed 写的“须弥”，点选后字幕改成“须弥的风景真好看”">

**几个模型写得不一样？点一下选对的**<br>
不同的字会标出来，还能看到是哪个模型写的。
</td>
</tr>
<tr>
<td width="50%" valign="top">
<img src="docs/assets/readme/feature-razor-zh.webp" width="100%" alt="剃刀停在“If I have to hear”和“the Latin name”之间，把一句字幕切成两段">

**剃刀只切在词和词之间**<br>
不会把一个词切成两半，译文也跟着分开。
</td>
<td width="50%" valign="top">
<img src="docs/assets/readme/feature-translate-zh.webp" width="100%" alt="播放中，画面上同时显示英文原文和中文译文">

**一键翻译成双语字幕**<br>
用你自己的文字 AI，漏译的句子双击就能补。
</td>
</tr>
<tr>
<td width="50%" valign="top">
<img src="docs/assets/readme/feature-style-zh.webp" width="100%" alt="动效预设库里鼠标移到卡片上就播放预览，套用“流星点读”后字幕逐词亮起">

**几十种字幕动效**<br>
鼠标移上去就能预览，时长拖一下就能改。
</td>
<td width="50%" valign="top">
<img src="docs/assets/readme/feature-link-zh.webp" width="100%" alt="链接下载窗口，可以选视频＋字幕、仅视频、仅音频、仅字幕">

**贴链接就能下载**<br>
YouTube、B 站的视频连同字幕一起下载。
</td>
</tr>
<tr>
<td width="50%" valign="top">
<img src="docs/assets/readme/workshop-zh.webp" width="100%" alt="模型工坊：MOSS、FireRedASR2、Qwen3-ASR 等模型的支持语言、准确度和速度，以及下载和使用按钮">

**模型工坊：挑模型、一键安装**<br>
每个模型支持哪些语言、准不准、快不快，一眼就能比较。
</td>
<td width="50%" valign="top">
<img src="docs/assets/readme/glossary-zh.webp" width="100%" alt="术语库：洛克王国、绝区零、原神等游戏词库，词条按角色、技能分类">

**术语库：角色名不再写错**<br>
自带多款游戏的词库，也能自己加词。识别和翻译时都会用上。
</td>
</tr>
</table>

<img src="docs/assets/readme/mg-more-zh.webp" width="100%" alt="还有：说话人分轨（每人一条字幕轨）、调音台（响度一键统一）、批量处理（做完一个先改一个）、用量记录（每笔 API 花费都有账）、15 套主题和 11 种界面语言">

## 字幕为什么准

<img src="docs/assets/readme/mg-accuracy-zh.webp" width="100%" alt="识别流程动画：术语库先交给模型；三个模型分别写出文字、给每个字标时间、再听一遍做对照；MOSS 写“虚迷”、另外两个模型都写“须弥”，自动改成“须弥”；另外两个模型写法不一致时，留在审核模式里让你选">

## AI 做什么、不做什么

<img src="docs/assets/readme/mg-ai-zh.webp" width="100%" alt="三栏示意图：AI 断句标出切分点，AI 校对高亮更正的词，翻译与兔白一栏显示开关和对话气泡">

## 不会用就问兔白

<img src="docs/assets/readme/bunny-zh.webp" width="100%" alt="兔白聊天卡片：用户问“怎么翻译字幕？”，兔白说明设置的位置，并给出“带我去”按钮">

问她“怎么翻译字幕？”，她会告诉你在哪，还能直接带你过去。接上文字 AI 后，她还能帮你检查字幕、改字、批量替换。改之前她会先问你，改错了也能撤销。

## 适合谁

| 你在做 | 可以这样用 |
| --- | --- |
| 游戏实况、直播回放 | 每人一条字幕轨，术语库记住角色名，用弹幕找精彩片段 |
| 外语视频配中文 | 贴链接下载，识别后翻译，导出双语字幕 |
| 访谈、播客、网课 | 已有文稿直接对时间，一键删掉停顿 |
| 已经有字幕 | 导入 SRT / ASS 改字、翻译、换样式，不用下载模型 |

## Download

Current release: **1.1.2 for Windows and Apple silicon Mac** (2026-11-18).

| Your computer | Download |
| --- | --- |
| Windows 10 1809 or later, 64-bit | [2ByteASR-Setup-1.1.2.exe](https://github.com/NOTBAD314/2ByteASR/releases/download/v1.1.2/2ByteASR-Setup-1.1.2.exe), about 1166 MB |
| Apple silicon Mac (M1 or later), macOS 14 or later | [2ByteASR-1.1.2-macos-arm64-Setup.dmg](https://github.com/NOTBAD314/2ByteASR/releases/download/v1.1.2/2ByteASR-1.1.2-macos-arm64-Setup.dmg), about 592 MB; **experimental**, no Intel build |

Save your work and quit before installing over the current version. Windows 0.6.5 or later also supports in-app updates. On Mac, replace the app in Applications. [Release notes](https://github.com/NOTBAD314/2ByteASR/releases/tag/v1.1.2) · [GitCode mirror](https://gitcode.com/Notbad314/2ByteASR/releases/tag/v1.1.2) · [Windows guide](docs/product-guide.en.md#installing-on-windows) · [Mac guide](docs/product-guide.en.md#installing-on-mac-experimental). Windows is not Authenticode-signed; Mac is not Apple-notarized. Source, licence, component and signature files are for source delivery, verification and in-app updates.

Linux: the [Docker 0.8.1 release](https://github.com/NOTBAD314/2ByteASR/releases/tag/v0.8.1-docker.1) remains available; see [Build and run](README.docker.md).

## 常见问题

<details>
<summary><b>要钱吗？</b></summary>

不要。没有付费功能，也不用注册。只有云端识别和 AI 功能会用到你自己的账号，按服务商的价格收费。

</details>

<details>
<summary><b>哪些数据会发给在线服务？</b></summary>

本机识别不会把音频发给云端识别服务。使用云端识别时，所需音频会发给你选择的服务商。文字 AI 发给你配置的服务的内容取决于功能和设置，例如用于翻译的字幕文字或发给兔白的聊天内容。

在「兔白权限」里开启看画面后，兔白可在需要时截取 2ByteASR 自己的窗口，发给支持看图的模型。截图范围限于 2ByteASR。你也可以主动把图片粘贴或拖进聊天输入框，图片可随发送的消息交给支持看图的模型，无需开启看画面权限。

</details>

<details>
<summary><b>我的电脑能用吗？</b></summary>

| 你的电脑 | 推荐 |
| --- | --- |
| Windows，有 NVIDIA 显卡 | 本机识别：分说话人，三个模型对照 |
| Windows，没有 NVIDIA 显卡 | 云端识别，或用 CPU 跑的轻量本机识别 |
| Apple 芯片 Mac | 本机识别或云端识别，建议 16 GB 以上内存 |

模型第一次识别时再下载，NVIDIA 高质量方案约 11 GB。详见[选择识别方式](docs/product-guide.zh-CN.md#选择识别方式)。

</details>

<details>
<summary><b>安装时提示“未知发布者”？</b></summary>

安装包没有做数字签名，所以系统会提示。可以用 Release 页面里的 SHA256SUMS 核对文件。

</details>

## 支持与反馈

- 觉得好用，可以在[爱发电](https://afdian.com/a/2byteasr)支持作者。
- 遇到问题到 [Issues](https://github.com/NOTBAD314/2ByteASR/issues) 反馈，附上版本和截图。
- 交流群：[Discord](https://discord.gg/PSuTx9XfV) · QQ 群 1124254900
- 代码采用 [GPL-3.0](LICENSE)，用它做出来的字幕和视频归你。第三方组件见[第三方说明](THIRD_PARTY_NOTICES.md)。
- 更多文档：[使用指南](docs/product-guide.zh-CN.md) · [申请 API](docs/api-setup/README.md) · [更新日志](CHANGELOG.md) · [参与贡献](CONTRIBUTING.md)
