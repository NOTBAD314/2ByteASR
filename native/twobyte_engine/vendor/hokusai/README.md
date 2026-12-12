# hokusai（精简的随附副本）

libmypaint 笔刷引擎的纯 Rust 移植，给画笔图层（`crates/tb-paint`）画「印章」类笔刷用。

- 来源：<https://github.com/reearth/hokusai>，提交 `f7e998173c0e7427b95afe0b6947e3103da60f00`（2026-06-10，0.3.0）。
- 许可：MIT 或 Apache-2.0 任选，Copyright (c) Re:Earth and contributors；原文见 `LICENSE-MIT`、`LICENSE-APACHE`。
- `src/` 来自上游的 `crates/hokusai-core/src`，`src/myb.rs` 来自 `crates/hokusai-brush/src/lib.rs`，两个 crate 合成一个。

## 和上游不同的地方

| 改动 | 原因 |
| --- | --- |
| 去掉 `colorize`、`posterize`、`.myb` 写出、`HOKUSAI_TRACE_*` 调试输出、`finish_stroke`；光谱混色（`paint_mode`）只给会涂抹的笔刷用 | 用不到。不涂抹的笔刷按 2026-12-11 第一版的画法，旧笔画一个字节都不变 |
| 涂抹（`smudge*`）拆成两半（2026-12-11，`src/smudge.rs`）：`Smudge` 是排印章时就定下来的数值，`Bucket::load` 拿着画布（`trait Canvas`）按顺序取色、给印章上色 | 排印章不读画布，排好的笔画能缓存；读画布的部分由 `tb-paint` 在画的时候做。公式照 `stroke.rs` / `surface.rs` 原文 |
| 涂抹取色里的随机抽样改用（种子、第几个印章、第几次抽）算出；画布以外不取样 | 上游用 C 库的全局 `rand`，画出来和之前画过什么有关；越界的格子在图层里没有颜色可取 |
| `exp / ln / sin / cos / atan2 / hypot / pow` 走 `libm` crate（`src/math.rs`） | 系统数学库按 CPU 选实现，最后一位不同就可能让后面的印章全部错位 |
| 随机数加了一种来源 `BrushRng::counted`：由（种子、第几个印章、该印章第几次取数）直接算出 | 一笔画到一半和画完的前半段必须一样。libmypaint 的随机序列保留，对照参考图用 |
| `Dab` 多了 `event_fraction`；`BrushState` 多了 `barrel_rotation`、`dabs_left` | 书写效果要知道每个印章的时刻；笔杆旋转；限制印章总数 |
| `brushmodes.rs` 改成 `PreparedDab`，一次画一个 64×64 瓦片，边算遮罩边混色 | 瓦片由调用方管理并缓存。公式、取整位置不变 |
| `TiledSurface` 只剩 `draw_dab` | 同上 |

注释和代码风格照上游，方便以后对照更新。

## 怎么确认没改坏

`cargo test -p hokusai` 对照两组参考图，平均差不超过 0.5 / 255（上游公布的容差）：

- `tests/fixtures/`：上游自带的 9 张，由 C 库 libmypaint 画出；
- `tests/presets/`：`assets/brushes/` 里的每个预设各一张，由上面那个提交的**未修改**上游画出，笔迹和上游 `cargo xtask brush-pack-report` 的一样。

会涂抹的预设画在四种竖条（红、蓝、空、半透明黄）上，这样才看得出取色。

2026-12-11 两组的平均差都是 0.000。同一天把 mypaint-brushes 里全部 95 个会涂抹的预设对照了一遍（抽样改用 C 库那种随机数）：
92 个不超过 0.001；`Dieterle/Dissolver` 0.52、`Dieterle/WateryFlatbrush` 0.45（光谱混色反复取自己的颜色，末位误差会放大）；
`Dieterle/Posterizer` 13.3（用到没有移植的 `posterize`）。
