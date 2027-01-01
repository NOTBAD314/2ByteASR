# 兔白媒体运行时 · Windows DX12 灰度

W10 负责定位解码和 WASAPI，W8 直接取 NV12 切片，W12 在同一命令列表上绘制字幕。预览最后合入编辑手柄。导出用独立进程打开另一组设备与队列，最后经两平面着色器和 D3D12 NVENC 交出 H.264 包。原始图像不经过 Python。协议见[决策记录](../../docs/adr/2027-01-01-tb-media-runtime-zero-copy.md)，指标与限制见[执行计划](../../docs/exec-plans/active/2027-01-01-opt-w15-media-runtime.md)。

## 在本树构建

需要 Windows x64、Rust 1.96 或以上、MSVC 和 Windows SDK、项目的 Python 3.10 主环境。用当前工作树的检出根作为命令目录。例子适用于 W15 的隔离路径。

```powershell
$py = (Resolve-Path ..\..\.venv-main\Scripts\python.exe).Path
$env:CARGO_TARGET_DIR = (Join-Path (Resolve-Path ..) 'opt-w15-build')
& $py -X utf8 native/tb_media_runtime/build.py --offline --timeline --diagnostics
```

依赖尚未缓存时先按各工作区 Cargo.lock 取得依赖。去掉 --offline 可让 Cargo 获取运行时依赖。W9 的原有构建脚本只接受本机已缓存的依赖。构建时不要占用本树的扩展。产物仅落在本树，未修改启动器或日常程序。

| 产物 | 用途 |
| --- | --- |
| native/tb_media_runtime/target/release/tb_media_runtime.dll | 唯一的 CPython 扩展，导出 API 1 |
| 同目录 tb_hevc_worker.exe | 隔离系统 HEVC 解码器，进程间只传句柄和控制消息 |
| 同目录 tb_media_export.exe | 导出专用运行时，无 Python 依赖 |
| native/tb_timeline_canvas/artifacts/ 的 pyd | 可选 W9 时间轴。按收到的窗口呈现序号更新 |
| Cargo 目标目录 release/examples/ | 加 --diagnostics 后的设备销毁和进程回环测试工具，不随日常入口加载 |

## 开关和范围

在创建 Studio 控件前设置 `TWOBYTEASR_MEDIA_RUNTIME=1`。打开 W9 时同时设置 `TWOBYTEASR_NATIVE_TIMELINE=1`。无需再开旧播放器、旧统一合成和旧字幕开关。未设置或取其他值时不加载媒体扩展。独立库仍可各自构建。预览出错时退到 W10 兼容播放，未安装媒体扩展时保留原播放器。旧播放器不支持的动效仍受其原能力限制。

首批输入是同一适配器上可解码的 SDR 八位 4:2:0 H.264 / HEVC，限经头信息和 MF 类型核对的 MP4 系列容器。输出支持完整工程的 H.264 MP4、NVENC P4、High、4:2:0、无 B 帧、约两秒 GOP。支持固定码率、VBR、目标码率与 CQ 1–51。沿用原有音频图、成品校验和最终发布。HDR、十位、外部 ASS、范围导出、自选字体目录、增量、分轨交付以及其他未覆盖的设置仍走兼容路线。AMD 只有编码接口预留。

`Playback.drain_traces()` 返回溢出条数和最多 2,048 条最近帧记录，取走后释放。每帧保留来源请求、实际查找上限、解码 PTS、字幕局部时间、剪入相位和窗口是否实际提交。导出可经 trace 回调的 `media_runtime_frame` 收取记录。正常成片没有原始视频、字幕或编码输入读回。图集新字形上传、控制常量、音频和压缩包照常经过主机。

## 复现完整场景

固定场景由生成脚本制作，真实 H.264 和 HEVC 各 720 帧，测试工程共 600 帧。测试目录必须为隔离目录。生成脚本复用并核对已有素材，其余采集使用新名字。窗口驱动需要检出根的主环境、FFmpeg、mpv 以及与本分支同源的 Studio 文档等工作进程。素材制作需要支持 drawtext 的 FFmpeg。Studio 原有路径还要能在本树 tools/ffmpeg/bin 解析 FFmpeg 与 FFprobe。

```powershell
$bench = 'native/tb_media_runtime/bench'
$ev = Join-Path (Resolve-Path ..) 'opt-w15-evidence'
& $py -X utf8 "$bench/scene.py" "$ev/scene"
& $py -X utf8 "$bench/studio.py" window-new --visible --edit-check --recorder "$env:CARGO_TARGET_DIR/release/examples/process_loopback.exe"
& $py -X utf8 "$bench/studio.py" pacing-new --visible --no-probe --recorder "$env:CARGO_TARGET_DIR/release/examples/process_loopback.exe"
& $py -X utf8 "$bench/export_check.py" "$ev/scene" "$ev/film-new"
& $py -X utf8 "$bench/reference.py" "$ev/scene" "$ev/references-new"
& $py -X utf8 "$bench/recovery.py" "$ev/scene" "$ev/recovery-new" "$env:CARGO_TARGET_DIR/release/examples/device_failure.exe"
```

窗口驱动不会更改系统音量。--visible 打开本次工作台窗口并拒绝被遮挡的屏幕样本。--no-probe 关闭播放计时内的桌面读取。--edit-check 在计时后编辑副本并撤销。独立截图、17 张参考帧、成片帧码和声音核对均与生产计时分开。故障工具只销毁测试进程自己的逻辑设备。

首次运行源码门禁时，分别在对应工作区执行 cargo test --locked。硬件编码测试加 --all-features。Python 单文件命令见 docs/DEVELOPMENT.md，设置 W15_SCENE 指向冻结目录后运行 tests/test_w15_media_runtime.py。快照压力文件使用匹配的 TWOBYTE_DOCUMENT_EXE 和 scripts/unified_sandbox.py。
