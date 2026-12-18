# 木偶动画核心包（puppet-core-pack）

## 这是什么

给立绘做木偶动画用的引擎：放图钉、让头发和衣摆摆动，网格跟着骨骼弯，分层角色的每一层各自移动、弯曲、变淡。它是一个通过标准输入输出说话的进程（协议第 4 版）：打开一份 `2bpuppet` 文档和它的贴图，按姿势（图钉拖到哪里、骨骼和每一层怎么动、整体怎么移动旋转缩放）用 ARAP 或 MLS 变形，画出一帧 BGRA 像素交回程序；骨骼的父子、IK、参数和表情不在这里算，程序（`twobyteasr/puppet`）算成矩阵送来；给出一段帧的姿势时，文档里的摆动链跟着木偶的动作甩动，引擎存下模拟的状态，按帧号画出任意一帧；也能用 `describe` 数出文档里有几个零件、网格、顶点、三角形、图钉和摆动链。

代码是 TypeScript，由 Node 24 直接运行（Node 自己去掉类型），没有 npm 依赖，也不打包成一个文件。只用能直接擦掉的类型写法：不用 `enum`、`namespace` 和构造函数参数属性；相对路径的 import 要写 `.ts` 后缀。引擎里的计算逐位确定（同样的输入在每台机器上给出同样的字节），规则由 `tests/source_rules.test.ts` 检查。

| 文件 | 做什么 |
| --- | --- |
| `engine/version.ts` | 引擎版本 `ENGINE_VERSION`、协议版本 `PROTOCOL`、能读的文档版本 `DOCUMENT_VERSION`。构建脚本从这里读版本号 |
| `engine/index.ts` | 入口：把标准输入切成行交给 `Session`，按顺序写回复和帧，标准输出满了就暂停读 |
| `engine/protocol.ts` | 协议本身：`Session`（打开的文档和它们的模拟、各个 op）、`LineReader`（切行、超长行）。读贴图文件在这里 |
| `engine/render.ts` | 文档 + 贴图 + 姿势 → 一帧 BGRA 字节，纯函数，不碰输入输出；图钉之后的形状、弯曲、蒙皮和零件矩阵也在这里；打开时检查摆动链和权重 |
| `engine/sim.ts` | 带摆动的帧：读 `sim`，按（文档、`key`、`fps`）存模拟的状态和检查点，算出这一帧要画的姿势 |
| `engine/physics.ts`、`engine/presets.ts`、`engine/noise.ts` | 摆动链的物理（纯函数）、七个预设和参数检查、风用的噪声 |
| `engine/errors.ts` | 错误码和带码的错误 |
| `engine/raster.ts` | 参考光栅化：三角形网格贴图画到画布上 |
| `engine/mesh.ts`、`engine/contour.ts` | 从贴图的透明度生成网格：找轮廓、简化、约束 Delaunay 三角剖分 |
| `engine/arap.ts`、`engine/linear.ts` | ARAP 变形和它用的稀疏线性求解 |
| `engine/mls.ts` | MLS 刚性变形 |
| `engine/det.ts` | 逐位确定的 sin、cos |
| `engine/png.ts` | PNG 解码 |
| `engine/vendor/` | 三个第三方包的源码（约束 Delaunay 用），来源、许可和改动见其中的 `README.md` |
| `tests/` | `node:test` 测试；`helpers.ts` 是测试共用的贴图、文档、带摆动链的木偶和它们的动作，以及像程序那样起引擎进程，`fixtures/` 是测试数据，都不进核心包 |

## 为什么不随主程序分发

不做木偶动画的人不该为它多下载、多占硬盘，启动时也不该多起一个进程。所以安装包清单 `packaging/2byteasr_main.spec` 不收 `puppet/`。用户在应用里要用时才单独下载这个包，装到模型目录的 `components/puppet-core-pack/<版本>/`，由应用自带的 Node（`tools/node`）运行。`tests/test_puppet_pack_build.py` 会检查安装包清单里没有 `puppet`。

## 怎么跑测试

引擎测试，在源码树根目录：

```
tools/node/node.exe --preserve-symlinks --preserve-symlinks-main --test "puppet/tests/*.test.ts"
```

源码树在网络共享上时要带这两个参数，否则 Node 解析真实路径会失败；在本地磁盘上可以不带。`package.json` 的 `test` 脚本是 `node --test tests/*.test.ts`，在 `puppet/` 里用程序自带的 Node 跑就是 `../tools/node/node.exe --test tests/*.test.ts`。Node 24 的 `--test` 不展开目录，写成 `--test tests/` 会把目录当文件加载而失败，所以要写匹配模式。

构建、可重复性、核心包内容齐全、锁覆盖、从压缩包启动引擎问 `hello`、从安装好的核心包启动引擎画出一帧，以及安装包不收 `puppet/`，都在 `tests/test_puppet_pack_build.py`；Python 这一侧怎么起引擎、读回复和帧在 `tests/test_puppet_engine_process.py`。跑法见[开发和测试](../docs/DEVELOPMENT.md)。没有 `tools/node` 时其中要用 Node 的各项会跳过。

## 怎么构建

```
python -X utf8 scripts/build_puppet_pack.py --out <目录>
```

在 `<目录>` 里产出两个文件：

- `puppet-core-pack-<版本>.zip`：`manifest.json`、`package.json`、`engine/` 下的每个文件（引擎的 `.ts`，第三方包的 `.js`、`.mjs`、`LICENSE` 和 `vendor/README.md`），以及 `LICENSES/`：`GPL-3.0.txt`（仓库根目录 `LICENSE` 的拷贝）、`delaunator.txt`、`constrainautor.txt`、`robust-predicates.txt`（`engine/vendor/` 里三个 `LICENSE` 的拷贝），`fdlibm.txt`（`engine/det.ts` 开头注释里 fdlibm 的版权声明，去掉注释符号）。`engine/` 里出现别的种类的文件时构建拒绝，免得引擎要 import 的文件悄悄漏打；`tests/` 不打包。`manifest.json` 是 `{"id", "version", "files": [{"path", "sha256", "size"}]}`，列出它自己以外的每个文件。`package.json` 由构建脚本生成，内容是 `{"license": "GPL-3.0-only", "name": "puppet-core-pack", "private": true, "type": "module", "version": 版本}`：有了它，引擎总按 ES 模块加载，不靠 Node 自己猜，安装目录上面哪一层放了别的 `package.json` 也不受影响（这个文件不是源码树里的 `puppet/package.json`）。其余文件按磁盘上的字节原样打包；成员按路径排序，时间固定为 1980-01-01，属性固定，不压缩（只存储），所以同一份源码两次构建，压缩包逐字节相同，和用哪个 Python、哪个版本的 zlib 构建无关。版本号必须是三段数字（如 `0.2.0`），否则构建拒绝，因为它会成为压缩包和安装文件夹的名字。
- `optional_components.local.json`：只含 `puppet-core-pack` 一条的锁覆盖，`archive.sources` 是本机这个压缩包的绝对路径，`entry_sha256` 是打进压缩包的那份 `engine/index.ts` 的哈希。把环境变量 `TWOBYTEASR_OPTIONAL_COMPONENTS_LOCK` 指到这个文件，应用就从本机文件安装，用于验收。

标准输出最后一行是 `{"archive": 路径, "size": 字节数, "sha256": 哈希}`。版本号只改 `engine/version.ts`。输出目录不要放在源码树里，临时构建放检出根目录的 `tmp/`。

## 协议第 4 版

标准输入每行一个 JSON 请求（一行最多 64 MiB，不算换行）；标准输出每行回一个 JSON，`render` 成功时回复那一行后面紧跟正好 `bytes` 个字节的帧；标准错误只写诊断。请求按到达顺序一个一个回答，空行不回。请求里的 `id`（数字或字符串）原样带回。标准输出写不进去时（一帧有好几 MB）引擎暂停读标准输入、不再回答，等它腾空再继续。标准输入关闭、回复都写完后进程以 0 退出。

```
→ {"id": 1, "op": "hello"}
← {"id": 1, "ok": true, "result": {"engine": "0.4.0", "protocol": 4, "formats": [1]}}
→ {"id": 2, "op": "describe", "document": {…2bpuppet…}}
← {"id": 2, "ok": true, "result": {"id": "…", "parts": 1, "meshes": 0, "vertices": 0, "triangles": 0, "pins": 0, "chains": 0, "presets": {"breeze": {…}, …}}}
→ {"id": 3, "op": "open", "doc": "a1b2…", "document": {…2bpuppet…}, "textures": [{"id": "t0", "path": "D:/…/t0.png", "sha256": "…"}]}
← {"id": 3, "ok": true, "result": {"doc": "a1b2…", "meshes": 1, "vertices": 240, "triangles": 410, "pins": 3}}
→ {"id": 4, "op": "render", "doc": "a1b2…", "width": 1920, "height": 1080, "pose": {"pins": {"hand": {"x": 410, "y": 300}}}, "deform": "arap"}
← {"id": 4, "ok": true, "result": {"width": 1920, "height": 1080, "format": "bgra8", "bytes": 8294400}}
← 8294400 个字节
→ {"id": 5, "op": "render", "doc": "a1b2…", "width": 1920, "height": 1080, "sim": {"key": "9f3c…", "fps": 30, "frame": 1800, "from": 1800, "poses": [{…}]}, "deform": "arap"}
← {"id": 5, "ok": false, "error": {"code": "need_poses", "message": "…", "from": 0}}
→ {"id": 6, "op": "step", "doc": "a1b2…", "sim": {"key": "9f3c…", "fps": 30, "frame": 1799, "from": 0, "poses": [{…}, …1800 个]}}
← {"id": 6, "ok": true, "result": {"frame": 1799}}
→ {"id": 7, "op": "render", "doc": "a1b2…", "width": 1920, "height": 1080, "sim": {"key": "9f3c…", "fps": 30, "frame": 1800, "from": 1800, "poses": [{…}]}, "deform": "arap"}
← {"id": 7, "ok": true, "result": {"width": 1920, "height": 1080, "format": "bgra8", "bytes": 8294400}}
← 8294400 个字节
→ {"id": 8, "op": "simulate", "doc": "a1b2…", "sim": {"key": "9f3c…", "fps": 30, "frame": 1801, "from": 1800, "poses": [{…}, {…}]}}
← {"id": 8, "ok": true, "result": {"from": 1800, "frame": 1801, "nodes": {"tip": [412.5, 301.25, 413.0, 300.5]}}}
→ {"id": 9, "op": "close", "doc": "a1b2…"}
← {"id": 9, "ok": true, "result": {"doc": "a1b2…", "closed": true}}
```

- `hello`：`formats` 是引擎能读的文档版本。
- `describe`：宽松地数文档里的东西，和第 1 版一样。`parts`、`meshes`、`pins`、`chains` 是对应数组的长度；`vertices` 是所有网格 `vertices` 里坐标对的总数，`triangles` 是所有网格 `triangles` 里三个一组的下标总数；缺的数组算 0。`presets` 是七个摆动预设的默认参数，按 `breeze`、`gale`、`long_hair`、`ahoge`、`skirt`、`breath`、`inertia` 的顺序，每个是 `{"stiffness", "damping", "gravity", "wind": {"strength", "direction", "frequency", "gust"}, "breath": {"period_s", "amplitude"}, "stretch", "falloff", "settle_s"}`（含义和范围写在 `engine/presets.ts` 开头）。
- `open`：`doc` 是调用方起的名字（非空字符串，程序用文档摘要）。`textures` 列出文档用到的每张贴图：`path` 必须是绝对路径，给了 `sha256`（64 位小写十六进制）就核对文件的 SHA-256；引擎自己读文件、解码 PNG，贴图大小要和文档登记的一样。成功后这份文档以 `doc` 的名字留在引擎里，同名的旧文档被替换（它的模拟一起丢掉）；失败时引擎里原有的不变。回复里 `meshes` 和 `pins` 是文档里网格和图钉的个数，`vertices`、`triangles` 是打开后各网格的顶点和三角形总数（生成的网格按生成结果算）。看得见的部件里有会动的图钉的网格，在这时就把 ARAP 求解器准备好（1.2 万顶点约 0.4 秒，2 万顶点约 1.3 秒），之后每帧只求解；准备失败不让 `open` 失败，第一次画到这个部件时回 `bad_document`。摆动链 `chains` 在这时检查：`kind` 是 `pins` 的链要 2 到 10 个同一张网格上的不同图钉，第一个是根（不模拟），其余必须是 `position` 或 `bend` 图钉；一个图钉最多被一条链带动，被带动的图钉不能当别的链的根；`seed` 是整数（默认 0）；`preset` 和 `params` 照 `engine/presets.ts`。`kind` 是 `bones` 的链收下不管（以后的阶段）。不符合的回 `bad_document`，写明 `chains` 和链的 id。不可见部件上的链合法，不模拟。零件、网格、骨骼和形状里第 4 版多读的东西见下面「骨骼、形状和分层」。
- `render`：画一帧，`width`、`height` 是像素（每边 1 到 8192，总数不超过 7680 × 4320），`deform` 是 `arap` 或 `mls`。帧是 BGRA，每通道 8 位，不预乘透明度，从最上一行开始。要么带 `pose`（和第 2 版一样，不算摆动，链都不管），要么带 `sim`（见下），两个都带是 `bad_request`。`pose` 是 `{"pins": {图钉 id: {"x", "y", "rotation"?, "scale"?}}, "root": {"x", "y", "rotation", "scale"}}`，两项都可以省：图钉的 `x`、`y` 是它在画布上要去的位置，没写到的图钉留在原处；`rotation`（弧度，屏幕上顺时针为正）和 `scale` 只有 `bend` 图钉在 ARAP 下用；`fixed` 图钉写了也不动。`root` 在最后，绕画布中心旋转缩放再平移。`pose` 还可以有 `parts`、`bones`、`shapes`，见下面「骨骼、形状和分层」。所有图钉都在原处、没有 `root` 时，画出来的就是没变形的立绘，逐字节相同。舞台 `stage` 铺满整帧。请求里写了 `"timings": true`（只认 `true`）时，回复的 `result` 多一项 `timings: {"solve_ms", "raster_ms", "bytes_ms"}`：引擎这一帧花在读姿势和变形、光栅化、转成字节上的毫秒数；带 `sim` 时还有 `sim_ms`，花在读 `sim` 的姿势和推进模拟上的毫秒数（引擎里的单调时钟量的，只用来报告，不影响画出来的任何字节）。不写时回复里没有 `timings`。
- `step`：`{"doc", "sim"}`，和 `render` 带 `sim` 的规则一样推进、留下状态，不画；回 `{"frame": N}`。很长的一段分几次送（每次最多 4096 个姿势）就用它。
- `simulate`：`{"doc", "sim"}`，规则一样（只是要的状态不同，见下）；回 `{"from": F, "frame": N, "nodes": {图钉 id: [x_F, y_F, x_F+1, y_F+1, …]}}`：每条开着的链上每个被模拟的图钉，在这次请求的每一帧画的时候用的位置（零件自己的空间，还没乘骨骼、`m` 和 `root`，和姿势里 `pins` 的 `x`、`y` 一个意思）。把这些数写进姿势、不带 `sim` 画，和带 `sim` 画逐字节相同，烘焙就这样做。
- `meshes`：`{"doc"}`；回 `{"meshes": {网格 id: {"vertices", "uvs", "triangles"}}}`：引擎给这份文档生成的网格（文档里自带顶点的不在内），写法和文档里存的网格一样。导出成别的软件的工程时要用（`twobyteasr/puppet/spine_export.py`）。
- `close`：忘掉这份文档和它的模拟，`closed` 说它原来在不在。

引擎最多同时留 8 份文档，再打开就丢掉最久没用过（打开、画、推进、模拟）的那份，连同它的模拟；对被丢掉的文档发请求回 `unknown_doc`，程序重新 `open` 即可。同样的文档、贴图、姿势、大小总给出同样的字节，和之前画过什么、按什么顺序画无关。语义的细节（网格怎么来、图钉绑定到哪个顶点、透明边）写在 `engine/render.ts` 开头，摆动怎么算写在 `engine/sim.ts` 和 `engine/physics.ts` 开头。

### 骨骼、形状和分层（第 4 版新增）

文档里多读这些，都可以没有；没有它们的文档、不带新键的姿势，画出来和第 3 版逐字节相同：

- 零件的 `opacity`（0 到 1，默认 1）和 `warp: {"cols", "rows"}`（弯曲网格的格数，各 1 到 32，默认 4 × 4）。
- `bones`：只读 `id`，最多 256 根，权重和姿势按它说话；骨骼在哪里、谁是父亲，引擎不看。
- 网格的 `weights: {"bones": [骨骼 id, …], "data": […]}`：只能配存着顶点的网格。`data` 按顶点一个接一个：被几根骨骼带着，再是这么多对（`bones` 里的序号, 权重）。权重不能是负的，引擎按每个顶点的总和摊匀；个数是 0 或权重全是 0 的顶点不跟骨骼走。`null` 就是没有。
- `shapes: [{"id", "mesh", "offsets": [dx, dy, …]}]`：存着顶点的网格，每个顶点一对位移。

姿势里多认三个键。矩阵是 `[a, b, c, d, tx, ty]`：`x' = a x + c y + tx`，`y' = b x + d y + ty`，画布像素。

```
"parts":  {零件 id: {"m": 矩阵, "opacity": 0.5, "order": 3, "warp": [dx, dy, …]}}   四项都可以省
"bones":  {骨骼 id: 矩阵}      蒙皮矩阵（现在的世界矩阵乘静止世界矩阵的逆）；没写到的在静止位置
"shapes": {形状 id: 权重}      没写到的是 0
```

- 一个顶点依次走：静止位置 → 图钉（ARAP 或 MLS）→ 加上每个形状的位移乘权重，加上 `warp` 在它静止位置的位移（格点之间双线性，零件方块以外按最近的边）→ 网格有权重、姿势又动了其中的骨骼时，乘上按权重混合的骨骼矩阵 → 零件的 `m` → `root`。
- `warp` 正好 `2 × (cols + 1) × (rows + 1)` 个数，先行后列。没有网格的零件这一帧改用细分的方块画（每个弯曲格至少 2 格，每边至少 8 格）；有网格的零件弯得多细看网格。
- `opacity`、`order` 是这一帧的值，直接换掉零件自己的。`opacity` 不大于 0 的零件不画；`order` 一样时按文档里的先后。不可见（`visible: false`）的零件写了也不画。
- 文档里没有的零件、骨骼、形状，个数不对的 `warp`，不是 6 个有限数字的矩阵，都是 `bad_pose`。

程序这一侧照同样的规则检查文档（`twobyteasr/puppet/document.py`），`tests/puppet_rig_cases.py` 的每一例都拿给两边对照（`tests/test_puppet_engine_parity.py`）。25 个零件、2850 个顶点、每个顶点 4 根骨骼的角色，1920 × 1080 一帧约 50 毫秒，其中顶点不到半毫秒，其余是光栅化（零件叠起来约 150 万像素）和转成字节。

### 带摆动的帧：`sim`

`"sim": {"key": 字符串, "fps": 30, "frame": N, "from": F, "poses": [第 F 帧的姿势, …, 第 N 帧的姿势], "off": [链 id, …]?}`

- `key`：调用方从片段的表演数据算出来的非空字符串。引擎按（打开的文档、`key`、`fps`）存一份模拟，并且相信：同一个 `key` 在每一帧给的姿势都一样。`off` 不在这个约定里：`off` 里的链照样每帧推进，`off` 只管画的时候用姿势还是用模拟出的位置，所以同一个 `key` 换了 `off`，画出来的仍然对。姿势一变（关键帧改了，烘焙也会改写关键帧），调用方就要换 `key`，否则画面会混着旧的状态。一份模拟只有一个往前推的状态：同一台引擎上两处用同一个 `key`、停在不同的帧上（复制或切开的片段）轮流来时，各自的下一帧都多一次 `need_poses` 来回，再从最近的检查点补推（间隔起初 30 帧）。
- `fps`：1 到 240 的有限数，可以不是整数。`frame`：0 到 100,000,000 的整数。`from`：0 到 `frame` 的整数。`poses` 正好 `frame − from + 1` 个，每个按 `pose` 的规则检查（不对是 `bad_pose`，`message` 写出第几帧）；超过 4096 个是 `too_large`。`off` 是这个片段关掉物理的链（文档里没有的 id 是 `bad_request`），关掉的链画成姿势给的样子。多了不认识的字段也是 `bad_request`。
- 画出来的是第 N 帧：第 N 帧的姿势，被模拟的图钉换成模拟出的位置。每一帧，每条链的节点「动画给的位置」是这一帧姿势里这个图钉的 `x`、`y`（没写到就是静止位置），依次套上这一帧里它那个顶点混合后的骨骼矩阵、零件的 `m` 和 `root`，得到目标；第 0 帧链在目标上，之后每帧从上一帧推进一步，再用同一串变换的逆换回零件自己的空间交给变形（`bend` 图钉的旋转和缩放仍取姿势里的；零件被压成一条线、逆变换不存在时画在姿势的位置）。所以动「整体」、根图钉，或者带着这一层的骨骼和零件，链会滞后、甩动。`warp` 和 `shapes` 不进模拟，只在画的时候加上去；前面那些帧的姿势因此只需要 `root`、`pins`、有链的零件的 `m` 和有链的网格用到的骨骼。链停在目标上睡着时，画出来和同样的姿势不带 `sim` 逐字节相同。

引擎为每份模拟留下最后算到的那一帧，和第 0 帧起每隔 30 帧一份检查点（超过 2048 份时隔一个丢一个、间隔加倍）；每份文档最多留 4 份模拟，再多就丢最久没用的。一份检查点每条链约占 0.9 KB（2 个节点）到 1.2 KB（10 个节点，Node 24 上量的）：30 fps 的 10 分钟片段从头播完约 600 份，每条链约 0.7 MB；一份模拟最多约 2048 份，每条链约 2.5 MB；再乘每份文档 4 份模拟、引擎 8 份文档。`render` 和 `step` 要引擎手里有第 `from − 1` 到第 `frame` 帧之间某一帧的状态（`from` 是 0 时总能从头算），取最靠后的那一帧往后推；`simulate` 要报这次每一帧的位置，所以要的是第 `from − 1` 或第 `from` 帧的状态。没有时回

```
{"id": …, "ok": false, "error": {"code": "need_poses", "message": "…", "from": S}}
```

不画、不推进。`S` 是引擎手里不晚于 `frame`（`simulate` 是不晚于 `from`）的最后一帧再加 1，什么都没有时是 0；调用方从第 `S` 帧起补齐姿势再发一次（超过 4096 个就先用 `step` 分段送）。顺着播放时每帧只送这一帧（`from` 等于 `frame`），不用多来回一次；播放器跳过了几帧（最多 30 帧）时，程序把跳过的帧的姿势一起送（`from` 是它上次画到或推进到的下一帧），也不用多来回。不管请求按什么顺序来，第 n 帧的状态总是从第 0 帧起同样一串推进的结果，所以画面和之前请求过什么无关。

出错时回 `{"id": 10, "ok": false, "error": {"code": "unknown_op", "message": "…"}}`，不跟帧。`message` 给人看，程序按 `code` 判断：

| `code` | 什么时候 | 回复里的 `id` |
| --- | --- | --- |
| `bad_request` | 一行不是 JSON、不是对象、没有 `op`，或超过 64 MiB（这一行剩下的部分不读，下一行照常回答） | `null` |
| `bad_request` | 请求的形状不对：缺 `doc`、`textures` 不是列表、贴图项缺 `id` 或 `path`、`sha256` 不是 64 位小写十六进制、同一贴图列两次、`width` 或 `height` 不是整数、`deform` 不认识、`render` 同时带 `pose` 和 `sim`、`step` 或 `simulate` 没带 `sim`、`sim` 的字段不对（见上）、`off` 里有文档没有的链 | 请求的 `id` |
| `unknown_op` | 不认识的 `op` | 请求的 `id` |
| `bad_document` | 文档不是 `2bpuppet`、`version` 不是正整数，或引擎画不了它（缺字段、引用不存在的 id、网格生成失败、两个图钉绑到同一个顶点、ARAP 解不了这些图钉、摆动链或权重不合规则）；`message` 写出是哪一节、哪个 id | 请求的 `id` |
| `newer_document` | 文档 `version` 比引擎能读的新（现在是大于 1） | 请求的 `id` |
| `bad_texture` | 贴图路径不是绝对路径、读不出来、SHA-256 不对、不是能解码的 PNG、大小和文档不符，或文档里没有这张贴图；`message` 写出贴图 id | 请求的 `id` |
| `unknown_doc` | 请求的 `doc` 没有打开，或已经被丢掉 | 请求的 `id` |
| `bad_pose` | 姿势形状不对：不认识的字段、文档里没有的图钉、零件、骨骼或形状、个数不对的 `warp` 或矩阵、不是有限数字（`sim` 里的写出第几帧） | 请求的 `id` |
| `too_large` | 帧的大小超出范围，`sim` 超过 4096 个姿势，或网格生成会超出上限：顶点超过 20000 个、轮廓超过 6666 条，或不简化（`simplify` 为 0）时轮廓角点超过 20000 个；后两项在简化之前就查，带噪点的透明度不会让引擎先算上半分钟 | 请求的 `id` |
| `need_poses` | `sim` 的姿势开始得太晚，引擎手里没有能接上的状态；`error` 里多一项 `from`，从那一帧起重发 | 请求的 `id` |
| `internal` | 引擎自己出了没料到的错（是缺陷，应当报告） | 请求的 `id` |
