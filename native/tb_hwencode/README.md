# tb_hwencode

把工作台最终合成的 SDR 纹理送到同一台 DX12 设备上的 NVENC。当前只实现 Windows x64、NVIDIA、H.264 High、8 位 4:2:0。导出入口决定是否启用及怎样回退，库内不会自行切到 CPU 编码。其他后端可实现 `HardwareEncoder`。

## 调用

- `NvEncoder::new(device, queue, config)` 需要同一个 wgpu 会话的 DX12 设备和队列，启用 `TEXTURE_FORMAT_NV12`。宽高必须为偶数，帧率用分数，码率单位为 bit/s。驱动须支持 NVENC API 13.0。无可用编码器时返回错误。
- `push_with_encoder(commands, rgba, pts)` 接收尚未提交的合成命令，追加两个绘制通道后统一提交。已经提交合成命令的调用方可以用 `push(rgba, pts)`。源纹理为同会话、同分辨率、单采样的 `Bgra8Unorm` 或 `Rgba8Unorm`，必须带 `TEXTURE_BINDING`。按预乘 Alpha 叠到黑底处理。输入画面须已转换为 BT.709 SDR。
- `pts` 传严格递增的输出帧号。每次返回零至多个含原帧号的 Annex B 压缩包。最后调用 `finish()` 交付剩余包，重复调用返回空列表。中途发生错误时丢弃本次临时码流，由宿主重新走兼容路线。切勿跨会话拼接半个 GOP。
- 旧的 `new` 保持恒定码率。`NvEncoder::with_rate_control(device, queue, config, rate)` 还支持下表的两种可变码率。参数冲突时直接报错，不替换用户设置。
- H.264 设置 P4、High、不启用 B 帧和前瞻，每约两秒插入 IDR 并重复 SPS/PPS。输入时间戳随压缩包返回。封装器需按工程帧率写出 PTS 和 DTS。若仅传递裸 H.264 字节，要显式指定帧率及时间基。见 `bench/check.py` 的 60 fps 示例。

| rate | config.bitrate | 编码约定 |
| --- | --- | --- |
| `RateControl::Constant` | 正整数 | 同原来的恒定码率 |
| `RateControl::Variable { max_bitrate }` | 正整数 | 按目标平均码率编码。上限以 bit/s 计，必须不小于目标。填 0 时由驱动决定峰值 |
| `RateControl::Quality(q)` | 0 | 整数 q 在 1 到 51 之间，越小质量越高。VBR 指定目标质量，不另指定平均码率、上限或 VBV。0 在 SDK 中表示自动，不能代表用户指定的质量 |

控制项按 [NVENC 指南](https://docs.nvidia.com/video-technologies/video-codec-sdk/13.0/nvenc-video-encoder-api-prog-guide/) 和 [FFmpeg 的 CQ 设置](https://www.ffmpeg.org/doxygen/trunk/nvenc_8c_source.html) 映射。硬件、驱动和其他编码参数仍会影响结果。

## 资源和同步

四个槽各持有一张 DEFAULT 堆 NV12 纹理和一个 READBACK 堆压缩输出缓冲区。两者在创建时注册。每张 NV12 只有一个 wgpu 资源跟踪对象。WGSL 直接写入 R8 亮度和 Rg8 色度视图，使用有限范围 BT.709 和 2×2 中心采样，随后整张纹理回到 COMMON。

图形队列在实际提交后通知输入栅栏，NVENC 按该值等待。输出栅栏由 NVENC 在压缩完成后通知。按提交顺序确认输出、锁定码流、复制压缩字节、解锁并解除两个资源的映射，之后才复用槽。输入纹理从未映射到 CPU。这里的 `nvEncMapInputResource` 取得驱动资源句柄，不返回给 CPU 的像素地址。发生设备丢失或栅栏超时时，停止复用该会话的槽。

## 独立检查

安装 Rust、MSVC C11 和 Windows SDK 即可编译。使用系统目录的 `nvEncodeAPI64.dll`，不需要 CUDA 工具链。硬件检查需有可用的 NVIDIA 编码器、FFmpeg、FFprobe 和 Python 3.10 以上。命令在本目录执行，示例假定默认 Cargo 目标目录，证据目录须未存在。

```powershell
cargo test --locked --all-features -- --test-threads=1
cargo build --locked --release --example probe
python -X utf8 bench/check.py target/release/examples/probe.exe target/check-motion --motion
python -X utf8 bench/check_rate_control.py target/release/examples/probe.exe target/check-rate
```

`hardware-test` 会实际开启编码器并检查异会话拒绝、非 NVIDIA 适配器、取消重开、尾包、时间戳、导出设备主动销毁和另一个会话的存活。探针用 GPU 生成 3840×2160、60 fps 的色条与逐帧二进制计数。加上 `--motion` 后，测量带以外的区域显示移动图案。生产进程退出后才由独立进程无重编码封装并解码检查。逐帧校验时间戳、计数及 16 处 YUV 值，保留每帧的取样值。探针中的帧率包含 GPU 生成画面、压缩、写入和排空，不含加载、封装及独立解码，也不代表完整工程速度。

`check_rate_control.py` 使用同一段 24 帧的 960×540 动态图案，核对两种 VBR、CQ 边界、解码亮度偏差及恒定码率的字节一致性。加上 `--prior 旧探针路径` 可同时比较改动前的实际程序。

## 依赖来源

`vendor/nvEncodeAPI.h` 取自 [FFmpeg nv-codec-headers n13.0.19.1](https://github.com/FFmpeg/nv-codec-headers/blob/n13.0.19.1/include/ffnvcodec/nvEncodeAPI.h)，保留 NVIDIA 版权及许可全文，仅删除文件末尾多余空行。原文件 SHA-256 为 `4fe4094541ef0f8a13249d97a8692dc5f835a6e9dd42eeadb3e2f7321d54dc7e`。接口约定见 [NVIDIA NVENC 编程指南](https://docs.nvidia.com/video-technologies/video-codec-sdk/13.0/nvenc-video-encoder-api-prog-guide/)。
