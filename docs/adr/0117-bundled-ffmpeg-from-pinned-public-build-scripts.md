# 0117 Windows 随附的 FFmpeg 只用构建脚本与依赖提交全部公开、固定的构建

日期：2026-10-14　状态：采用（开发树已替换；首个随附它的正式版本待定）

## 背景

- 截至 0.7.1，Windows 安装包随附 gyan.dev 的「9.0-essentials」FFmpeg（`tools/ffmpeg/bin/ffmpeg.exe`、`ffprobe.exe`）。它是 GPLv3 静态构建，但 gyan 只公开 FFmpeg 源码提交和一份 README：没有构建脚本、没有可能的补丁，十几个链接库没有确切版本。分发这份二进制时，GPLv3 的“对应源码”无法完整提供（`licenses/SOURCES.md`、`DISTRIBUTION-STATUS.md` 0.7.1 节）。
- 这个缺口只有构建者能补；换一份构建脚本与依赖全部公开的构建，就能由本项目自己说清楚每一份源码在哪里。

## 决定

1. **来源要求**：Windows 安装包随附的 FFmpeg 命令行必须来自构建脚本、补丁和每个依赖的提交都公开且固定的构建。当前选用 BtbN/FFmpeg-Builds 的 `win64-gpl-<版本>` 静态变体。
2. **固定到月末 autobuild**：BtbN 的日构建约两周后删除，月末构建保留两年。固定一个月末 `autobuild-YYYY-MM-DD-HH-MM` 标签，记录 Release 压缩包 SHA-256、构建仓库提交、FFmpeg 提交。本轮：`autobuild-2026-09-30-13-08`、仓库 `6c9aec5f…`、FFmpeg `2a571b60…`（n9.0.2-17）。
3. **对应源码材料**：构建仓库在该提交的源码包随 `licenses/source-materials/btbn-ffmpeg-builds-<提交前8位>/` 提供；每个依赖的仓库和固定提交写进同目录 `dependencies.json`，并逐项检查公开可取；依赖源码本体按 GPLv3 §6(d) 指向上游，不另行打包（2026-10-14 用户决定，以后可改为自行存档）。
4. **只换两个 exe**：用 static 变体，`tools/ffmpeg/bin` 仍只有 `ffmpeg.exe`、`ffprobe.exe`，路径与调用方式不变；`ffplay.exe`、文档、预设不随附。
5. **更换前的检查**（以后升级同样做）：两份构建全量能力对比（编码器、解码器、滤镜、封装、协议、硬件加速）；应用用到的编码器与滤镜逐项具备；同一命令对比编码结果、字幕烧录像素、ffprobe JSON、音频提取采样；涉及 FFmpeg 的测试文件新旧失败集合相同；有界面的导出审计（含 NVENC）通过。替换共享工作区与日常程序前先征得用户同意。

## 影响

- 下一版起，“随附 FFmpeg 没有构建脚本与补丁”这一缺口关闭；仍保留：编译工具链没有按提交固定（影响逐字节重建，不属于对应源码）、各依赖库许可原文尚未逐项收集。
- 程序内更新的「tools」元件内容会变，下一版必须重新打包并上传该元件（约 211 MB，原 158 MB）；安装后多占约 125 MB。
- BtbN 构建比 gyan essentials 多出 libsvtav1 等编码器，也静态链接 libdvdcss（应用不读 DVD；用户已确认可随附）。新出现的 libsvtav1 只接受数字预设，导出界面若让用户选它需要把速度档位换成数字（见计划 `2026-10-14-ffmpeg-btbn-corresponding-source.md`）。
- 不涉及 Mac（Homebrew 固定提交）、mpv、PyAV、Qt Multimedia、Remotion compositor 各自的 FFmpeg。
