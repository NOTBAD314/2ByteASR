# 第三方源码：约束 Delaunay 三角剖分

`engine/mesh.ts` 用下面三个包做约束 Delaunay 三角剖分（用户 2026-12-10 同意引入）。文件从 npm 注册表的压缩包里取出，压缩包的 sha512 与注册表的 `dist.integrity` 核对过。这里只放文件本身：没有 `node_modules`，也不带这些包自己的 `package.json`。

| 包 | 版本 | 许可 | 压缩包 SHA-256 | 取的文件 |
| --- | --- | --- | --- | --- |
| `delaunator` | 5.1.0 | ISC（Mapbox） | `d4654ecf8da70c86c3d92805110e7c1cbac97332d6298e04f7572ff1352d81ee` | `index.js`、`LICENSE`，放在 `delaunator/` |
| `@kninnug/constrainautor` | 4.1.0 | ISC（Marco Gunnink） | `057c6f005ce53bfb3f7e8e35206e9a5db63ca23e5aa0970c7e57617f84068002` | `lib/Constrainautor.mjs`、`LICENSE`，放在 `constrainautor/`（去掉了 `lib/` 这一层） |
| `robust-predicates` | 3.0.3 | Unlicense | `54952e6a8c9e69e404f9be09bfb92a68482cf77702283399a44a689d67ba661c` | `esm/orient2d.js`、`esm/incircle.js`、`esm/util.js`、`LICENSE`，放在 `robust-predicates/`（保留 `esm/`） |

## 改了什么（只有这些）

1. `delaunator/index.js` 第 2 行：`const EPSILON = Math.pow(2, -52);` 改成 `const EPSILON = 2.220446049250313e-16;`。这个字面量正好等于 2 的负 52 次方，数值不变。
2. `delaunator/index.js` 第 5 行：`import {orient2d} from 'robust-predicates';` 改成 `import {orient2d} from '../robust-predicates/index.js';`。
3. `constrainautor/Constrainautor.mjs` 第 1 行：`import { incircle, orient2d } from 'robust-predicates';` 改成 `import { incircle, orient2d } from '../robust-predicates/index.js';`。
4. `constrainautor/Constrainautor.mjs` 第 113 行：`const U32NIL = 2 ** 32 - 1;` 改成 `const U32NIL = 4294967295;`，数值相同。
5. 新增 `robust-predicates/index.js`：不是那个包里的文件，只从 `esm/` 转出 `orient2d` 和 `incircle` 两个函数。

其余每个字节都和压缩包里的一样，换行是 LF。没有重新排版，没有删掉用不到的函数（例如 `orient2dfast`、`incirclefast`、`Constrainautor.delaunify`）。

改 1 和 4 是因为 `puppet/tests/source_rules.test.ts` 扫描 `engine/` 下的每个文件（递归，包括这个目录和本说明），不许出现幂函数调用和幂运算符；扫描器在这些文件里没有别的发现（delaunator 的一处注释里有个被禁的英文单词，注释先被去掉，不算）。

## 为什么结果在每台机器上都一样

三个文件只用加减乘除和 `Math.abs`、`floor`、`ceil`、`sqrt`、`min`、`max`，这些在 IEEE 754 下结果唯一。`delaunator` 的 `EDGE_STACK` 和 `robust-predicates` 的工作数组是模块级的、在调用之间复用，但每次调用都先写后读，输出只取决于输入。

## 换版本时

先读一遍新代码，再从注册表下载、核对 integrity，按上表取同样的文件，重做上面几处改动，最后更新这张表和改动清单，跑 `node --test` 里的 `source_rules.test.ts`、`contour.test.ts`、`mesh.test.ts`。
