# twobyte_engine：GPU 合成内核

用 Rust + wgpu 写的画面合成内核，经 PyO3 以 Python 模块 `twobyte_gpu` 的形式给应用用。它是可选件：模块没构建、加载不了或显卡不能用时，应用继续用原来的 QPainter 合成器，并在日志里写一行原因。

## 七个 crate

依赖只能从下往上，`tests/test_gpu_engine.py` 会检查。

| crate | 做什么 | 依赖 |
| --- | --- | --- |
| `tb-geom` | 矩阵、四元数、图层变换、摄像机投影、射线拾取、三套坐标系互转 | 只有 `glam` |
| `tb-scene` | 一帧画面的描述（图层、父子级、摄像机）、世界矩阵、2D/3D 分段 | `tb-geom`、`serde` |
| `tb-gpu` | wgpu 设备、纹理池、六种混合、离屏渲染与读回、窗口上屏 | 上面两个、`wgpu` |
| `tb-vector` | 形状图层：一帧 JSON 画成像素，路径效果、布尔、渐变、羽化，只用 CPU | `kurbo`、`tiny-skia`、`i_overlay`、`serde_json` |
| `tb-text` | 文字图层：字体登记、排版、逐字动画、描边与阴影，栅格化用 `tb-vector` 的，只用 CPU | `tb-vector`、`parley_engine`、`harfrust`、`skrifa` |
| `tb-paint` | 画笔图层：笔画数据画成像素，墨水笔和点刷、实时画的一笔、按块缓存，只用 CPU | `tb-vector`、`hokusai`（MyPaint 引擎的移植，拷在 `vendor/hokusai`）、`libm` |
| `tb-py` | Python 绑定（模块 `twobyte_gpu`） | 上面六个、`pyo3` |

## 构建和测试

需要 Rust 工具链（rustup）。在源码树根目录：

```
python -X utf8 scripts/build_native_engine.py          构建并自检
python -X utf8 scripts/build_native_engine.py --test   先跑 cargo test 再构建
python -X utf8 scripts/build_native_engine.py --check  只检查已有产物
```

产物放在 `native/twobyte_engine/artifacts/`（不入库）。没装 maturin 时脚本用 `uvx maturin`，不往应用的 Python 环境里装东西。Cargo 的中间产物有几个 GB，默认放在用户目录下的 `.twobyteasr-build/native-target`，用 `--target-dir` 或环境变量 `CARGO_TARGET_DIR` 改。

Mac 版由 `scripts/macos_build.py` 在打包时用同一个脚本构建（`--without-adapter`：构建机没有显卡也算通过）。

单独跑 Rust 测试：在本目录 `cargo test --workspace`。`tb-gpu` 的渲染测试用真实显卡；一块显卡都没有时会打印 skipped 并通过，设 `TB_GPU_TESTS_REQUIRED=1` 则改为失败。

Python 侧：`tests/test_gpu_engine.py`（加载、回退、与 QPainter 逐像素对照）、`tests/test_tb_vector_engine.py`（形状）、`tests/test_tb_text_engine.py`（文字）、`tests/test_gpu_viewport.py`（视图部件）、`scripts/verify_gpu_viewport_headed.py`（真实窗口）。

## 约定

- 长度是合成画面的像素，原点在左上角，X 向右、Y 向下、Z 指向屏幕里面（Z 越大离默认摄像机越远）。角度用度，绕 Z 轴正方向转是顺时针，和原来的 2D 图层一样。
- 图层矩阵：平移到位置 · 朝向四元数 · 绕 X · 绕 Y · 绕 Z · 缩放 · 平移到负锚点。
- 默认摄像机焦距 50mm、胶片宽 36mm，摆在刚好让 Z=0 平面与画布 1:1 的位置。所以只打开 3D、不动位置的图层，画面和 2D 时一样。
- 像素是预乘 alpha 的 BGRA，每通道 8 位，就是 Qt 的 `Format_ARGB32_Premultiplied`。混合在显示空间里算，公式照 QPainter（柔光连它的整数截断都照搬，不透明度也按它的 256 级截断取值），与 QPainter 的结果相差不超过 1/255。
- 关键帧、缓动、摆动、父子级绑定都由 Python 先算好，引擎只收当帧的结果（JSON），不自己解释曲线。
- 引擎的任何失败（包括显卡库内部 panic）在 Python 里都是 `twobyte_gpu.EngineError`。等待显卡的调用会释放 GIL。

## 查问题

- `cargo run -p tb-gpu --example adapters`（加 `-v` 看显卡库的调试日志）：列出每个后端能看到哪些显卡、默认会选哪块。
- 环境变量 `TWOBYTEASR_GPU_LOG=warn|info|debug`：导入模块时打开显卡库的日志，输出到 stderr。
- `TWOBYTEASR_COMPOSITOR=off|auto|software`：关掉、照常、强制用软件渲染器。`TWOBYTEASR_GPU_ADAPTER=名字片段`：指定显卡。`TWOBYTEASR_GPU_ENGINE=路径`：指定扩展模块文件。

已知的机器差异：有的驱动离屏渲染正常，但一把窗口交给它就失败，并且显卡库会因此把整个设备判为丢失（见过的一例：Hyper-V 显卡分区虚拟机里的 AMD 核显走 Vulkan）。所以「能不能直接上屏」每次运行只在一个一次性的设备上试一次（`gpu_engine.presents_to_windows`），不行就由 Qt 把读回的画面画出来。
