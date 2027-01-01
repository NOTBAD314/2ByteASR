# 实际发行组件与许可材料目录

当前许可路线更新见 [GPL3_ROUTE.md](GPL3_ROUTE.md)。以下基线版本证据保留，不将旧包清单当作新候选逐文件验证。

版权字段仅展示可定位到组件专属授权前言或核对过的源文件头的声明，不代表穷尽全部权利人。通用许可起草者、字体例外和条约句子不作为组件权利人；未核实项保留状态，完整原文不裁剪。

基于品牌Setup `0d2796a1…c88878c`。本目录记录新补到源码树的材料，不表示旧Setup已含这些文件，也不代表发行兼容性已获批准。623条为分层记录（2026-10-13 补 0.7.0 新增 18 条：MCP 依赖链 17 个随包 Python 组件与日语 CTC 对齐模型；另 8 个原离线 wheel 组件同时进入主程序 PYZ；2026-10-17 补 mpv 的 Vulkan 运行库兜底，编号 624：0.7.5 发布线上的第 623 条是 pylatexenc，本文件还没有收入；2026-12-10 补 3D 合成内核 `twobyte_gpu` 静态链接的 74 个 Rust crate 与 Rust 标准库，编号 625–699，在文末由 `scripts/collect_native_engine_licenses.py` 生成的段落里），含重复依赖及未查明原生库。各项保持原审计证据等级。

A＝随源码分发；B＝实际Setup载荷（含离线wheel/实际附带开发包）；C＝首次准备下载；D＝用户另配；E＝仅开发。自有代码现采用GPL-3.0-only；独立第三方许可不变，旧禁售目标已经撤销。

原文完整内容/版权/NOTICE保留于链接文件；只有元数据的记录不提升为许可核实。源码与构建义务见[SOURCES.md](SOURCES.md)，模型见[MODELS.md](MODELS.md)，机器回执见[component-index.json](component-index.json)。

## 1. @babel/code-frame — 7.29.7

- 范围/位置：B；`renderer/node_modules/@babel/code-frame`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fcode-frame/7.29.7)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/code-frame/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_code-frame-7.29.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 2. @babel/compat-data — 7.29.7

- 范围/位置：B；`renderer/node_modules/@babel/compat-data`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fcompat-data/7.29.7)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/compat-data/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_compat-data-7.29.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 3. @babel/core — 7.29.7

- 范围/位置：B；`renderer/node_modules/@babel/core`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fcore/7.29.7)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/core/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_core-7.29.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 4. @babel/parser — 7.29.8

- 范围/位置：B；`renderer/node_modules/@babel/core/node_modules/@babel/parser`。
- 许可：MIT。组件版权声明：Copyright (C) 2012-2014 by various contributors (see AUTHORS)。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fparser/7.29.8)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/core/node_modules/@babel/parser/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_parser-7.29.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 5. @babel/types — 7.29.8

- 范围/位置：B；`renderer/node_modules/@babel/core/node_modules/@babel/types`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Ftypes/7.29.8)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/core/node_modules/@babel/types/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_types-7.29.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 6. semver — 6.3.1

- 范围/位置：B；`renderer/node_modules/@babel/core/node_modules/semver`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/semver/6.3.1)；[对应来源](https://github.com/npm/node-semver.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/core/node_modules/semver/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/semver-6.3.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 7. @babel/generator — 7.29.8

- 范围/位置：B；`renderer/node_modules/@babel/generator`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fgenerator/7.29.8)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/generator/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_generator-7.29.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 8. @babel/parser — 7.29.8

- 范围/位置：B；`renderer/node_modules/@babel/generator/node_modules/@babel/parser`。
- 许可：MIT。组件版权声明：Copyright (C) 2012-2014 by various contributors (see AUTHORS)。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fparser/7.29.8)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/generator/node_modules/@babel/parser/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_parser-7.29.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 9. @babel/types — 7.29.8

- 范围/位置：B；`renderer/node_modules/@babel/generator/node_modules/@babel/types`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Ftypes/7.29.8)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/generator/node_modules/@babel/types/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_types-7.29.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 10. @babel/helper-compilation-targets — 7.29.7

- 范围/位置：B；`renderer/node_modules/@babel/helper-compilation-targets`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fhelper-compilation-targets/7.29.7)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/helper-compilation-targets/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_helper-compilation-targets-7.29.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 11. semver — 6.3.1

- 范围/位置：B；`renderer/node_modules/@babel/helper-compilation-targets/node_modules/semver`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/semver/6.3.1)；[对应来源](https://github.com/npm/node-semver.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/helper-compilation-targets/node_modules/semver/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/semver-6.3.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 12. @babel/helper-globals — 7.29.7

- 范围/位置：B；`renderer/node_modules/@babel/helper-globals`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fhelper-globals/7.29.7)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/helper-globals/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_helper-globals-7.29.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 13. @babel/helper-module-imports — 7.29.7

- 范围/位置：B；`renderer/node_modules/@babel/helper-module-imports`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fhelper-module-imports/7.29.7)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/helper-module-imports/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_helper-module-imports-7.29.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 14. @babel/types — 7.29.8

- 范围/位置：B；`renderer/node_modules/@babel/helper-module-imports/node_modules/@babel/types`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Ftypes/7.29.8)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/helper-module-imports/node_modules/@babel/types/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_types-7.29.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 15. @babel/helper-module-transforms — 7.29.7

- 范围/位置：B；`renderer/node_modules/@babel/helper-module-transforms`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fhelper-module-transforms/7.29.7)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/helper-module-transforms/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_helper-module-transforms-7.29.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 16. @babel/helper-string-parser — 7.29.7

- 范围/位置：B；`renderer/node_modules/@babel/helper-string-parser`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fhelper-string-parser/7.29.7)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/helper-string-parser/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_helper-string-parser-7.29.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 17. @babel/helper-validator-identifier — 7.29.7

- 范围/位置：B；`renderer/node_modules/@babel/helper-validator-identifier`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fhelper-validator-identifier/7.29.7)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/helper-validator-identifier/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_helper-validator-identifier-7.29.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 18. @babel/helper-validator-option — 7.29.7

- 范围/位置：B；`renderer/node_modules/@babel/helper-validator-option`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fhelper-validator-option/7.29.7)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/helper-validator-option/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_helper-validator-option-7.29.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 19. @babel/helpers — 7.29.7

- 范围/位置：B；`renderer/node_modules/@babel/helpers`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors；Copyright (c) 2014-present, Facebook, Inc. (ONLY ./src/helpers/regenerator* files)。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fhelpers/7.29.7)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/helpers/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_helpers-7.29.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 20. @babel/types — 7.29.8

- 范围/位置：B；`renderer/node_modules/@babel/helpers/node_modules/@babel/types`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Ftypes/7.29.8)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/helpers/node_modules/@babel/types/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_types-7.29.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 21. @babel/parser — 7.24.1

- 范围/位置：B；`renderer/node_modules/@babel/parser`。
- 许可：MIT。组件版权声明：Copyright (C) 2012-2014 by various contributors (see AUTHORS)。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fparser/7.24.1)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/parser/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_parser-7.24.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 22. @babel/template — 7.29.7

- 范围/位置：B；`renderer/node_modules/@babel/template`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Ftemplate/7.29.7)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/template/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_template-7.29.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 23. @babel/parser — 7.29.8

- 范围/位置：B；`renderer/node_modules/@babel/template/node_modules/@babel/parser`。
- 许可：MIT。组件版权声明：Copyright (C) 2012-2014 by various contributors (see AUTHORS)。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fparser/7.29.8)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/template/node_modules/@babel/parser/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_parser-7.29.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 24. @babel/types — 7.29.8

- 范围/位置：B；`renderer/node_modules/@babel/template/node_modules/@babel/types`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Ftypes/7.29.8)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/template/node_modules/@babel/types/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_types-7.29.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 25. @babel/traverse — 7.29.8

- 范围/位置：B；`renderer/node_modules/@babel/traverse`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Ftraverse/7.29.8)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/traverse/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_traverse-7.29.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 26. @babel/parser — 7.29.8

- 范围/位置：B；`renderer/node_modules/@babel/traverse/node_modules/@babel/parser`。
- 许可：MIT。组件版权声明：Copyright (C) 2012-2014 by various contributors (see AUTHORS)。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Fparser/7.29.8)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/traverse/node_modules/@babel/parser/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_parser-7.29.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 27. @babel/types — 7.29.8

- 范围/位置：B；`renderer/node_modules/@babel/traverse/node_modules/@babel/types`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Ftypes/7.29.8)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/traverse/node_modules/@babel/types/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_types-7.29.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 28. @babel/types — 7.24.0

- 范围/位置：B；`renderer/node_modules/@babel/types`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-present Sebastian McKenzie and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/@babel%2Ftypes/7.24.0)；[对应来源](https://github.com/babel/babel.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@babel/types/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/babel_types-7.24.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 29. @esbuild/win32-x64 — 0.28.1

- 范围/位置：B；`renderer/node_modules/@esbuild/win32-x64`。
- 许可：MIT。组件版权声明：Copyright (c) 2020 Evan Wallace。
- 来源：[对应来源](https://registry.npmjs.org/@esbuild%2Fwin32-x64/0.28.1)；[对应来源](https://github.com/evanw/esbuild.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@esbuild/win32-x64/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/esbuild-0.28.1/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E；许可取自同版本esbuild主包；保留平台二进制来源与独立修改状态核查。。

## 30. @jridgewell/gen-mapping — 0.3.13

- 范围/位置：B；`renderer/node_modules/@jridgewell/gen-mapping`。
- 许可：MIT。组件版权声明：Copyright 2024 Justin Ridgewell <justin@ridgewell.name>。
- 来源：[对应来源](https://registry.npmjs.org/@jridgewell%2Fgen-mapping/0.3.13)；[对应来源](https://github.com/jridgewell/sourcemaps.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@jridgewell/gen-mapping/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/jridgewell_gen-mapping-0.3.13/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 31. @jridgewell/remapping — 2.3.5

- 范围/位置：B；`renderer/node_modules/@jridgewell/remapping`。
- 许可：MIT。组件版权声明：Copyright 2024 Justin Ridgewell <justin@ridgewell.name>。
- 来源：[对应来源](https://registry.npmjs.org/@jridgewell%2Fremapping/2.3.5)；[对应来源](https://github.com/jridgewell/sourcemaps.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@jridgewell/remapping/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/jridgewell_remapping-2.3.5/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 32. @jridgewell/resolve-uri — 3.1.2

- 范围/位置：B；`renderer/node_modules/@jridgewell/resolve-uri`。
- 许可：MIT。组件版权声明：Copyright 2019 Justin Ridgewell <jridgewell@google.com>。
- 来源：[对应来源](https://registry.npmjs.org/@jridgewell%2Fresolve-uri/3.1.2)；[对应来源](https://github.com/jridgewell/resolve-uri)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@jridgewell/resolve-uri/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/jridgewell_resolve-uri-3.1.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 33. @jridgewell/source-map — 0.3.11

- 范围/位置：B；`renderer/node_modules/@jridgewell/source-map`。
- 许可：MIT。组件版权声明：Copyright 2024 Justin Ridgewell <justin@ridgewell.name>。
- 来源：[对应来源](https://registry.npmjs.org/@jridgewell%2Fsource-map/0.3.11)；[对应来源](https://github.com/jridgewell/sourcemaps.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@jridgewell/source-map/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/jridgewell_source-map-0.3.11/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 34. @jridgewell/sourcemap-codec — 1.5.5

- 范围/位置：B；`renderer/node_modules/@jridgewell/sourcemap-codec`。
- 许可：MIT。组件版权声明：Copyright 2024 Justin Ridgewell <justin@ridgewell.name>。
- 来源：[对应来源](https://registry.npmjs.org/@jridgewell%2Fsourcemap-codec/1.5.5)；[对应来源](https://github.com/jridgewell/sourcemaps.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@jridgewell/sourcemap-codec/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/jridgewell_sourcemap-codec-1.5.5/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 35. @jridgewell/trace-mapping — 0.3.31

- 范围/位置：B；`renderer/node_modules/@jridgewell/trace-mapping`。
- 许可：MIT。组件版权声明：Copyright 2024 Justin Ridgewell <justin@ridgewell.name>。
- 来源：[对应来源](https://registry.npmjs.org/@jridgewell%2Ftrace-mapping/0.3.31)；[对应来源](https://github.com/jridgewell/sourcemaps.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@jridgewell/trace-mapping/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/jridgewell_trace-mapping-0.3.31/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 36. @mediabunny/aac-encoder — 1.50.8

- 范围/位置：B；`renderer/node_modules/@mediabunny/aac-encoder`。
- 许可：MPL-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@mediabunny%2Faac-encoder/1.50.8)；[对应来源](https://github.com/Vanilagy/mediabunny.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@mediabunny/aac-encoder/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/mediabunny_aac-encoder-1.50.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 37. @mediabunny/flac-encoder — 1.50.8

- 范围/位置：B；`renderer/node_modules/@mediabunny/flac-encoder`。
- 许可：MPL-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@mediabunny%2Fflac-encoder/1.50.8)；[对应来源](https://github.com/Vanilagy/mediabunny.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@mediabunny/flac-encoder/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/mediabunny_flac-encoder-1.50.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 38. @mediabunny/mp3-encoder — 1.50.8

- 范围/位置：B；`renderer/node_modules/@mediabunny/mp3-encoder`。
- 许可：MPL-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@mediabunny%2Fmp3-encoder/1.50.8)；[对应来源](https://github.com/Vanilagy/mediabunny.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@mediabunny/mp3-encoder/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/mediabunny_mp3-encoder-1.50.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 39. @module-federation/error-codes — 0.22.0

- 范围/位置：B；`renderer/node_modules/@module-federation/error-codes`。
- 许可：MIT。组件版权声明：Copyright (c) 2020 ScriptedAlchemy LLC (Zack Jackson) Zhou Shaw (zhouxiao)。
- 来源：[对应来源](https://registry.npmjs.org/@module-federation%2Ferror-codes/0.22.0)；[对应来源](https://github.com/module-federation/core.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@module-federation/error-codes/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/module-federation_error-codes-0.22.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 40. @module-federation/runtime — 0.22.0

- 范围/位置：B；`renderer/node_modules/@module-federation/runtime`。
- 许可：MIT。组件版权声明：Copyright (c) 2023-present zhouxiao(zhoushaw)。
- 来源：[对应来源](https://registry.npmjs.org/@module-federation%2Fruntime/0.22.0)；[对应来源](https://github.com/module-federation/core.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@module-federation/runtime/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/module-federation_runtime-0.22.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 41. @module-federation/runtime-core — 0.22.0

- 范围/位置：B；`renderer/node_modules/@module-federation/runtime-core`。
- 许可：MIT。组件版权声明：Copyright (c) 2023-present zhouxiao(zhoushaw)。
- 来源：[对应来源](https://registry.npmjs.org/@module-federation%2Fruntime-core/0.22.0)；[对应来源](https://github.com/module-federation/core.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@module-federation/runtime-core/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/module-federation_runtime-core-0.22.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 42. @module-federation/runtime-tools — 0.22.0

- 范围/位置：B；`renderer/node_modules/@module-federation/runtime-tools`。
- 许可：MIT。组件版权声明：Copyright (c) 2023-present zhouxiao(zhoushaw)。
- 来源：[对应来源](https://registry.npmjs.org/@module-federation%2Fruntime-tools/0.22.0)；[对应来源](https://github.com/module-federation/core.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@module-federation/runtime-tools/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/module-federation_runtime-tools-0.22.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 43. @module-federation/sdk — 0.22.0

- 范围/位置：B；`renderer/node_modules/@module-federation/sdk`。
- 许可：MIT。组件版权声明：Copyright (c) 2023-present zhanghang(2heal1)。
- 来源：[对应来源](https://registry.npmjs.org/@module-federation%2Fsdk/0.22.0)；[对应来源](https://github.com/module-federation/core.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@module-federation/sdk/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/module-federation_sdk-0.22.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 44. @module-federation/webpack-bundler-runtime — 0.22.0

- 范围/位置：B；`renderer/node_modules/@module-federation/webpack-bundler-runtime`。
- 许可：MIT。组件版权声明：Copyright (c) 2023-present zhanghang(2heal1)。
- 来源：[对应来源](https://registry.npmjs.org/@module-federation%2Fwebpack-bundler-runtime/0.22.0)；[对应来源](https://github.com/module-federation/core.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@module-federation/webpack-bundler-runtime/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/module-federation_webpack-bundler-runtime-0.22.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 45. @remotion/bundler — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/bundler`。
- 许可：SEE LICENSE IN LICENSE.md。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fbundler/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/bundler)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/bundler/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/remotion_bundler-4.0.513/LICENSE.md)；[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 46. @remotion/captions — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/captions`。
- 许可：MIT。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fcaptions/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/captions)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/captions/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 47. @remotion/cli — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/cli`。
- 许可：SEE LICENSE IN LICENSE.md。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fcli/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/cli)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/cli/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/remotion_cli-4.0.513/LICENSE.md)；[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 48. @remotion/compositor-win32-x64-msvc — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/compositor-win32-x64-msvc`。
- 许可：元数据缺许可证。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fcompositor-win32-x64-msvc/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/compositor-win32-x64-msvc)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/compositor-win32-x64-msvc/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)；[config.yml](source-materials/remotion-4.0.513/splitter/.circleci/config.yml)；[build.yml](source-materials/remotion-4.0.513/splitter/.github/workflows/build.yml)；[Cargo.lock](source-materials/remotion-4.0.513/splitter/Cargo.lock)；[Cargo.toml](source-materials/remotion-4.0.513/splitter/Cargo.toml)；[Dockerfile](source-materials/remotion-4.0.513/splitter/Dockerfile)；[Dockerfile-aws](source-materials/remotion-4.0.513/splitter/Dockerfile-aws)；[README.md](source-materials/remotion-4.0.513/splitter/README.md)；[aac.patch](source-materials/remotion-4.0.513/splitter/aac.patch)；[build.rs](source-materials/remotion-4.0.513/splitter/build.rs)；[clean.mjs](source-materials/remotion-4.0.513/splitter/clean.mjs)；[compile-av1.mjs](source-materials/remotion-4.0.513/splitter/compile-av1.mjs)；[compile-fdkaac.mjs](source-materials/remotion-4.0.513/splitter/compile-fdkaac.mjs)；[compile-ffmpeg.mjs](source-materials/remotion-4.0.513/splitter/compile-ffmpeg.mjs)；[compile-libmp3lame.mjs](source-materials/remotion-4.0.513/splitter/compile-libmp3lame.mjs)；[compile-nvenc.mjs](source-materials/remotion-4.0.513/splitter/compile-nvenc.mjs)；[compile-opus.mjs](source-materials/remotion-4.0.513/splitter/compile-opus.mjs)；[compile-vpx.mjs](source-materials/remotion-4.0.513/splitter/compile-vpx.mjs)；[compile-x264.mjs](source-materials/remotion-4.0.513/splitter/compile-x264.mjs)；[compile-x265.mjs](source-materials/remotion-4.0.513/splitter/compile-x265.mjs)；[compile-zimg.mjs](source-materials/remotion-4.0.513/splitter/compile-zimg.mjs)；[const.mjs](source-materials/remotion-4.0.513/splitter/const.mjs)；[fdk-aac-free.patch](source-materials/remotion-4.0.513/splitter/fdk-aac-free.patch)；[fix-links.mjs](source-materials/remotion-4.0.513/splitter/fix-links.mjs)；[fix-linux-links.mjs](source-materials/remotion-4.0.513/splitter/fix-linux-links.mjs)；[get-from-docker.mjs](source-materials/remotion-4.0.513/splitter/get-from-docker.mjs)；[hevc_ps.patch](source-materials/remotion-4.0.513/splitter/hevc_ps.patch)；[main.rs](source-materials/remotion-4.0.513/splitter/main.rs)；[x265-api.patch](source-materials/remotion-4.0.513/splitter/x265-api.patch)；[zip.mjs](source-materials/remotion-4.0.513/splitter/zip.mjs)；[sys-SOURCE.md](source-materials/remotion-4.0.513/sys-SOURCE.md)；[remotion-Cargo.lock](source-materials/remotion-4.0.513/remotion-Cargo.lock)；[remotion-Cargo.toml](source-materials/remotion-4.0.513/remotion-Cargo.toml)；[remotion-compositor-build.ts](source-materials/remotion-4.0.513/remotion-compositor-build.ts)；[remotion-ffmpeg-license.mdx](source-materials/remotion-4.0.513/remotion-ffmpeg-license.mdx)；[ffmpeg-7.1.tar.xz](source-materials/remotion-4.0.513/ffmpeg-7.1.tar.xz)；[x265-419182243-source.tar.gz](source-materials/remotion-4.0.513/x265-419182243-source.tar.gz)；[x265-419182243-COPYING.txt](source-materials/remotion-4.0.513/x265-419182243-COPYING.txt)；[x264-source.tar.bz2](source-materials/pyav-17.1.0/x264-source.tar.bz2)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E；compositor实际avcodec内嵌x264 r3222 b35605a、x265 3.4+28-419182243；对应基础源码已补，Windows预编译库构建参数/补丁与fdk-aac-free原文尚未闭合；不能与PyAV的x264矛盾混写。。

## 49. @remotion/licensing — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/licensing`。
- 许可：MIT。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Flicensing/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/licensing)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/licensing/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 50. @remotion/media-parser — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/media-parser`。
- 许可：Remotion License https://remotion.dev/license。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fmedia-parser/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/media-parser)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/media-parser/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 51. @remotion/media-utils — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/media-utils`。
- 许可：MIT。组件版权声明：Copyright (c) 2021 JonnyBurger；Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fmedia-utils/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/media-utils)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/media-utils/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/remotion_media-utils-4.0.513/LICENSE.md)；[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 52. @remotion/player — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/player`。
- 许可：SEE LICENSE IN LICENSE.md。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fplayer/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/player)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/player/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/remotion_player-4.0.513/LICENSE.md)；[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 53. @remotion/renderer — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/renderer`。
- 许可：SEE LICENSE IN LICENSE.md。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Frenderer/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/renderer)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/renderer/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/remotion_renderer-4.0.513/LICENSE.md)；[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 54. @remotion/streaming — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/streaming`。
- 许可：MIT。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fstreaming/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/streaming)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/streaming/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 55. @remotion/studio — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/studio`。
- 许可：MIT。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fstudio/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/studio)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/studio/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 56. @remotion/studio-codemods — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/studio-codemods`。
- 许可：MIT。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fstudio-codemods/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/studio-codemods)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/studio-codemods/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 57. @remotion/studio-protocol — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/studio-protocol`。
- 许可：Remotion License。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fstudio-protocol/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/studio-protocol)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/studio-protocol/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 58. @remotion/studio-server — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/studio-server`。
- 许可：MIT。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fstudio-server/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/studio-server)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/studio-server/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 59. @remotion/studio-shared — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/studio-shared`。
- 许可：MIT。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fstudio-shared/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/studio-shared)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/studio-shared/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 60. @remotion/timeline-utils — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/timeline-utils`。
- 许可：MIT。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Ftimeline-utils/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/timeline-utils)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/timeline-utils/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 61. @remotion/web-renderer — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/web-renderer`。
- 许可：SEE LICENSE IN LICENSE.md。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fweb-renderer/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/web-renderer)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/web-renderer/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/remotion_web-renderer-4.0.513/LICENSE.md)；[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 62. @remotion/zod-types — 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/zod-types`。
- 许可：MIT。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/@remotion%2Fzod-types/4.0.513)；[对应来源](https://github.com/remotion-dev/remotion/tree/main/packages/zod-types)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@remotion/zod-types/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 63. @rspack/binding — 1.7.11

- 范围/位置：B；`renderer/node_modules/@rspack/binding`。
- 许可：MIT。组件版权声明：Copyright (c) 2022-present Bytedance, Inc. and its affiliates.。
- 来源：[对应来源](https://registry.npmjs.org/@rspack%2Fbinding/1.7.11)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@rspack/binding/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/rspack_binding-1.7.11/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 64. @rspack/binding-win32-x64-msvc — 1.7.11

- 范围/位置：B；`renderer/node_modules/@rspack/binding-win32-x64-msvc`。
- 许可：MIT。组件版权声明：Copyright (c) 2022-present Bytedance Inc and its affiliates.。
- 来源：[对应来源](https://registry.npmjs.org/@rspack%2Fbinding-win32-x64-msvc/1.7.11)；[对应来源](https://github.com/web-infra-dev/rspack)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@rspack/binding-win32-x64-msvc/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/rspack_binding-win32-x64-msvc-1.7.11/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 65. @rspack/core — 1.7.11

- 范围/位置：B；`renderer/node_modules/@rspack/core`。
- 许可：MIT。组件版权声明：Copyright (c) 2022-present Bytedance, Inc. and its affiliates.。
- 来源：[对应来源](https://registry.npmjs.org/@rspack%2Fcore/1.7.11)；[对应来源](https://github.com/web-infra-dev/rspack)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@rspack/core/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/rspack_core-1.7.11/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 66. @swc/types — 0.1.25

- 范围/位置：B；`renderer/node_modules/@rspack/core/compiled/@swc/types`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@swc%2Ftypes/0.1.25)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@rspack/core/compiled/@swc/types/package.json`。
- 完整原文及现有材料：[license](materials/npm/swc_types-0.1.25/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 67. browserslist-load-config — 1.0.1

- 范围/位置：B；`renderer/node_modules/@rspack/core/compiled/browserslist-load-config`。
- 许可：MIT。组件版权声明：Copyright (c) 2024 Rspack Contrib。
- 来源：[对应来源](https://registry.npmjs.org/browserslist-load-config/1.0.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@rspack/core/compiled/browserslist-load-config/package.json`。
- 完整原文及现有材料：[license](materials/npm/browserslist-load-config-1.0.1/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 68. tinypool — 1.1.1

- 范围/位置：B；`renderer/node_modules/@rspack/core/compiled/tinypool`。
- 许可：MIT。组件版权声明：Copyright (c) 2020 James M Snell and the Piscina contributors。
- 来源：[对应来源](https://registry.npmjs.org/tinypool/1.1.1)；[对应来源](https://github.com/tinylibs/tinypool.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@rspack/core/compiled/tinypool/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/tinypool-1.1.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 69. watchpack — 2.4.4

- 范围/位置：B；`renderer/node_modules/@rspack/core/compiled/watchpack`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/watchpack/2.4.4)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@rspack/core/compiled/watchpack/package.json`。
- 完整原文及现有材料：[license](materials/npm/watchpack-2.4.4/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 70. webpack-sources — 3.3.3

- 范围/位置：B；`renderer/node_modules/@rspack/core/compiled/webpack-sources`。
- 许可：MIT。组件版权声明：Copyright (c) 2017 JS Foundation and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/webpack-sources/3.3.3)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@rspack/core/compiled/webpack-sources/package.json`。
- 完整原文及现有材料：[license](materials/npm/webpack-sources-3.3.3/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 71. @rspack/lite-tapable — 1.1.0

- 范围/位置：B；`renderer/node_modules/@rspack/lite-tapable`。
- 许可：MIT。组件版权声明：Copyright (c) 2022-present Bytedance, Inc. and its affiliates.。
- 来源：[对应来源](https://registry.npmjs.org/@rspack%2Flite-tapable/1.1.0)；[对应来源](https://github.com/rspack-contrib/rspack-lite-tapable)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@rspack/lite-tapable/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/rspack_lite-tapable-1.1.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 72. @rspack/plugin-react-refresh — 1.6.1

- 范围/位置：B；`renderer/node_modules/@rspack/plugin-react-refresh`。
- 许可：MIT。组件版权声明：Copyright (c) 2022-present Bytedance, Inc. and its affiliates.。
- 来源：[对应来源](https://registry.npmjs.org/@rspack%2Fplugin-react-refresh/1.6.1)；[对应来源](https://github.com/rstackjs/rspack-plugin-react-refresh)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@rspack/plugin-react-refresh/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/rspack_plugin-react-refresh-1.6.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 73. @svgr/babel-plugin-add-jsx-attribute — 8.0.0

- 范围/位置：B；`renderer/node_modules/@svgr/babel-plugin-add-jsx-attribute`。
- 许可：MIT。组件版权声明：Copyright 2017 Smooth Code。
- 来源：[对应来源](https://registry.npmjs.org/@svgr%2Fbabel-plugin-add-jsx-attribute/8.0.0)；[对应来源](https://github.com/gregberge/svgr/tree/main/packages/babel-plugin-add-jsx-attribute)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@svgr/babel-plugin-add-jsx-attribute/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/svgr_babel-plugin-add-jsx-attribute-8.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 74. @svgr/babel-plugin-remove-jsx-attribute — 8.0.0

- 范围/位置：B；`renderer/node_modules/@svgr/babel-plugin-remove-jsx-attribute`。
- 许可：MIT。组件版权声明：Copyright 2017 Smooth Code。
- 来源：[对应来源](https://registry.npmjs.org/@svgr%2Fbabel-plugin-remove-jsx-attribute/8.0.0)；[对应来源](https://github.com/gregberge/svgr/tree/main/packages/babel-plugin-remove-jsx-attribute)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@svgr/babel-plugin-remove-jsx-attribute/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/svgr_babel-plugin-remove-jsx-attribute-8.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 75. @svgr/babel-plugin-remove-jsx-empty-expression — 8.0.0

- 范围/位置：B；`renderer/node_modules/@svgr/babel-plugin-remove-jsx-empty-expression`。
- 许可：MIT。组件版权声明：Copyright 2017 Smooth Code。
- 来源：[对应来源](https://registry.npmjs.org/@svgr%2Fbabel-plugin-remove-jsx-empty-expression/8.0.0)；[对应来源](https://github.com/gregberge/svgr/tree/main/packages/babel-plugin-remove-jsx-empty-expression)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@svgr/babel-plugin-remove-jsx-empty-expression/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/svgr_babel-plugin-remove-jsx-empty-expression-8.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 76. @svgr/babel-plugin-replace-jsx-attribute-value — 8.0.0

- 范围/位置：B；`renderer/node_modules/@svgr/babel-plugin-replace-jsx-attribute-value`。
- 许可：MIT。组件版权声明：Copyright 2017 Smooth Code。
- 来源：[对应来源](https://registry.npmjs.org/@svgr%2Fbabel-plugin-replace-jsx-attribute-value/8.0.0)；[对应来源](https://github.com/gregberge/svgr/tree/main/packages/babel-plugin-replace-jsx-attribute-value)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@svgr/babel-plugin-replace-jsx-attribute-value/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/svgr_babel-plugin-replace-jsx-attribute-value-8.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 77. @svgr/babel-plugin-svg-dynamic-title — 8.0.0

- 范围/位置：B；`renderer/node_modules/@svgr/babel-plugin-svg-dynamic-title`。
- 许可：MIT。组件版权声明：Copyright 2017 Smooth Code。
- 来源：[对应来源](https://registry.npmjs.org/@svgr%2Fbabel-plugin-svg-dynamic-title/8.0.0)；[对应来源](https://github.com/gregberge/svgr/tree/main/packages/babel-plugin-svg-dynamic-title)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@svgr/babel-plugin-svg-dynamic-title/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/svgr_babel-plugin-svg-dynamic-title-8.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 78. @svgr/babel-plugin-svg-em-dimensions — 8.0.0

- 范围/位置：B；`renderer/node_modules/@svgr/babel-plugin-svg-em-dimensions`。
- 许可：MIT。组件版权声明：Copyright 2017 Smooth Code。
- 来源：[对应来源](https://registry.npmjs.org/@svgr%2Fbabel-plugin-svg-em-dimensions/8.0.0)；[对应来源](https://github.com/gregberge/svgr/tree/main/packages/babel-plugin-svg-em-dimensions)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@svgr/babel-plugin-svg-em-dimensions/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/svgr_babel-plugin-svg-em-dimensions-8.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 79. @svgr/babel-plugin-transform-react-native-svg — 8.1.0

- 范围/位置：B；`renderer/node_modules/@svgr/babel-plugin-transform-react-native-svg`。
- 许可：MIT。组件版权声明：Copyright 2017 Smooth Code。
- 来源：[对应来源](https://registry.npmjs.org/@svgr%2Fbabel-plugin-transform-react-native-svg/8.1.0)；[对应来源](https://github.com/gregberge/svgr/tree/main/packages/babel-plugin-transform-react-native-svg)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@svgr/babel-plugin-transform-react-native-svg/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/svgr_babel-plugin-transform-react-native-svg-8.1.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 80. @svgr/babel-plugin-transform-svg-component — 8.0.0

- 范围/位置：B；`renderer/node_modules/@svgr/babel-plugin-transform-svg-component`。
- 许可：MIT。组件版权声明：Copyright 2017 Smooth Code。
- 来源：[对应来源](https://registry.npmjs.org/@svgr%2Fbabel-plugin-transform-svg-component/8.0.0)；[对应来源](https://github.com/gregberge/svgr/tree/main/packages/babel-plugin-transform-svg-component)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@svgr/babel-plugin-transform-svg-component/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/svgr_babel-plugin-transform-svg-component-8.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 81. @svgr/babel-preset — 8.1.0

- 范围/位置：B；`renderer/node_modules/@svgr/babel-preset`。
- 许可：MIT。组件版权声明：Copyright 2017 Smooth Code。
- 来源：[对应来源](https://registry.npmjs.org/@svgr%2Fbabel-preset/8.1.0)；[对应来源](https://github.com/gregberge/svgr/tree/main/packages/babel-preset)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@svgr/babel-preset/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/svgr_babel-preset-8.1.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 82. @svgr/core — 8.1.0

- 范围/位置：B；`renderer/node_modules/@svgr/core`。
- 许可：MIT。组件版权声明：Copyright 2017 Smooth Code。
- 来源：[对应来源](https://registry.npmjs.org/@svgr%2Fcore/8.1.0)；[对应来源](https://github.com/gregberge/svgr/tree/main/packages/core)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@svgr/core/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/svgr_core-8.1.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 83. @svgr/hast-util-to-babel-ast — 8.0.0

- 范围/位置：B；`renderer/node_modules/@svgr/hast-util-to-babel-ast`。
- 许可：MIT。组件版权声明：Copyright 2017 Smooth Code。
- 来源：[对应来源](https://registry.npmjs.org/@svgr%2Fhast-util-to-babel-ast/8.0.0)；[对应来源](https://github.com/gregberge/svgr/tree/main/packages/hast-util-to-babel-ast)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@svgr/hast-util-to-babel-ast/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/svgr_hast-util-to-babel-ast-8.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 84. @svgr/plugin-jsx — 8.1.0

- 范围/位置：B；`renderer/node_modules/@svgr/plugin-jsx`。
- 许可：MIT。组件版权声明：Copyright 2017 Smooth Code。
- 来源：[对应来源](https://registry.npmjs.org/@svgr%2Fplugin-jsx/8.1.0)；[对应来源](https://github.com/gregberge/svgr/tree/main/packages/plugin-jsx)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@svgr/plugin-jsx/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/svgr_plugin-jsx-8.1.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 85. @types/dom-mediacapture-transform — 0.1.12

- 范围/位置：B；`renderer/node_modules/@types/dom-mediacapture-transform`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@types%2Fdom-mediacapture-transform/0.1.12)；[对应来源](https://github.com/DefinitelyTyped/DefinitelyTyped.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@types/dom-mediacapture-transform/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/types_dom-mediacapture-transform-0.1.12/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 86. @types/dom-webcodecs — 0.1.13

- 范围/位置：B；`renderer/node_modules/@types/dom-webcodecs`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@types%2Fdom-webcodecs/0.1.13)；[对应来源](https://github.com/DefinitelyTyped/DefinitelyTyped.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@types/dom-webcodecs/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/types_dom-webcodecs-0.1.13/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 87. @types/eslint — 9.6.1

- 范围/位置：B；`renderer/node_modules/@types/eslint`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@types%2Feslint/9.6.1)；[对应来源](https://github.com/DefinitelyTyped/DefinitelyTyped.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@types/eslint/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/types_eslint-9.6.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 88. @types/eslint-scope — 3.7.7

- 范围/位置：B；`renderer/node_modules/@types/eslint-scope`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@types%2Feslint-scope/3.7.7)；[对应来源](https://github.com/DefinitelyTyped/DefinitelyTyped.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@types/eslint-scope/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/types_eslint-scope-3.7.7/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 89. @types/estree — 1.0.9

- 范围/位置：B；`renderer/node_modules/@types/estree`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@types%2Festree/1.0.9)；[对应来源](https://github.com/DefinitelyTyped/DefinitelyTyped.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@types/estree/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/types_estree-1.0.9/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 90. @types/json-schema — 7.0.15

- 范围/位置：B；`renderer/node_modules/@types/json-schema`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@types%2Fjson-schema/7.0.15)；[对应来源](https://github.com/DefinitelyTyped/DefinitelyTyped.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@types/json-schema/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/types_json-schema-7.0.15/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 91. @types/node — 26.2.0

- 范围/位置：B；`renderer/node_modules/@types/node`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@types%2Fnode/26.2.0)；[对应来源](https://github.com/DefinitelyTyped/DefinitelyTyped.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@types/node/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/types_node-26.2.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 92. @types/react — 19.2.18

- 范围/位置：B；`renderer/node_modules/@types/react`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@types%2Freact/19.2.18)；[对应来源](https://github.com/DefinitelyTyped/DefinitelyTyped.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@types/react/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/types_react-19.2.18/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 93. @webassemblyjs/ast — 1.14.1

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/ast`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fast/1.14.1)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/ast/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_ast-1.14.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 94. @webassemblyjs/floating-point-hex-parser — 1.13.2

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/floating-point-hex-parser`。
- 许可：MIT。组件版权声明：Copyright (c) 2017 Mauro Bringolf。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Ffloating-point-hex-parser/1.13.2)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/floating-point-hex-parser/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_floating-point-hex-parser-1.13.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 95. @webassemblyjs/helper-api-error — 1.13.2

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/helper-api-error`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fhelper-api-error/1.13.2)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/helper-api-error/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_helper-api-error-1.13.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 96. @webassemblyjs/helper-buffer — 1.14.1

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/helper-buffer`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fhelper-buffer/1.14.1)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/helper-buffer/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_helper-buffer-1.14.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 97. @webassemblyjs/helper-numbers — 1.13.2

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/helper-numbers`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fhelper-numbers/1.13.2)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/helper-numbers/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_helper-numbers-1.13.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 98. @webassemblyjs/helper-wasm-bytecode — 1.13.2

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/helper-wasm-bytecode`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fhelper-wasm-bytecode/1.13.2)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/helper-wasm-bytecode/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_helper-wasm-bytecode-1.13.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 99. @webassemblyjs/helper-wasm-section — 1.14.1

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/helper-wasm-section`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fhelper-wasm-section/1.14.1)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/helper-wasm-section/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_helper-wasm-section-1.14.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 100. @webassemblyjs/ieee754 — 1.13.2

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/ieee754`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fieee754/1.13.2)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/ieee754/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_ieee754-1.13.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 101. @webassemblyjs/leb128 — 1.13.2

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/leb128`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fleb128/1.13.2)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/leb128/package.json`。
- 完整原文及现有材料：[LICENSE.txt](materials/npm/webassemblyjs_leb128-1.13.2/LICENSE.txt)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 102. @webassemblyjs/utf8 — 1.13.2

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/utf8`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Futf8/1.13.2)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/utf8/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_utf8-1.13.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 103. @webassemblyjs/wasm-edit — 1.14.1

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/wasm-edit`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fwasm-edit/1.14.1)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/wasm-edit/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_wasm-edit-1.14.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 104. @webassemblyjs/wasm-gen — 1.14.1

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/wasm-gen`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fwasm-gen/1.14.1)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/wasm-gen/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_wasm-gen-1.14.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 105. @webassemblyjs/wasm-opt — 1.14.1

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/wasm-opt`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fwasm-opt/1.14.1)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/wasm-opt/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_wasm-opt-1.14.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 106. @webassemblyjs/wasm-parser — 1.14.1

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/wasm-parser`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fwasm-parser/1.14.1)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/wasm-parser/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_wasm-parser-1.14.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 107. @webassemblyjs/wast-printer — 1.14.1

- 范围/位置：B；`renderer/node_modules/@webassemblyjs/wast-printer`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sven Sauleau <sven@sauleau.com>。
- 来源：[对应来源](https://registry.npmjs.org/@webassemblyjs%2Fwast-printer/1.14.1)；[对应来源](https://github.com/xtuc/webassemblyjs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@webassemblyjs/wast-printer/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webassemblyjs_wast-printer-1.14.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 108. @xtuc/ieee754 — 1.2.0

- 范围/位置：B；`renderer/node_modules/@xtuc/ieee754`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2008, Fair Oaks Labs, Inc.。
- 来源：[对应来源](https://registry.npmjs.org/@xtuc%2Fieee754/1.2.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@xtuc/ieee754/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/xtuc_ieee754-1.2.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 109. @xtuc/long — 4.2.2

- 范围/位置：B；`renderer/node_modules/@xtuc/long`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/@xtuc%2Flong/4.2.2)；[对应来源](https://github.com/dcodeIO/long.js.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/@xtuc/long/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/xtuc_long-4.2.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 110. acorn — 8.18.0

- 范围/位置：B；`renderer/node_modules/acorn`。
- 许可：MIT。组件版权声明：Copyright (C) 2012-2022 by various contributors (see AUTHORS)。
- 来源：[对应来源](https://registry.npmjs.org/acorn/8.18.0)；[对应来源](https://github.com/acornjs/acorn.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/acorn/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/acorn-8.18.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 111. acorn-import-phases — 1.0.4

- 范围/位置：B；`renderer/node_modules/acorn-import-phases`。
- 许可：MIT。组件版权声明：Copyright (c) 2025 Nicolò Ribaudo。
- 来源：[对应来源](https://registry.npmjs.org/acorn-import-phases/1.0.4)；[对应来源](https://github.com/nicolo-ribaudo/acorn-import-phases.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/acorn-import-phases/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/acorn-import-phases-1.0.4/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 112. ajv — 8.20.0

- 范围/位置：B；`renderer/node_modules/ajv`。
- 许可：MIT。组件版权声明：Copyright (c) 2015-2021 Evgeny Poberezkin。
- 来源：[对应来源](https://registry.npmjs.org/ajv/8.20.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/ajv/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/ajv-8.20.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 113. ajv-formats — 2.1.1

- 范围/位置：B；`renderer/node_modules/ajv-formats`。
- 许可：MIT。组件版权声明：Copyright (c) 2020 Evgeny Poberezkin。
- 来源：[对应来源](https://registry.npmjs.org/ajv-formats/2.1.1)；[对应来源](https://github.com/ajv-validator/ajv-formats.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/ajv-formats/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/ajv-formats-2.1.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 114. ajv-keywords — 5.1.0

- 范围/位置：B；`renderer/node_modules/ajv-keywords`。
- 许可：MIT。组件版权声明：Copyright (c) 2016 Evgeny Poberezkin。
- 来源：[对应来源](https://registry.npmjs.org/ajv-keywords/5.1.0)；[对应来源](https://github.com/epoberezkin/ajv-keywords.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/ajv-keywords/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/ajv-keywords-5.1.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 115. argparse — 2.0.1

- 范围/位置：B；`renderer/node_modules/argparse`。
- 许可：Python-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/argparse/2.0.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/argparse/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/argparse-2.0.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 116. ast-types — 0.16.1

- 范围/位置：B；`renderer/node_modules/ast-types`。
- 许可：MIT。组件版权声明：Copyright (c) 2013 Ben Newman <bn@cs.stanford.edu>。
- 来源：[对应来源](https://registry.npmjs.org/ast-types/0.16.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/ast-types/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/ast-types-0.16.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 117. baseline-browser-mapping — 2.11.15

- 范围/位置：B；`renderer/node_modules/baseline-browser-mapping`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/baseline-browser-mapping/2.11.15)；[对应来源](https://github.com/web-platform-dx/baseline-browser-mapping.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/baseline-browser-mapping/package.json`。
- 完整原文及现有材料：[LICENSE.txt](materials/npm/baseline-browser-mapping-2.11.15/LICENSE.txt)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 118. browserslist — 4.28.8

- 范围/位置：B；`renderer/node_modules/browserslist`。
- 许可：MIT。组件版权声明：Copyright 2014 Andrey Sitnik <andrey@sitnik.es> and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/browserslist/4.28.8)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/browserslist/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/browserslist-4.28.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 119. buffer-from — 1.1.2

- 范围/位置：B；`renderer/node_modules/buffer-from`。
- 许可：MIT。组件版权声明：Copyright (c) 2016, 2018 Linus Unnebäck。
- 来源：[对应来源](https://registry.npmjs.org/buffer-from/1.1.2)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/buffer-from/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/buffer-from-1.1.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 120. callsites — 3.1.0

- 范围/位置：B；`renderer/node_modules/callsites`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/callsites/3.1.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/callsites/package.json`。
- 完整原文及现有材料：[license](materials/npm/callsites-3.1.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 121. camelcase — 6.3.0

- 范围/位置：B；`renderer/node_modules/camelcase`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/camelcase/6.3.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/camelcase/package.json`。
- 完整原文及现有材料：[license](materials/npm/camelcase-6.3.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 122. caniuse-lite — 1.0.30001809

- 范围/位置：B；`renderer/node_modules/caniuse-lite`。
- 许可：CC-BY-4.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/caniuse-lite/1.0.30001809)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/caniuse-lite/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/caniuse-lite-1.0.30001809/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 123. chrome-trace-event — 1.0.4

- 范围/位置：B；`renderer/node_modules/chrome-trace-event`。
- 许可：MIT。组件版权声明：Copyright (c) 2015 Joyent Inc. All rights reserved.。
- 来源：[对应来源](https://registry.npmjs.org/chrome-trace-event/1.0.4)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/chrome-trace-event/package.json`。
- 完整原文及现有材料：[LICENSE.txt](materials/npm/chrome-trace-event-1.0.4/LICENSE.txt)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 124. commander — 2.20.3

- 范围/位置：B；`renderer/node_modules/commander`。
- 许可：MIT。组件版权声明：Copyright (c) 2011 TJ Holowaychuk <tj@vision-media.ca>。
- 来源：[对应来源](https://registry.npmjs.org/commander/2.20.3)；[对应来源](https://github.com/tj/commander.js.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/commander/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/commander-2.20.3/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 125. convert-source-map — 2.0.0

- 范围/位置：B；`renderer/node_modules/convert-source-map`。
- 许可：MIT。组件版权声明：Copyright 2013 Thorsten Lorenz.。
- 来源：[对应来源](https://registry.npmjs.org/convert-source-map/2.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/convert-source-map/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/convert-source-map-2.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 126. cosmiconfig — 8.3.6

- 范围/位置：B；`renderer/node_modules/cosmiconfig`。
- 许可：MIT。组件版权声明：Copyright (c) 2015 David Clark。
- 来源：[对应来源](https://registry.npmjs.org/cosmiconfig/8.3.6)；[对应来源](https://github.com/cosmiconfig/cosmiconfig.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/cosmiconfig/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/cosmiconfig-8.3.6/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 127. cross-spawn — 7.0.6

- 范围/位置：B；`renderer/node_modules/cross-spawn`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Made With MOXY Lda <hello@moxy.studio>。
- 来源：[对应来源](https://registry.npmjs.org/cross-spawn/7.0.6)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/cross-spawn/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/cross-spawn-7.0.6/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 128. css-loader — 7.1.4

- 范围/位置：B；`renderer/node_modules/css-loader`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/css-loader/7.1.4)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/css-loader/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/css-loader-7.1.4/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 129. semver — 7.8.5

- 范围/位置：B；`renderer/node_modules/css-loader/node_modules/semver`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/semver/7.8.5)；[对应来源](https://github.com/npm/node-semver.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/css-loader/node_modules/semver/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/semver-7.8.5/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 130. cssesc — 3.0.0

- 范围/位置：B；`renderer/node_modules/cssesc`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/cssesc/3.0.0)；[对应来源](https://github.com/mathiasbynens/cssesc.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/cssesc/package.json`。
- 完整原文及现有材料：[LICENSE-MIT.txt](materials/npm/cssesc-3.0.0/LICENSE-MIT.txt)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 131. csstype — 3.2.3

- 范围/位置：B；`renderer/node_modules/csstype`。
- 许可：MIT。组件版权声明：Copyright (c) 2017-2018 Fredrik Nicol。
- 来源：[对应来源](https://registry.npmjs.org/csstype/3.2.3)；[对应来源](https://github.com/frenic/csstype)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/csstype/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/csstype-3.2.3/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 132. debug — 4.4.3

- 范围/位置：B；`renderer/node_modules/debug`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-2017 TJ Holowaychuk <tj@vision-media.ca>；Copyright (c) 2018-2021 Josh Junon。
- 来源：[对应来源](https://registry.npmjs.org/debug/4.4.3)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/debug/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/debug-4.4.3/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 133. define-lazy-prop — 2.0.0

- 范围/位置：B；`renderer/node_modules/define-lazy-prop`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/define-lazy-prop/2.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/define-lazy-prop/package.json`。
- 完整原文及现有材料：[license](materials/npm/define-lazy-prop-2.0.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 134. dot-case — 3.0.4

- 范围/位置：B；`renderer/node_modules/dot-case`。
- 许可：MIT。组件版权声明：Copyright (c) 2014 Blake Embrey (hello@blakeembrey.com)。
- 来源：[对应来源](https://registry.npmjs.org/dot-case/3.0.4)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/dot-case/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/dot-case-3.0.4/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 135. dotenv — 17.3.1

- 范围/位置：B；`renderer/node_modules/dotenv`。
- 许可：BSD-2-Clause。组件版权声明：Copyright (c) 2015, Scott Motte。
- 来源：[对应来源](https://registry.npmjs.org/dotenv/17.3.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/dotenv/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/dotenv-17.3.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 136. electron-to-chromium — 1.5.411

- 范围/位置：B；`renderer/node_modules/electron-to-chromium`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/electron-to-chromium/1.5.411)；[对应来源](https://github.com/Kilian/electron-to-chromium.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/electron-to-chromium/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/electron-to-chromium-1.5.411/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 137. enhanced-resolve — 5.24.5

- 范围/位置：B；`renderer/node_modules/enhanced-resolve`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/enhanced-resolve/5.24.5)；[对应来源](https://github.com/webpack/enhanced-resolve.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/enhanced-resolve/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/enhanced-resolve-5.24.5/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 138. entities — 4.5.0

- 范围/位置：B；`renderer/node_modules/entities`。
- 许可：BSD-2-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/entities/4.5.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/entities/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/entities-4.5.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 139. error-ex — 1.3.4

- 范围/位置：B；`renderer/node_modules/error-ex`。
- 许可：MIT。组件版权声明：Copyright (c) 2015 JD Ballard。
- 来源：[对应来源](https://registry.npmjs.org/error-ex/1.3.4)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/error-ex/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/error-ex-1.3.4/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 140. error-stack-parser — 2.1.4

- 范围/位置：B；`renderer/node_modules/error-stack-parser`。
- 许可：MIT。组件版权声明：Copyright (c) 2017 Eric Wendelin and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/error-stack-parser/2.1.4)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/error-stack-parser/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/error-stack-parser-2.1.4/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 141. es-module-lexer — 2.3.2

- 范围/位置：B；`renderer/node_modules/es-module-lexer`。
- 许可：MIT。组件版权声明：Copyright (C) 2018-2022 Guy Bedford。
- 来源：[对应来源](https://registry.npmjs.org/es-module-lexer/2.3.2)；[对应来源](https://github.com/guybedford/es-module-lexer.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/es-module-lexer/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/es-module-lexer-2.3.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 142. esbuild — 0.28.1

- 范围/位置：B；`renderer/node_modules/esbuild`。
- 许可：MIT。组件版权声明：Copyright (c) 2020 Evan Wallace。
- 来源：[对应来源](https://registry.npmjs.org/esbuild/0.28.1)；[对应来源](https://github.com/evanw/esbuild.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/esbuild/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/esbuild-0.28.1/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 143. escalade — 3.2.0

- 范围/位置：B；`renderer/node_modules/escalade`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/escalade/3.2.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/escalade/package.json`。
- 完整原文及现有材料：[license](materials/npm/escalade-3.2.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 144. eslint-scope — 5.1.1

- 范围/位置：B；`renderer/node_modules/eslint-scope`。
- 许可：BSD-2-Clause。组件版权声明：Copyright (C) 2012-2013 Yusuke Suzuki (twitter: @Constellation) and other contributors.。
- 来源：[对应来源](https://registry.npmjs.org/eslint-scope/5.1.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/eslint-scope/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/eslint-scope-5.1.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 145. esprima — 4.0.1

- 范围/位置：B；`renderer/node_modules/esprima`。
- 许可：BSD-2-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/esprima/4.0.1)；[对应来源](https://github.com/jquery/esprima.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/esprima/package.json`。
- 完整原文及现有材料：[LICENSE.BSD](materials/npm/esprima-4.0.1/LICENSE.BSD)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 146. esrecurse — 4.3.0

- 范围/位置：B；`renderer/node_modules/esrecurse`。
- 许可：BSD-2-Clause。组件版权声明：Copyright (C) 2014 Yusuke Suzuki <utatane.tea@gmail.com>。
- 来源：[对应来源](https://registry.npmjs.org/esrecurse/4.3.0)；[对应来源](https://github.com/estools/esrecurse.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/esrecurse/package.json`。
- 完整原文及现有材料：[LICENSE-from-source-header.txt](materials/npm/esrecurse-4.3.0/LICENSE-from-source-header.txt)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 147. estraverse — 5.3.0

- 范围/位置：B；`renderer/node_modules/esrecurse/node_modules/estraverse`。
- 许可：BSD-2-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/estraverse/5.3.0)；[对应来源](http://github.com/estools/estraverse.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/esrecurse/node_modules/estraverse/package.json`。
- 完整原文及现有材料：[LICENSE.BSD](materials/npm/estraverse-5.3.0/LICENSE.BSD)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 148. estraverse — 4.3.0

- 范围/位置：B；`renderer/node_modules/estraverse`。
- 许可：BSD-2-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/estraverse/4.3.0)；[对应来源](http://github.com/estools/estraverse.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/estraverse/package.json`。
- 完整原文及现有材料：[LICENSE.BSD](materials/npm/estraverse-4.3.0/LICENSE.BSD)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 149. events — 3.3.0

- 范围/位置：B；`renderer/node_modules/events`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/events/3.3.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/events/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/events-3.3.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 150. execa — 5.1.1

- 范围/位置：B；`renderer/node_modules/execa`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/execa/5.1.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/execa/package.json`。
- 完整原文及现有材料：[license](materials/npm/execa-5.1.1/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 151. fast-deep-equal — 3.1.3

- 范围/位置：B；`renderer/node_modules/fast-deep-equal`。
- 许可：MIT。组件版权声明：Copyright (c) 2017 Evgeny Poberezkin。
- 来源：[对应来源](https://registry.npmjs.org/fast-deep-equal/3.1.3)；[对应来源](https://github.com/epoberezkin/fast-deep-equal.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/fast-deep-equal/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/fast-deep-equal-3.1.3/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 152. fast-uri — 3.1.5

- 范围/位置：B；`renderer/node_modules/fast-uri`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2011-2021, Gary Court until https://github.com/garycourt/uri-js/commit/a1acf730b4bba3f1097c9f52e7d9d3aba8cdcaae；Copyright (c) 2021-present The Fastify team <https://github.com/fastify/fastify#team>。
- 来源：[对应来源](https://registry.npmjs.org/fast-uri/3.1.5)；[对应来源](https://github.com/fastify/fast-uri.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/fast-uri/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/fast-uri-3.1.5/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 153. fast-uri/benchmark (internal package manifest) — internal 1.0.0; parent 3.1.5

- 范围/位置：B；`renderer/node_modules/fast-uri/benchmark`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/fast-uri/3.1.5)；[对应来源](https://github.com/fastify/fast-uri.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/fast-uri/benchmark/package.json`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E；这是包内子目录清单，不是同名npm包的版本；版本来源须查询父包。内部声明与父包不同的部分仍待逐文件核查。。

## 154. fs-monkey — 1.0.3

- 范围/位置：B；`renderer/node_modules/fs-monkey`。
- 许可：Unlicense。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/fs-monkey/1.0.3)；[对应来源](https://github.com/streamich/fs-monkey.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/fs-monkey/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/fs-monkey-1.0.3/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 155. gensync — 1.0.0-beta.2

- 范围/位置：B；`renderer/node_modules/gensync`。
- 许可：MIT。组件版权声明：Copyright 2018 Logan Smyth <loganfsmyth@gmail.com>。
- 来源：[对应来源](https://registry.npmjs.org/gensync/1.0.0-beta.2)；[对应来源](https://github.com/loganfsmyth/gensync.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/gensync/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/gensync-1.0.0-beta.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 156. get-stream — 6.0.1

- 范围/位置：B；`renderer/node_modules/get-stream`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/get-stream/6.0.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/get-stream/package.json`。
- 完整原文及现有材料：[license](materials/npm/get-stream-6.0.1/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 157. glob-to-regexp — 0.4.1

- 范围/位置：B；`renderer/node_modules/glob-to-regexp`。
- 许可：BSD-2-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/glob-to-regexp/0.4.1)；[对应来源](https://github.com/fitzgen/glob-to-regexp.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/glob-to-regexp/package.json`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 158. graceful-fs — 4.2.11

- 范围/位置：B；`renderer/node_modules/graceful-fs`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/graceful-fs/4.2.11)；[对应来源](https://github.com/isaacs/node-graceful-fs)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/graceful-fs/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/graceful-fs-4.2.11/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 159. gsap — 3.15.0

- 范围/位置：A,B；`renderer/node_modules/gsap`。
- 许可：Standard 'no charge' license: https://gsap.com/standard-license.。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/gsap/3.15.0)；[对应来源](https://gsap.com/standard-license/)；[对应来源](https://raw.githubusercontent.com/greensock/GSAP/3.15.0/README.md)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/gsap/package.json`。
- 完整原文及现有材料：[standard-license.original.html.txt](materials/gsap/3.15.0/standard-license.original.html.txt)；[standard-license.txt](materials/gsap/3.15.0/standard-license.txt)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：保留3.15.0版权头并补许可快照；核对Studio实际编辑能力与Prohibited Uses；网页仅展示和产品运行时分别判断。

## 160. has-flag — 4.0.0

- 范围/位置：B；`renderer/node_modules/has-flag`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/has-flag/4.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/has-flag/package.json`。
- 完整原文及现有材料：[license](materials/npm/has-flag-4.0.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 161. html-entities — 2.6.0

- 范围/位置：B；`renderer/node_modules/html-entities`。
- 许可：MIT。组件版权声明：Copyright (c) 2021 Dulin Marat。
- 来源：[对应来源](https://registry.npmjs.org/html-entities/2.6.0)；[对应来源](https://github.com/mdevils/html-entities.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/html-entities/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/html-entities-2.6.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 162. human-signals — 2.1.0

- 范围/位置：B；`renderer/node_modules/human-signals`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/human-signals/2.1.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/human-signals/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/human-signals-2.1.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 163. icss-utils — 5.1.0

- 范围/位置：B；`renderer/node_modules/icss-utils`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/icss-utils/5.1.0)；[对应来源](https://github.com/css-modules/icss-utils.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/icss-utils/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/icss-utils-5.1.0/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 164. import-fresh — 3.3.1

- 范围/位置：B；`renderer/node_modules/import-fresh`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/import-fresh/3.3.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/import-fresh/package.json`。
- 完整原文及现有材料：[license](materials/npm/import-fresh-3.3.1/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 165. is-arrayish — 0.2.1

- 范围/位置：B；`renderer/node_modules/is-arrayish`。
- 许可：MIT。组件版权声明：Copyright (c) 2015 JD Ballard。
- 来源：[对应来源](https://registry.npmjs.org/is-arrayish/0.2.1)；[对应来源](https://github.com/qix-/node-is-arrayish.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/is-arrayish/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/is-arrayish-0.2.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 166. is-docker — 2.2.1

- 范围/位置：B；`renderer/node_modules/is-docker`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/is-docker/2.2.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/is-docker/package.json`。
- 完整原文及现有材料：[license](materials/npm/is-docker-2.2.1/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 167. is-stream — 2.0.1

- 范围/位置：B；`renderer/node_modules/is-stream`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/is-stream/2.0.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/is-stream/package.json`。
- 完整原文及现有材料：[license](materials/npm/is-stream-2.0.1/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 168. is-wsl — 2.2.0

- 范围/位置：B；`renderer/node_modules/is-wsl`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/is-wsl/2.2.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/is-wsl/package.json`。
- 完整原文及现有材料：[license](materials/npm/is-wsl-2.2.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 169. isexe — 2.0.0

- 范围/位置：B；`renderer/node_modules/isexe`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/isexe/2.0.0)；[对应来源](https://github.com/isaacs/isexe.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/isexe/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/isexe-2.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 170. jest-worker — 27.5.1

- 范围/位置：B；`renderer/node_modules/jest-worker`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/jest-worker/27.5.1)；[对应来源](https://github.com/facebook/jest.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/jest-worker/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/jest-worker-27.5.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 171. js-tokens — 4.0.0

- 范围/位置：B；`renderer/node_modules/js-tokens`。
- 许可：MIT。组件版权声明：Copyright (c) 2014, 2015, 2016, 2017, 2018 Simon Lydell。
- 来源：[对应来源](https://registry.npmjs.org/js-tokens/4.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/js-tokens/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/js-tokens-4.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 172. js-yaml — 4.3.1

- 范围/位置：B；`renderer/node_modules/js-yaml`。
- 许可：MIT。组件版权声明：Copyright (C) 2011-2015 by Vitaly Puzrin。
- 来源：[对应来源](https://registry.npmjs.org/js-yaml/4.3.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/js-yaml/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/js-yaml-4.3.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 173. jsesc — 3.1.0

- 范围/位置：B；`renderer/node_modules/jsesc`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/jsesc/3.1.0)；[对应来源](https://github.com/mathiasbynens/jsesc.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/jsesc/package.json`。
- 完整原文及现有材料：[LICENSE-MIT.txt](materials/npm/jsesc-3.1.0/LICENSE-MIT.txt)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 174. json-parse-even-better-errors — 2.3.1

- 范围/位置：B；`renderer/node_modules/json-parse-even-better-errors`。
- 许可：MIT。组件版权声明：Copyright 2017 Kat Marchán。
- 来源：[对应来源](https://registry.npmjs.org/json-parse-even-better-errors/2.3.1)；[对应来源](https://github.com/npm/json-parse-even-better-errors)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/json-parse-even-better-errors/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/json-parse-even-better-errors-2.3.1/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 175. json-schema-traverse — 1.0.0

- 范围/位置：B；`renderer/node_modules/json-schema-traverse`。
- 许可：MIT。组件版权声明：Copyright (c) 2017 Evgeny Poberezkin。
- 来源：[对应来源](https://registry.npmjs.org/json-schema-traverse/1.0.0)；[对应来源](https://github.com/epoberezkin/json-schema-traverse.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/json-schema-traverse/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/json-schema-traverse-1.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 176. json5 — 2.2.3

- 范围/位置：B；`renderer/node_modules/json5`。
- 许可：MIT。组件版权声明：Copyright (c) 2012-2018 Aseem Kishore, and [others].。
- 来源：[对应来源](https://registry.npmjs.org/json5/2.2.3)；[对应来源](https://github.com/json5/json5.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/json5/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/json5-2.2.3/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 177. kiwi-schema — 0.5.0

- 范围/位置：B；`renderer/node_modules/kiwi-schema`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/kiwi-schema/0.5.0)；[对应来源](https://github.com/evanw/kiwi.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/kiwi-schema/package.json`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 178. kleur — 3.0.3

- 范围/位置：B；`renderer/node_modules/kleur`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/kleur/3.0.3)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/kleur/package.json`。
- 完整原文及现有材料：[license](materials/npm/kleur-3.0.3/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 179. lines-and-columns — 1.2.4

- 范围/位置：B；`renderer/node_modules/lines-and-columns`。
- 许可：MIT。组件版权声明：Copyright (c) 2015 Brian Donovan。
- 来源：[对应来源](https://registry.npmjs.org/lines-and-columns/1.2.4)；[对应来源](https://github.com/eventualbuddha/lines-and-columns.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/lines-and-columns/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/lines-and-columns-1.2.4/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 180. loader-runner — 4.3.2

- 范围/位置：B；`renderer/node_modules/loader-runner`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/loader-runner/4.3.2)；[对应来源](https://github.com/webpack/loader-runner.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/loader-runner/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/loader-runner-4.3.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 181. lower-case — 2.0.2

- 范围/位置：B；`renderer/node_modules/lower-case`。
- 许可：MIT。组件版权声明：Copyright (c) 2014 Blake Embrey (hello@blakeembrey.com)。
- 来源：[对应来源](https://registry.npmjs.org/lower-case/2.0.2)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/lower-case/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/lower-case-2.0.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 182. lru-cache — 5.1.1

- 范围/位置：B；`renderer/node_modules/lru-cache`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/lru-cache/5.1.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/lru-cache/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/lru-cache-5.1.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 183. mediabunny — 1.50.8

- 范围/位置：B；`renderer/node_modules/mediabunny`。
- 许可：MPL-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/mediabunny/1.50.8)；[对应来源](https://github.com/Vanilagy/mediabunny.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/mediabunny/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/mediabunny-1.50.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 184. memfs — 3.4.3

- 范围/位置：B；`renderer/node_modules/memfs`。
- 许可：Unlicense。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/memfs/3.4.3)；[对应来源](https://github.com/streamich/memfs.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/memfs/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/memfs-3.4.3/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 185. merge-stream — 2.0.0

- 范围/位置：B；`renderer/node_modules/merge-stream`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/merge-stream/2.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/merge-stream/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/merge-stream-2.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 186. mime-db — 1.52.0

- 范围/位置：B；`renderer/node_modules/mime-db`。
- 许可：MIT。组件版权声明：Copyright (c) 2014 Jonathan Ong <me@jongleberry.com>；Copyright (c) 2015-2022 Douglas Christopher Wilson <doug@somethingdoug.com>。
- 来源：[对应来源](https://registry.npmjs.org/mime-db/1.52.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/mime-db/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/mime-db-1.52.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 187. mime-types — 2.1.35

- 范围/位置：B；`renderer/node_modules/mime-types`。
- 许可：MIT。组件版权声明：Copyright (c) 2014 Jonathan Ong <me@jongleberry.com>；Copyright (c) 2015 Douglas Christopher Wilson <doug@somethingdoug.com>。
- 来源：[对应来源](https://registry.npmjs.org/mime-types/2.1.35)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/mime-types/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/mime-types-2.1.35/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 188. mimic-fn — 2.1.0

- 范围/位置：B；`renderer/node_modules/mimic-fn`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/mimic-fn/2.1.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/mimic-fn/package.json`。
- 完整原文及现有材料：[license](materials/npm/mimic-fn-2.1.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 189. minimist — 1.2.6

- 范围/位置：B；`renderer/node_modules/minimist`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/minimist/1.2.6)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/minimist/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/minimist-1.2.6/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 190. ms — 2.1.3

- 范围/位置：B；`renderer/node_modules/ms`。
- 许可：MIT。组件版权声明：Copyright (c) 2020 Vercel, Inc.。
- 来源：[对应来源](https://registry.npmjs.org/ms/2.1.3)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/ms/package.json`。
- 完整原文及现有材料：[license.md](materials/npm/ms-2.1.3/license.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 191. nanoid — 3.3.18

- 范围/位置：B；`renderer/node_modules/nanoid`。
- 许可：MIT。组件版权声明：Copyright 2017 Andrey Sitnik <andrey@sitnik.ru>。
- 来源：[对应来源](https://registry.npmjs.org/nanoid/3.3.18)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/nanoid/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/nanoid-3.3.18/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 192. neo-async — 2.6.2

- 范围/位置：B；`renderer/node_modules/neo-async`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-2018 Suguru Motegi。
- 来源：[对应来源](https://registry.npmjs.org/neo-async/2.6.2)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/neo-async/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/neo-async-2.6.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 193. no-case — 3.0.4

- 范围/位置：B；`renderer/node_modules/no-case`。
- 许可：MIT。组件版权声明：Copyright (c) 2014 Blake Embrey (hello@blakeembrey.com)。
- 来源：[对应来源](https://registry.npmjs.org/no-case/3.0.4)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/no-case/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/no-case-3.0.4/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 194. node-releases — 2.0.53

- 范围/位置：B；`renderer/node_modules/node-releases`。
- 许可：MIT。组件版权声明：Copyright (c) 2017 Sergey Rubanov (https://github.com/chicoxyzzy)。
- 来源：[对应来源](https://registry.npmjs.org/node-releases/2.0.53)；[对应来源](https://github.com/chicoxyzzy/node-releases.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/node-releases/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/node-releases-2.0.53/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 195. npm-run-path — 4.0.1

- 范围/位置：B；`renderer/node_modules/npm-run-path`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/npm-run-path/4.0.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/npm-run-path/package.json`。
- 完整原文及现有材料：[license](materials/npm/npm-run-path-4.0.1/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 196. onetime — 5.1.2

- 范围/位置：B；`renderer/node_modules/onetime`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/onetime/5.1.2)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/onetime/package.json`。
- 完整原文及现有材料：[license](materials/npm/onetime-5.1.2/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 197. open — 8.4.2

- 范围/位置：B；`renderer/node_modules/open`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/open/8.4.2)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/open/package.json`。
- 完整原文及现有材料：[license](materials/npm/open-8.4.2/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 198. parent-module — 1.0.1

- 范围/位置：B；`renderer/node_modules/parent-module`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/parent-module/1.0.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/parent-module/package.json`。
- 完整原文及现有材料：[license](materials/npm/parent-module-1.0.1/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 199. parse-json — 5.2.0

- 范围/位置：B；`renderer/node_modules/parse-json`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/parse-json/5.2.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/parse-json/package.json`。
- 完整原文及现有材料：[license](materials/npm/parse-json-5.2.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 200. path-key — 3.1.1

- 范围/位置：B；`renderer/node_modules/path-key`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/path-key/3.1.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/path-key/package.json`。
- 完整原文及现有材料：[license](materials/npm/path-key-3.1.1/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 201. path-type — 4.0.0

- 范围/位置：B；`renderer/node_modules/path-type`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/path-type/4.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/path-type/package.json`。
- 完整原文及现有材料：[license](materials/npm/path-type-4.0.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 202. picocolors — 1.1.1

- 范围/位置：B；`renderer/node_modules/picocolors`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/picocolors/1.1.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/picocolors/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/picocolors-1.1.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 203. postcss — 8.5.26

- 范围/位置：B；`renderer/node_modules/postcss`。
- 许可：MIT。组件版权声明：Copyright 2013 Andrey Sitnik <andrey@sitnik.es>。
- 来源：[对应来源](https://registry.npmjs.org/postcss/8.5.26)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/postcss/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/postcss-8.5.26/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 204. postcss-modules-extract-imports — 3.1.0

- 范围/位置：B；`renderer/node_modules/postcss-modules-extract-imports`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/postcss-modules-extract-imports/3.1.0)；[对应来源](https://github.com/css-modules/postcss-modules-extract-imports.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/postcss-modules-extract-imports/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/postcss-modules-extract-imports-3.1.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 205. postcss-modules-local-by-default — 4.2.0

- 范围/位置：B；`renderer/node_modules/postcss-modules-local-by-default`。
- 许可：MIT。组件版权声明：Copyright 2015 Mark Dalgleish <mark.john.dalgleish@gmail.com>。
- 来源：[对应来源](https://registry.npmjs.org/postcss-modules-local-by-default/4.2.0)；[对应来源](https://github.com/css-modules/postcss-modules-local-by-default.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/postcss-modules-local-by-default/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/postcss-modules-local-by-default-4.2.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 206. postcss-modules-scope — 3.2.1

- 范围/位置：B；`renderer/node_modules/postcss-modules-scope`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/postcss-modules-scope/3.2.1)；[对应来源](https://github.com/css-modules/postcss-modules-scope.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/postcss-modules-scope/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/postcss-modules-scope-3.2.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 207. postcss-modules-values — 4.0.0

- 范围/位置：B；`renderer/node_modules/postcss-modules-values`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/postcss-modules-values/4.0.0)；[对应来源](https://github.com/css-modules/postcss-modules-values.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/postcss-modules-values/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/postcss-modules-values-4.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 208. postcss-selector-parser — 7.1.5

- 范围/位置：B；`renderer/node_modules/postcss-selector-parser`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/postcss-selector-parser/7.1.5)；[对应来源](https://github.com/postcss/postcss-selector-parser.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/postcss-selector-parser/package.json`。
- 完整原文及现有材料：[LICENSE-MIT](materials/npm/postcss-selector-parser-7.1.5/LICENSE-MIT)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 209. postcss-value-parser — 4.2.0

- 范围/位置：B；`renderer/node_modules/postcss-value-parser`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/postcss-value-parser/4.2.0)；[对应来源](https://github.com/TrySound/postcss-value-parser.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/postcss-value-parser/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/postcss-value-parser-4.2.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 210. prettier — 3.8.1

- 范围/位置：B；`renderer/node_modules/prettier`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/prettier/3.8.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/prettier/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/prettier-3.8.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 211. prompts — 2.4.2

- 范围/位置：B；`renderer/node_modules/prompts`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Terkel Gjervig Nielsen。
- 来源：[对应来源](https://registry.npmjs.org/prompts/2.4.2)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/prompts/package.json`。
- 完整原文及现有材料：[license](materials/npm/prompts-2.4.2/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 212. react — 19.2.8

- 范围/位置：B；`renderer/node_modules/react`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/react/19.2.8)；[对应来源](https://github.com/react/react.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/react/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/react-19.2.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 213. react-dom — 19.2.8

- 范围/位置：B；`renderer/node_modules/react-dom`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/react-dom/19.2.8)；[对应来源](https://github.com/react/react.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/react-dom/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/react-dom-19.2.8/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 214. react-refresh — 0.18.0

- 范围/位置：B；`renderer/node_modules/react-refresh`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/react-refresh/0.18.0)；[对应来源](https://github.com/facebook/react.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/react-refresh/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/react-refresh-0.18.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 215. recast — 0.23.11

- 范围/位置：B；`renderer/node_modules/recast`。
- 许可：MIT。组件版权声明：Copyright (c) 2012 Ben Newman <bn@cs.stanford.edu>。
- 来源：[对应来源](https://registry.npmjs.org/recast/0.23.11)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/recast/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/recast-0.23.11/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 216. source-map — 0.6.1

- 范围/位置：B；`renderer/node_modules/recast/node_modules/source-map`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2009-2011, Mozilla Foundation and contributors。
- 来源：[对应来源](https://registry.npmjs.org/source-map/0.6.1)；[对应来源](http://github.com/mozilla/source-map.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/recast/node_modules/source-map/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/source-map-0.6.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 217. remotion — 4.0.513

- 范围/位置：B；`renderer/node_modules/remotion`。
- 许可：SEE LICENSE IN LICENSE.md。组件版权声明：Copyright © 2026 [Remotion](https://www.remotion.dev)。
- 来源：[对应来源](https://registry.npmjs.org/remotion/4.0.513)；[对应来源](https://raw.githubusercontent.com/remotion-dev/remotion/v4.0.513/LICENSE.md)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/remotion/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/remotion-4.0.513/LICENSE.md)；[LICENSE.md](materials/remotion/4.0.513/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：已核实；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：取得覆盖桌面应用嵌入再分发和下游资格的明确许可结论/授权；不是仅导出视频。

## 218. require-from-string — 2.0.2

- 范围/位置：B；`renderer/node_modules/require-from-string`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/require-from-string/2.0.2)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/require-from-string/package.json`。
- 完整原文及现有材料：[license](materials/npm/require-from-string-2.0.2/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 219. resolve-from — 4.0.0

- 范围/位置：B；`renderer/node_modules/resolve-from`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/resolve-from/4.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/resolve-from/package.json`。
- 完整原文及现有材料：[license](materials/npm/resolve-from-4.0.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 220. scheduler — 0.27.0

- 范围/位置：B；`renderer/node_modules/scheduler`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/scheduler/0.27.0)；[对应来源](https://github.com/facebook/react.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/scheduler/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/scheduler-0.27.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 221. schema-utils — 4.3.3

- 范围/位置：B；`renderer/node_modules/schema-utils`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/schema-utils/4.3.3)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/schema-utils/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/schema-utils-4.3.3/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 222. semver — 7.5.3

- 范围/位置：B；`renderer/node_modules/semver`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/semver/7.5.3)；[对应来源](https://github.com/npm/node-semver.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/semver/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/semver-7.5.3/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 223. lru-cache — 6.0.0

- 范围/位置：B；`renderer/node_modules/semver/node_modules/lru-cache`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/lru-cache/6.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/semver/node_modules/lru-cache/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/lru-cache-6.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 224. yallist — 4.0.0

- 范围/位置：B；`renderer/node_modules/semver/node_modules/yallist`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/yallist/4.0.0)；[对应来源](https://github.com/isaacs/yallist.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/semver/node_modules/yallist/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/yallist-4.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 225. shebang-command — 2.0.0

- 范围/位置：B；`renderer/node_modules/shebang-command`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/shebang-command/2.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/shebang-command/package.json`。
- 完整原文及现有材料：[license](materials/npm/shebang-command-2.0.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 226. shebang-regex — 3.0.0

- 范围/位置：B；`renderer/node_modules/shebang-regex`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/shebang-regex/3.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/shebang-regex/package.json`。
- 完整原文及现有材料：[license](materials/npm/shebang-regex-3.0.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 227. signal-exit — 3.0.7

- 范围/位置：B；`renderer/node_modules/signal-exit`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/signal-exit/3.0.7)；[对应来源](https://github.com/tapjs/signal-exit.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/signal-exit/package.json`。
- 完整原文及现有材料：[LICENSE.txt](materials/npm/signal-exit-3.0.7/LICENSE.txt)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 228. sisteransi — 1.0.5

- 范围/位置：B；`renderer/node_modules/sisteransi`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Terkel Gjervig Nielsen。
- 来源：[对应来源](https://registry.npmjs.org/sisteransi/1.0.5)；[对应来源](https://github.com/terkelg/sisteransi)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/sisteransi/package.json`。
- 完整原文及现有材料：[license](materials/npm/sisteransi-1.0.5/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 229. snake-case — 3.0.4

- 范围/位置：B；`renderer/node_modules/snake-case`。
- 许可：MIT。组件版权声明：Copyright (c) 2014 Blake Embrey (hello@blakeembrey.com)。
- 来源：[对应来源](https://registry.npmjs.org/snake-case/3.0.4)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/snake-case/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/snake-case-3.0.4/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 230. source-map — 0.8.0

- 范围/位置：B；`renderer/node_modules/source-map`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2009-2011, Mozilla Foundation and contributors。
- 来源：[对应来源](https://registry.npmjs.org/source-map/0.8.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/source-map/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/source-map-0.8.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 231. source-map-js — 1.2.1

- 范围/位置：B；`renderer/node_modules/source-map-js`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2009-2011, Mozilla Foundation and contributors。
- 来源：[对应来源](https://registry.npmjs.org/source-map-js/1.2.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/source-map-js/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/source-map-js-1.2.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 232. source-map-support — 0.5.21

- 范围/位置：B；`renderer/node_modules/source-map-support`。
- 许可：MIT。组件版权声明：Copyright (c) 2014 Evan Wallace。
- 来源：[对应来源](https://registry.npmjs.org/source-map-support/0.5.21)；[对应来源](https://github.com/evanw/node-source-map-support)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/source-map-support/package.json`。
- 完整原文及现有材料：[LICENSE.md](materials/npm/source-map-support-0.5.21/LICENSE.md)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 233. source-map — 0.6.1

- 范围/位置：B；`renderer/node_modules/source-map-support/node_modules/source-map`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2009-2011, Mozilla Foundation and contributors。
- 来源：[对应来源](https://registry.npmjs.org/source-map/0.6.1)；[对应来源](http://github.com/mozilla/source-map.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/source-map-support/node_modules/source-map/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/source-map-0.6.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 234. stackframe — 1.3.4

- 范围/位置：B；`renderer/node_modules/stackframe`。
- 许可：MIT。组件版权声明：Copyright (c) 2017 Eric Wendelin and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/stackframe/1.3.4)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/stackframe/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/stackframe-1.3.4/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 235. strip-final-newline — 2.0.0

- 范围/位置：B；`renderer/node_modules/strip-final-newline`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/strip-final-newline/2.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/strip-final-newline/package.json`。
- 完整原文及现有材料：[license](materials/npm/strip-final-newline-2.0.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 236. style-loader — 4.0.0

- 范围/位置：B；`renderer/node_modules/style-loader`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/style-loader/4.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/style-loader/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/style-loader-4.0.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 237. supports-color — 8.1.1

- 范围/位置：B；`renderer/node_modules/supports-color`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/supports-color/8.1.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/supports-color/package.json`。
- 完整原文及现有材料：[license](materials/npm/supports-color-8.1.1/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 238. svg-parser — 2.0.5

- 范围/位置：B；`renderer/node_modules/svg-parser`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/svg-parser/2.0.5)；[对应来源](https://github.com/Rich-Harris/svg-parser.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/svg-parser/package.json`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 239. tapable — 2.3.3

- 范围/位置：B；`renderer/node_modules/tapable`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/tapable/2.3.3)；[对应来源](http://github.com/webpack/tapable.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/tapable/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/tapable-2.3.3/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 240. terser — 5.50.0

- 范围/位置：B；`renderer/node_modules/terser`。
- 许可：BSD-2-Clause。组件版权声明：Copyright 2012-2018 (c) Mihai Bazon <mihai.bazon@gmail.com>。
- 来源：[对应来源](https://registry.npmjs.org/terser/5.50.0)；[对应来源](https://github.com/terser/terser)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/terser/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/terser-5.50.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 241. terser/bin (internal package manifest) — internal 1.0.0; parent 5.50.0

- 范围/位置：B；`renderer/node_modules/terser/bin`。
- 许可：BSD-2-Clause。组件版权声明：Copyright 2012-2018 (c) Mihai Bazon <mihai.bazon@gmail.com>。
- 来源：[对应来源](https://registry.npmjs.org/terser/5.50.0)；[对应来源](https://github.com/terser/terser)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/terser/bin/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/terser-5.50.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E；这是包内子目录清单，不是同名npm包的版本；版本来源须查询父包。内部声明与父包不同的部分仍待逐文件核查。。

## 242. terser/dist (internal package manifest) — internal 1.0.0; parent 5.50.0

- 范围/位置：B；`renderer/node_modules/terser/dist`。
- 许可：BSD-2-Clause。组件版权声明：Copyright 2012-2018 (c) Mihai Bazon <mihai.bazon@gmail.com>。
- 来源：[对应来源](https://registry.npmjs.org/terser/5.50.0)；[对应来源](https://github.com/terser/terser)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/terser/dist/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/terser-5.50.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E；这是包内子目录清单，不是同名npm包的版本；版本来源须查询父包。内部声明与父包不同的部分仍待逐文件核查。。

## 243. terser-webpack-plugin — 5.6.1

- 范围/位置：B；`renderer/node_modules/terser-webpack-plugin`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/terser-webpack-plugin/5.6.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/terser-webpack-plugin/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/terser-webpack-plugin-5.6.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 244. tiny-invariant — 1.3.3

- 范围/位置：B；`renderer/node_modules/tiny-invariant`。
- 许可：MIT。组件版权声明：Copyright (c) 2019 Alexander Reardon。
- 来源：[对应来源](https://registry.npmjs.org/tiny-invariant/1.3.3)；[对应来源](https://github.com/alexreardon/tiny-invariant.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/tiny-invariant/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/tiny-invariant-1.3.3/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 245. to-fast-properties — 2.0.0

- 范围/位置：B；`renderer/node_modules/to-fast-properties`。
- 许可：MIT。组件版权声明：Copyright (c) 2014 Petka Antonov。
- 来源：[对应来源](https://registry.npmjs.org/to-fast-properties/2.0.0)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/to-fast-properties/package.json`。
- 完整原文及现有材料：[license](materials/npm/to-fast-properties-2.0.0/license)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 246. tslib — 2.8.1

- 范围/位置：B；`renderer/node_modules/tslib`。
- 许可：0BSD。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/tslib/2.8.1)；[对应来源](https://github.com/Microsoft/tslib.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/tslib/package.json`。
- 完整原文及现有材料：[LICENSE.txt](materials/npm/tslib-2.8.1/LICENSE.txt)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 247. typescript — 5.9.3

- 范围/位置：B；`renderer/node_modules/typescript`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/typescript/5.9.3)；[对应来源](https://github.com/microsoft/TypeScript.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/typescript/package.json`。
- 完整原文及现有材料：[LICENSE.txt](materials/npm/typescript-5.9.3/LICENSE.txt)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 248. undici-types — 8.3.0

- 范围/位置：B；`renderer/node_modules/undici-types`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/undici-types/8.3.0)；[对应来源](https://github.com/nodejs/undici.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/undici-types/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/undici-types-8.3.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 249. update-browserslist-db — 1.3.1

- 范围/位置：B；`renderer/node_modules/update-browserslist-db`。
- 许可：MIT。组件版权声明：Copyright 2022 Andrey Sitnik <andrey@sitnik.es> and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/update-browserslist-db/1.3.1)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/update-browserslist-db/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/update-browserslist-db-1.3.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 250. util-deprecate — 1.0.2

- 范围/位置：B；`renderer/node_modules/util-deprecate`。
- 许可：MIT。组件版权声明：Copyright (c) 2014 Nathan Rajlich <nathan@tootallnate.net>。
- 来源：[对应来源](https://registry.npmjs.org/util-deprecate/1.0.2)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/util-deprecate/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/util-deprecate-1.0.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 251. watchpack — 2.5.2

- 范围/位置：B；`renderer/node_modules/watchpack`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/watchpack/2.5.2)；[对应来源](https://github.com/webpack/watchpack.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/watchpack/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/watchpack-2.5.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 252. webpack — 5.105.0

- 范围/位置：B；`renderer/node_modules/webpack`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/webpack/5.105.0)；[对应来源](https://github.com/webpack/webpack.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/webpack/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webpack-5.105.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 253. webpack-sources — 3.5.1

- 范围/位置：B；`renderer/node_modules/webpack-sources`。
- 许可：MIT。组件版权声明：Copyright (c) 2017 JS Foundation and other contributors。
- 来源：[对应来源](https://registry.npmjs.org/webpack-sources/3.5.1)；[对应来源](https://github.com/webpack/webpack-sources.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/webpack-sources/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/webpack-sources-3.5.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 254. which — 2.0.2

- 范围/位置：B；`renderer/node_modules/which`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/which/2.0.2)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/which/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/which-2.0.2/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 255. ws — 8.21.0

- 范围/位置：B；`renderer/node_modules/ws`。
- 许可：MIT。组件版权声明：Copyright (c) 2011 Einar Otto Stangvik <einaros@gmail.com>；Copyright (c) 2013 Arnout Kazemier and contributors；Copyright (c) 2016 Luigi Pinca and contributors。
- 来源：[对应来源](https://registry.npmjs.org/ws/8.21.0)；[对应来源](https://github.com/websockets/ws.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/ws/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/ws-8.21.0/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 256. yallist — 3.1.1

- 范围/位置：B；`renderer/node_modules/yallist`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://registry.npmjs.org/yallist/3.1.1)；[对应来源](https://github.com/isaacs/yallist.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/yallist/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/yallist-3.1.1/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 257. zod — 4.4.3

- 范围/位置：B；`renderer/node_modules/zod`。
- 许可：MIT。组件版权声明：Copyright (c) 2025 Colin McDonnell。
- 来源：[对应来源](https://registry.npmjs.org/zod/4.4.3)；[对应来源](https://github.com/colinhacks/zod.git)。版本依据及SHA见机器索引对应`npm:renderer/node_modules/zod/package.json`。
- 完整原文及现有材料：[LICENSE](materials/npm/zod-4.4.3/LICENSE)
- 用途/集成：Node.js require/import，原源码/工具链随安装包复制；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：版本/实际目录已核实；元数据许可证仅为线索，未逐一核验全部上游对应版本正文；不得因devDependency标记而归E。

## 258. accelerate — 1.12.0

- 范围/位置：B；`wheels/accelerate-1.12.0-py3-none-any.whl`。
- 许可：Apache。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/accelerate/1.12.0/)；[对应来源](https://github.com/huggingface/accelerate)。版本依据及SHA见机器索引对应`wheel:wheels/accelerate-1.12.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/accelerate-1.12.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 259. annotated-doc — 0.0.5

- 范围/位置：B；`wheels/annotated_doc-0.0.5-py3-none-any.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2025 Sebastián Ramírez。
- 来源：[对应来源](https://pypi.org/project/annotated-doc/0.0.5/)；[对应来源](https://github.com/fastapi/annotated-doc)；[对应来源](https://github.com/fastapi/annotated-doc/issues)；[对应来源](https://github.com/fastapi/annotated-doc/release-notes.md)。版本依据及SHA见机器索引对应`wheel:wheels/annotated_doc-0.0.5-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/annotated-doc-0.0.5/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 260. annotated-types — 0.8.0

- 范围/位置：B；`wheels/annotated_types-0.8.0-py3-none-any.whl`、`2ByteASR.exe!PYZ:annotated_types`（0.7.0 起随主程序，MCP 依赖链）。
- 许可：MIT。组件版权声明：Copyright (c) 2022 the contributors。
- 来源：[对应来源](https://pypi.org/project/annotated-types/0.8.0/)；[对应来源](https://github.com/annotated-types/annotated-types)；[对应来源](https://github.com/annotated-types/annotated-types/releases)。版本依据及SHA见机器索引对应`wheel:wheels/annotated_types-0.8.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/annotated-types-0.8.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 261. audioread — 3.1.0

- 范围/位置：B；`wheels/audioread-3.1.0-py3-none-any.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2011-2018 Adrian Sampson。
- 来源：[对应来源](https://pypi.org/project/audioread/3.1.0/)；[对应来源](https://github.com/beetbox/audioread/issues)；[对应来源](https://github.com/beetbox/audioread)。版本依据及SHA见机器索引对应`wheel:wheels/audioread-3.1.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/audioread-3.1.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 262. av — 17.1.0

- 范围/位置：B；`wheels/av-17.1.0-cp310-cp310-win_amd64.whl`。
- 许可：BSD-3-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/av/17.1.0/)；[对应来源](https://github.com/PyAV-Org/PyAV/issues)；[对应来源](https://github.com/PyAV-Org/PyAV)；[对应来源](https://pyav.basswood-io.com)。版本依据及SHA见机器索引对应`wheel:wheels/av-17.1.0-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/av-17.1.0/LICENSE.txt)；[pyav-source.tar.gz](source-materials/pyav-17.1.0/pyav-source.tar.gz)；[pyav-ffmpeg-build-source.tar.gz](source-materials/pyav-17.1.0/pyav-ffmpeg-build-source.tar.gz)；[ffmpeg-source.tar.xz](source-materials/pyav-17.1.0/ffmpeg-source.tar.xz)；[COPYING.LGPLv2.1](materials/pyav-codecs/ffmpeg-source/COPYING.LGPLv2.1)；[COPYING.GPLv2](materials/pyav-codecs/ffmpeg-source/COPYING.GPLv2)；[COPYING.LGPLv3](materials/pyav-codecs/ffmpeg-source/COPYING.LGPLv3)；[COPYING.GPLv3](materials/pyav-codecs/ffmpeg-source/COPYING.GPLv3)；[x264-source.tar.bz2](source-materials/pyav-17.1.0/x264-source.tar.bz2)；[COPYING](materials/pyav-codecs/x264-source/COPYING)；[x265-source.tar.gz](source-materials/pyav-17.1.0/x265-source.tar.gz)；[COPYING](materials/pyav-codecs/x265-source/COPYING)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围；新增：pyav-ffmpeg README写x264 32c3b801，但pkg.py固定b35605ac；后者源码SHA已匹配上游脚本，DLL源码对应关系仍未闭合。x2654.2源码和原文已取得，不等于组合授权问题已解决。。

## 263. blinker — 1.9.0

- 范围/位置：B；`wheels/blinker-1.9.0-py3-none-any.whl`。
- 许可：元数据未声明。组件版权声明：Copyright 2010 Jason Kirtland。
- 来源：[对应来源](https://pypi.org/project/blinker/1.9.0/)；[对应来源](https://discord.gg/pallets)；[对应来源](https://blinker.readthedocs.io)；[对应来源](https://github.com/pallets-eco/blinker/)。版本依据及SHA见机器索引对应`wheel:wheels/blinker-1.9.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/blinker-1.9.0/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 264. brotli — 1.2.0

- 范围/位置：B；`wheels/brotli-1.2.0-cp310-cp310-win_amd64.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2009, 2010, 2013-2016 by the Brotli Authors.。
- 来源：[对应来源](https://pypi.org/project/brotli/1.2.0/)；[对应来源](https://github.com/google/brotli)。版本依据及SHA见机器索引对应`wheel:wheels/brotli-1.2.0-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/brotli-1.2.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 265. certifi — 2026.7.22

- 范围/位置：B；`wheels/certifi-2026.7.22-py3-none-any.whl`。
- 许可：MPL-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/certifi/2026.7.22/)；[对应来源](https://github.com/certifi/python-certifi)。版本依据及SHA见机器索引对应`wheel:wheels/certifi-2026.7.22-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/certifi-2026.7.22/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 266. colorama — 0.4.6

- 范围/位置：B；`wheels/colorama-0.4.6-py2.py3-none-any.whl`。
- 许可：元数据未声明。组件版权声明：Copyright (c) 2010 Jonathan Hartley。
- 来源：[对应来源](https://pypi.org/project/colorama/0.4.6/)；[对应来源](https://github.com/tartley/colorama)。版本依据及SHA见机器索引对应`wheel:wheels/colorama-0.4.6-py2.py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/colorama-0.4.6/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 267. decorator — 5.3.1

- 范围/位置：B；`wheels/decorator-5.3.1-py3-none-any.whl`。
- 许可：BSD-2-Clause。组件版权声明：Copyright (c) 2005-2026, Michele Simionato。
- 来源：[对应来源](https://pypi.org/project/decorator/5.3.1/)。版本依据及SHA见机器索引对应`wheel:wheels/decorator-5.3.1-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/decorator-5.3.1/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 268. dyNET38 — 2.2

- 范围/位置：B；`wheels/dynet38-2.2-cp310-cp310-win_amd64.whl`。
- 许可：Apache 2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/dyNET38/2.2/)；[对应来源](https://github.com/taishi-i/dynet)。版本依据及SHA见机器索引对应`wheel:wheels/dynet38-2.2-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 269. exceptiongroup — 1.3.1

- 范围/位置：B；`wheels/exceptiongroup-1.3.1-py3-none-any.whl`、`2ByteASR.exe!PYZ:exceptiongroup`（0.7.0 起随主程序，MCP 依赖链）。
- 许可：元数据未声明。组件版权声明：Copyright (c) 2022 Alex Grönholm。
- 来源：[对应来源](https://pypi.org/project/exceptiongroup/1.3.1/)；[对应来源](https://github.com/agronholm/exceptiongroup/blob/main/CHANGES.rst)；[对应来源](https://github.com/agronholm/exceptiongroup/issues)；[对应来源](https://github.com/agronholm/exceptiongroup)。版本依据及SHA见机器索引对应`wheel:wheels/exceptiongroup-1.3.1-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/exceptiongroup-1.3.1/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 270. fastapi — 0.141.1

- 范围/位置：B；`wheels/fastapi-0.141.1-py3-none-any.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sebastián Ramírez。
- 来源：[对应来源](https://pypi.org/project/fastapi/0.141.1/)；[对应来源](https://github.com/fastapi/fastapi)；[对应来源](https://fastapi.tiangolo.com/)；[对应来源](https://github.com/fastapi/fastapi/issues)；[对应来源](https://fastapi.tiangolo.com/release-notes/)。版本依据及SHA见机器索引对应`wheel:wheels/fastapi-0.141.1-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/fastapi-0.141.1/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 271. Flask — 3.1.3

- 范围/位置：B；`wheels/flask-3.1.3-py3-none-any.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright 2010 Pallets。
- 来源：[对应来源](https://pypi.org/project/Flask/3.1.3/)；[对应来源](https://flask.palletsprojects.com/page/changes/)；[对应来源](https://discord.gg/pallets)；[对应来源](https://flask.palletsprojects.com/)；[对应来源](https://palletsprojects.com/donate)；[对应来源](https://github.com/pallets/flask/)。版本依据及SHA见机器索引对应`wheel:wheels/flask-3.1.3-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/Flask-3.1.3/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 272. fsspec — 2026.7.0

- 范围/位置：B；`wheels/fsspec-2026.7.0-py3-none-any.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2018, Martin Durant。
- 来源：[对应来源](https://pypi.org/project/fsspec/2026.7.0/)；[对应来源](https://filesystem-spec.readthedocs.io/en/latest/changelog.html)；[对应来源](https://filesystem-spec.readthedocs.io/en/latest/)；[对应来源](https://github.com/fsspec/filesystem_spec)。版本依据及SHA见机器索引对应`wheel:wheels/fsspec-2026.7.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/fsspec-2026.7.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 273. gradio — 6.17.3

- 范围/位置：B；`wheels/gradio-6.17.3-py3-none-any.whl`。
- 许可：Apache-2.0。组件版权声明：Copyright (c) 2014 Arnout Kazemier；Copyright 2014–present Olivier Lalonde <olalonde@gmail.com>, James Talmage <james@talmage.io>, Ruben Verborgh；Copyright (c) 2010-2016 Charlie Robbins, Jarrett Cruger & the Contributors.；Copyright (c) 2015 Unshift.io, Arnout Kazemier,  the Contributors.。
- 来源：[对应来源](https://pypi.org/project/gradio/6.17.3/)；[对应来源](https://github.com/gradio-app/gradio)。版本依据及SHA见机器索引对应`wheel:wheels/gradio-6.17.3-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/gradio-6.17.3/LICENSE)；[bfa8a54bb9-LICENSE](materials/wheel/gradio-6.17.3/bfa8a54bb9-LICENSE)；[589850dfc0-LICENSE](materials/wheel/gradio-6.17.3/589850dfc0-LICENSE)；[3b2a6a268a-LICENSE](materials/wheel/gradio-6.17.3/3b2a6a268a-LICENSE)；[c71d239df9-LICENSE](materials/wheel/gradio-6.17.3/c71d239df9-LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 274. gradio_client — 2.5.0

- 范围/位置：B；`wheels/gradio_client-2.5.0-py3-none-any.whl`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/gradio_client/2.5.0/)；[对应来源](https://github.com/gradio-app/gradio)。版本依据及SHA见机器索引对应`wheel:wheels/gradio_client-2.5.0-py3-none-any.whl`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 275. groovy — 0.1.2

- 范围/位置：B；`wheels/groovy-0.1.2-py3-none-any.whl`。
- 许可：元数据未声明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/groovy/0.1.2/)；[对应来源](https://github.com/gradio-app/groovy)。版本依据及SHA见机器索引对应`wheel:wheels/groovy-0.1.2-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/groovy-0.1.2/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 276. h11 — 0.16.0

- 范围/位置：B；`wheels/h11-0.16.0-py3-none-any.whl`、`2ByteASR.exe!PYZ:h11`（0.7.0 起随主程序，MCP 依赖链）。
- 许可：MIT。组件版权声明：Copyright (c) 2016 Nathaniel J. Smith <njs@pobox.com> and other contributors。
- 来源：[对应来源](https://pypi.org/project/h11/0.16.0/)；[对应来源](https://github.com/python-hyper/h11)。版本依据及SHA见机器索引对应`wheel:wheels/h11-0.16.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/h11-0.16.0/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 277. hf-gradio — 0.4.1

- 范围/位置：B；`wheels/hf_gradio-0.4.1-py3-none-any.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2026 Gradio。
- 来源：[对应来源](https://pypi.org/project/hf-gradio/0.4.1/)；[对应来源](https://github.com/gradio-app/hf-gradio#)。版本依据及SHA见机器索引对应`wheel:wheels/hf_gradio-0.4.1-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/hf-gradio-0.4.1/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 278. httpcore — 1.0.9

- 范围/位置：B；`wheels/httpcore-1.0.9-py3-none-any.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright © 2020, [Encode OSS Ltd](https://www.encode.io/).。
- 来源：[对应来源](https://pypi.org/project/httpcore/1.0.9/)；[对应来源](https://www.encode.io/httpcore)；[对应来源](https://www.encode.io/httpcore/)；[对应来源](https://github.com/encode/httpcore)。版本依据及SHA见机器索引对应`wheel:wheels/httpcore-1.0.9-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.md](materials/wheel/httpcore-1.0.9/LICENSE.md)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 279. httpx — 0.28.1

- 范围/位置：B；`wheels/httpx-0.28.1-py3-none-any.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright © 2019, [Encode OSS Ltd](https://www.encode.io/).。
- 来源：[对应来源](https://pypi.org/project/httpx/0.28.1/)；[对应来源](https://github.com/encode/httpx/blob/master/CHANGELOG.md)；[对应来源](https://www.python-httpx.org)；[对应来源](https://github.com/encode/httpx)。版本依据及SHA见机器索引对应`wheel:wheels/httpx-0.28.1-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.md](materials/wheel/httpx-0.28.1/LICENSE.md)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 280. huggingface_hub — 0.36.2

- 范围/位置：B；`wheels/huggingface_hub-0.36.2-py3-none-any.whl`。
- 许可：Apache。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/huggingface_hub/0.36.2/)；[对应来源](https://github.com/huggingface/huggingface_hub)。版本依据及SHA见机器索引对应`wheel:wheels/huggingface_hub-0.36.2-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/huggingface_hub-0.36.2/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 281. huggingface_hub — 1.24.0

- 范围/位置：B；`wheels/huggingface_hub-1.24.0-py3-none-any.whl`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/huggingface_hub/1.24.0/)；[对应来源](https://github.com/huggingface/huggingface_hub)。版本依据及SHA见机器索引对应`wheel:wheels/huggingface_hub-1.24.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/huggingface_hub-1.24.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 282. HyperPyYAML — 1.2.3

- 范围/位置：B；`wheels/hyperpyyaml-1.2.3-py3-none-any.whl`。
- 许可：元数据未声明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/HyperPyYAML/1.2.3/)；[对应来源](https://github.com/speechbrain/HyperPyYAML)。版本依据及SHA见机器索引对应`wheel:wheels/hyperpyyaml-1.2.3-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/HyperPyYAML-1.2.3/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 283. itsdangerous — 2.2.0

- 范围/位置：B；`wheels/itsdangerous-2.2.0-py3-none-any.whl`、`2ByteASR.exe!PYZ:itsdangerous`（0.7.0 起随主程序，MCP 依赖链）。
- 许可：元数据未声明。组件版权声明：Copyright 2011 Pallets。
- 来源：[对应来源](https://pypi.org/project/itsdangerous/2.2.0/)；[对应来源](https://itsdangerous.palletsprojects.com/changes/)；[对应来源](https://discord.gg/pallets)；[对应来源](https://itsdangerous.palletsprojects.com/)；[对应来源](https://palletsprojects.com/donate)；[对应来源](https://github.com/pallets/itsdangerous/)。版本依据及SHA见机器索引对应`wheel:wheels/itsdangerous-2.2.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/itsdangerous-2.2.0/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 284. Jinja2 — 3.1.6

- 范围/位置：B；`wheels/jinja2-3.1.6-py3-none-any.whl`。
- 许可：元数据未声明。组件版权声明：Copyright 2007 Pallets。
- 来源：[对应来源](https://pypi.org/project/Jinja2/3.1.6/)；[对应来源](https://jinja.palletsprojects.com/changes/)；[对应来源](https://discord.gg/pallets)；[对应来源](https://jinja.palletsprojects.com/)；[对应来源](https://palletsprojects.com/donate)；[对应来源](https://github.com/pallets/jinja/)。版本依据及SHA见机器索引对应`wheel:wheels/jinja2-3.1.6-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/Jinja2-3.1.6/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 285. kaldi-native-fbank — 1.22.3

- 范围/位置：B；`wheels/kaldi_native_fbank-1.22.3-cp310-cp310-win_amd64.whl`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/kaldi-native-fbank/1.22.3/)；[对应来源](https://github.com/csukuangfj/kaldi-native-fbank)。版本依据及SHA见机器索引对应`wheel:wheels/kaldi_native_fbank-1.22.3-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/kaldi-native-fbank-1.22.3/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 286. kaldiio — 2.18.1

- 范围/位置：B；`wheels/kaldiio-2.18.1-py3-none-any.whl`。
- 许可：元数据未声明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/kaldiio/2.18.1/)；[对应来源](https://github.com/nttcslab-sp/kaldiio)。版本依据及SHA见机器索引对应`wheel:wheels/kaldiio-2.18.1-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/kaldiio-2.18.1/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 287. librosa — 0.11.0

- 范围/位置：B；`wheels/librosa-0.11.0-py3-none-any.whl`。
- 许可：ISC。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/librosa/0.11.0/)；[对应来源](https://librosa.org/doc)；[对应来源](https://github.com/librosa/librosa/releases)；[对应来源](https://github.com/librosa/librosa)；[对应来源](https://github.com/librosa/librosa/issues)；[对应来源](https://groups.google.com/g/librosa)。版本依据及SHA见机器索引对应`wheel:wheels/librosa-0.11.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.md](materials/wheel/librosa-0.11.0/LICENSE.md)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 288. markdown-it-py — 4.2.0

- 范围/位置：B；`wheels/markdown_it_py-4.2.0-py3-none-any.whl`、`2ByteASR.exe!PYZ:markdown_it`（0.7.0 起随主程序，MCP 依赖链）。
- 许可：元数据未声明。组件版权声明：Copyright (c) 2020 ExecutableBookProject；Copyright (c) 2014 Vitaly Puzrin, Alex Kocharin.。
- 来源：[对应来源](https://pypi.org/project/markdown-it-py/4.2.0/)；[对应来源](https://markdown-it-py.readthedocs.io)；[对应来源](https://github.com/executablebooks/markdown-it-py)。版本依据及SHA见机器索引对应`wheel:wheels/markdown_it_py-4.2.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/markdown-it-py-4.2.0/LICENSE)；[LICENSE.markdown-it](materials/wheel/markdown-it-py-4.2.0/LICENSE.markdown-it)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 289. MarkupSafe — 3.0.3

- 范围/位置：B；`wheels/markupsafe-3.0.3-cp310-cp310-win_amd64.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright 2010 Pallets。
- 来源：[对应来源](https://pypi.org/project/MarkupSafe/3.0.3/)；[对应来源](https://palletsprojects.com/donate)；[对应来源](https://markupsafe.palletsprojects.com/)；[对应来源](https://markupsafe.palletsprojects.com/page/changes/)；[对应来源](https://github.com/pallets/markupsafe/)；[对应来源](https://discord.gg/pallets)。版本依据及SHA见机器索引对应`wheel:wheels/markupsafe-3.0.3-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/MarkupSafe-3.0.3/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 290. MarkupSafe — 3.0.3

- 范围/位置：B；`wheels/markupsafe-3.0.3-cp312-cp312-win_amd64.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright 2010 Pallets。
- 来源：[对应来源](https://pypi.org/project/MarkupSafe/3.0.3/)；[对应来源](https://palletsprojects.com/donate)；[对应来源](https://markupsafe.palletsprojects.com/)；[对应来源](https://markupsafe.palletsprojects.com/page/changes/)；[对应来源](https://github.com/pallets/markupsafe/)；[对应来源](https://discord.gg/pallets)。版本依据及SHA见机器索引对应`wheel:wheels/markupsafe-3.0.3-cp312-cp312-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/MarkupSafe-3.0.3/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 291. mdurl — 0.1.2

- 范围/位置：B；`wheels/mdurl-0.1.2-py3-none-any.whl`、`2ByteASR.exe!PYZ:mdurl`（0.7.0 起随主程序，MCP 依赖链）。
- 许可：元数据未声明。组件版权声明：Copyright (c) 2015 Vitaly Puzrin, Alex Kocharin.；Copyright (c) 2021 Taneli Hukkinen。
- 来源：[对应来源](https://pypi.org/project/mdurl/0.1.2/)；[对应来源](https://github.com/executablebooks/mdurl)。版本依据及SHA见机器索引对应`wheel:wheels/mdurl-0.1.2-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/mdurl-0.1.2/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 292. mpmath — 1.3.0

- 范围/位置：B；`wheels/mpmath-1.3.0-py3-none-any.whl`。
- 许可：BSD。组件版权声明：Copyright (c) 2005-2021 Fredrik Johansson and mpmath contributors。
- 来源：[对应来源](https://pypi.org/project/mpmath/1.3.0/)；[对应来源](https://github.com/fredrik-johansson/mpmath)；[对应来源](https://github.com/fredrik-johansson/mpmath/issues)；[对应来源](http://mpmath.org/doc/current/)。版本依据及SHA见机器索引对应`wheel:wheels/mpmath-1.3.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/mpmath-1.3.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 293. nagisa — 0.2.11

- 范围/位置：B；`wheels/nagisa-0.2.11-cp310-cp310-win_amd64.whl`。
- 许可：MIT License。组件版权声明：Copyright (c) 2018 taishi-i。
- 来源：[对应来源](https://pypi.org/project/nagisa/0.2.11/)；[对应来源](https://github.com/taishi-i/nagisa)。版本依据及SHA见机器索引对应`wheel:wheels/nagisa-0.2.11-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/nagisa-0.2.11/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 294. networkx — 3.4.2

- 范围/位置：B；`wheels/networkx-3.4.2-py3-none-any.whl`。
- 许可：元数据未声明。组件版权声明：Copyright (C) 2004-2024, NetworkX Developers。
- 来源：[对应来源](https://pypi.org/project/networkx/3.4.2/)；[对应来源](https://networkx.org/)；[对应来源](https://github.com/networkx/networkx/issues)；[对应来源](https://networkx.org/documentation/stable/)；[对应来源](https://github.com/networkx/networkx)。版本依据及SHA见机器索引对应`wheel:wheels/networkx-3.4.2-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/networkx-3.4.2/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 295. networkx — 3.6.1

- 范围/位置：B；`wheels/networkx-3.6.1-py3-none-any.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2004-2025, NetworkX Developers。
- 来源：[对应来源](https://pypi.org/project/networkx/3.6.1/)；[对应来源](https://networkx.org/)；[对应来源](https://github.com/networkx/networkx/issues)；[对应来源](https://networkx.org/documentation/stable/)；[对应来源](https://github.com/networkx/networkx)。版本依据及SHA见机器索引对应`wheel:wheels/networkx-3.6.1-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/networkx-3.6.1/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 296. numpy — 2.2.6

- 范围/位置：B；`wheels/numpy-2.2.6-cp310-cp310-win_amd64.whl`。
- 许可：Copyright (c) 2005-2024, NumPy Developers. All rights reserved. Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are me。组件版权声明：Copyright (c) 2006, University of Georgia and Pierre G.F. Gerard-Marchant；Copyright (c) 2019 Kevin Sheppard. All rights reserved.；Copyright (c) 2005-2024, NumPy Developers.。
- 来源：[对应来源](https://pypi.org/project/numpy/2.2.6/)；[对应来源](https://numpy.org)；[对应来源](https://numpy.org/doc/)；[对应来源](https://github.com/numpy/numpy)；[对应来源](https://pypi.org/project/numpy/#files)；[对应来源](https://github.com/numpy/numpy/issues)；[对应来源](https://numpy.org/doc/stable/release)。版本依据及SHA见机器索引对应`wheel:wheels/numpy-2.2.6-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/numpy-2.2.6/LICENSE)；[LICENSE.md](materials/wheel/numpy-2.2.6/LICENSE.md)；[LICENSE.txt](materials/wheel/numpy-2.2.6/LICENSE.txt)；[14256cc3a2-LICENSE.txt](materials/wheel/numpy-2.2.6/14256cc3a2-LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 297. pandas — 2.3.3

- 范围/位置：B；`wheels/pandas-2.3.3-cp310-cp310-win_amd64.whl`。
- 许可：BSD 3-Clause License Copyright (c) 2008-2011, AQR Capital Management, LLC, Lambda Foundry, Inc. and PyData Development Team All rights reserved. Copyright (c) 2011-2023, Open source contributors.。组件版权声明：Copyright (c) 2008-2011, AQR Capital Management, LLC, Lambda Foundry, Inc. and PyData Development Team；Copyright (c) 2011-2023, Open source contributors.。
- 来源：[对应来源](https://pypi.org/project/pandas/2.3.3/)；[对应来源](https://pandas.pydata.org)；[对应来源](https://pandas.pydata.org/docs/)；[对应来源](https://github.com/pandas-dev/pandas)。版本依据及SHA见机器索引对应`wheel:wheels/pandas-2.3.3-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/pandas-2.3.3/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 298. pillow — 12.3.0

- 范围/位置：B；`wheels/pillow-12.3.0-cp310-cp310-win_amd64.whl`。
- 许可：MIT-CMU。组件版权声明：Copyright © 1997-2011 by Secret Labs AB；Copyright © 1995-2011 by Fredrik Lundh and contributors；Copyright © 2010 by Jeffrey 'Alex' Clark and contributors；Copyright (c) 2009, 2010, 2013-2016 by the Brotli Authors.。
- 来源：[对应来源](https://pypi.org/project/pillow/12.3.0/)；[对应来源](https://pillow.readthedocs.io/en/stable/releasenotes/index.html)；[对应来源](https://github.com/python-pillow/Pillow/releases)；[对应来源](https://pillow.readthedocs.io)；[对应来源](https://tidelift.com/subscription/pkg/pypi-pillow?utm_source=pypi-pillow&utm_medium=pypi)；[对应来源](https://python-pillow.github.io)；[对应来源](https://fosstodon.org/@pillow)；[对应来源](https://github.com/python-pillow/Pillow)。版本依据及SHA见机器索引对应`wheel:wheels/pillow-12.3.0-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/pillow-12.3.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 299. pooch — 1.9.0

- 范围/位置：B；`wheels/pooch-1.9.0-py3-none-any.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2018 The Pooch Developers。
- 来源：[对应来源](https://pypi.org/project/pooch/1.9.0/)；[对应来源](https://www.fatiando.org/pooch)；[对应来源](https://www.fatiando.org/pooch/latest/changes.html)；[对应来源](https://github.com/fatiando/pooch/issues)；[对应来源](https://github.com/fatiando/pooch)。版本依据及SHA见机器索引对应`wheel:wheels/pooch-1.9.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/pooch-1.9.0/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 300. psutil — 7.2.2

- 范围/位置：B；`wheels/psutil-7.2.2-cp37-abi3-win_amd64.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2009, Jay Loden, Dave Daeschler, Giampaolo Rodola。
- 来源：[对应来源](https://pypi.org/project/psutil/7.2.2/)；[对应来源](https://github.com/giampaolo/psutil)。版本依据及SHA见机器索引对应`wheel:wheels/psutil-7.2.2-cp37-abi3-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/psutil-7.2.2/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 301. pycparser — 3.0

- 范围/位置：B；`wheels/pycparser-3.0-py3-none-any.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2008-2022, Eli Bendersky。
- 来源：[对应来源](https://pypi.org/project/pycparser/3.0/)；[对应来源](https://github.com/eliben/pycparser)。版本依据及SHA见机器索引对应`wheel:wheels/pycparser-3.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/pycparser-3.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 302. pydub — 0.25.1

- 范围/位置：B；`wheels/pydub-0.25.1-py2.py3-none-any.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2011 James Robert, http://jiaaro.com。
- 来源：[对应来源](https://pypi.org/project/pydub/0.25.1/)；[对应来源](http://pydub.com)。版本依据及SHA见机器索引对应`wheel:wheels/pydub-0.25.1-py2.py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/pydub-0.25.1/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 303. python-dateutil — 2.9.0.post0

- 范围/位置：B；`wheels/python_dateutil-2.9.0.post0-py2.py3-none-any.whl`。
- 许可：Dual License。组件版权声明：Copyright 2017- Paul Ganssle <paul@ganssle.io>；Copyright 2017- dateutil contributors (see AUTHORS file)；Copyright (c) 2003-2011 - Gustavo Niemeyer <gustavo@niemeyer.net>；Copyright (c) 2012-2014 - Tomi Pieviläinen <tomi.pievilainen@iki.fi>；Copyright (c) 2014-2016 - Yaron de Leeuw <me@jarondl.net>；Copyright (c) 2015-     - Paul Ganssle <paul@ganssle.io>；Copyright (c) 2015-     - dateutil contributors (see AUTHORS file)。
- 来源：[对应来源](https://pypi.org/project/python-dateutil/2.9.0.post0/)；[对应来源](https://dateutil.readthedocs.io/en/stable/)；[对应来源](https://github.com/dateutil/dateutil)。版本依据及SHA见机器索引对应`wheel:wheels/python_dateutil-2.9.0.post0-py2.py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/python-dateutil-2.9.0.post0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 304. python-multipart — 0.0.32

- 范围/位置：B；`wheels/python_multipart-0.0.32-py3-none-any.whl`、`2ByteASR.exe!PYZ:multipart`（0.7.0 起随主程序，MCP 依赖链）。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/python-multipart/0.0.32/)；[对应来源](https://github.com/Kludex/python-multipart)；[对应来源](https://kludex.github.io/python-multipart/)；[对应来源](https://github.com/Kludex/python-multipart/blob/master/CHANGELOG.md)。版本依据及SHA见机器索引对应`wheel:wheels/python_multipart-0.0.32-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/python-multipart-0.0.32/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 305. PyYAML — 6.0.3

- 范围/位置：B；`wheels/pyyaml-6.0.3-cp310-cp310-win_amd64.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2017-2021 Ingy döt Net；Copyright (c) 2006-2016 Kirill Simonov。
- 来源：[对应来源](https://pypi.org/project/PyYAML/6.0.3/)；[对应来源](https://github.com/yaml/pyyaml/issues)；[对应来源](https://github.com/yaml/pyyaml/actions)；[对应来源](https://pyyaml.org/wiki/PyYAMLDocumentation)；[对应来源](http://lists.sourceforge.net/lists/listinfo/yaml-core)；[对应来源](https://github.com/yaml/pyyaml)。版本依据及SHA见机器索引对应`wheel:wheels/pyyaml-6.0.3-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/PyYAML-6.0.3/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 306. PyYAML — 6.0.3

- 范围/位置：B；`wheels/pyyaml-6.0.3-cp312-cp312-win_amd64.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2017-2021 Ingy döt Net；Copyright (c) 2006-2016 Kirill Simonov。
- 来源：[对应来源](https://pypi.org/project/PyYAML/6.0.3/)；[对应来源](https://github.com/yaml/pyyaml/issues)；[对应来源](https://github.com/yaml/pyyaml/actions)；[对应来源](https://pyyaml.org/wiki/PyYAMLDocumentation)；[对应来源](http://lists.sourceforge.net/lists/listinfo/yaml-core)；[对应来源](https://github.com/yaml/pyyaml)。版本依据及SHA见机器索引对应`wheel:wheels/pyyaml-6.0.3-cp312-cp312-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/PyYAML-6.0.3/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 307. qwen-asr — 0.0.6

- 范围/位置：B；`wheels/qwen_asr-0.0.6-py3-none-any.whl`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/qwen-asr/0.0.6/)；[对应来源](https://github.com/Qwen/Qwen3-ASR)。版本依据及SHA见机器索引对应`wheel:wheels/qwen_asr-0.0.6-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/qwen-asr-0.0.6/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 308. qwen-omni-utils — 0.0.9

- 范围/位置：B；`wheels/qwen_omni_utils-0.0.9-py3-none-any.whl`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/qwen-omni-utils/0.0.9/)；[对应来源](https://github.com/QwenLM/Qwen2-VL/tree/main/qwen-vl-utils)；[对应来源](https://github.com/QwenLM/Qwen2-VL.git)；[对应来源](https://github.com/QwenLM/Qwen2-VL/issues)。版本依据及SHA见机器索引对应`wheel:wheels/qwen_omni_utils-0.0.9-py3-none-any.whl`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 309. requests — 2.33.0

- 范围/位置：B；`wheels/requests-2.33.0-py3-none-any.whl`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/requests/2.33.0/)；[对应来源](https://requests.readthedocs.io)；[对应来源](https://github.com/psf/requests)。版本依据及SHA见机器索引对应`wheel:wheels/requests-2.33.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/requests-2.33.0/LICENSE)；[NOTICE](materials/wheel/requests-2.33.0/NOTICE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 310. rich — 15.0.0

- 范围/位置：B；`wheels/rich-15.0.0-py3-none-any.whl`、`2ByteASR.exe!PYZ:rich`（0.7.0 起随主程序，MCP 依赖链）。
- 许可：MIT。组件版权声明：Copyright (c) 2020 Will McGugan。
- 来源：[对应来源](https://pypi.org/project/rich/15.0.0/)；[对应来源](https://rich.readthedocs.io/en/latest/)；[对应来源](https://github.com/Textualize/rich)。版本依据及SHA见机器索引对应`wheel:wheels/rich-15.0.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/rich-15.0.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 311. ruamel.yaml — 0.18.17

- 范围/位置：B；`wheels/ruamel_yaml-0.18.17-py3-none-any.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2014-2025 Anthon van der Neut, Ruamel bvba。
- 来源：[对应来源](https://pypi.org/project/ruamel.yaml/0.18.17/)；[对应来源](https://sourceforge.net/p/ruamel-yaml/)；[对应来源](https://sourceforge.net/p/ruamel-yaml/code/ci/default/tree/)；[对应来源](https://sourceforge.net/p/ruamel-yaml/tickets/)；[对应来源](https://yaml.dev/doc/ruamel.yaml)。版本依据及SHA见机器索引对应`wheel:wheels/ruamel_yaml-0.18.17-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/ruamel.yaml-0.18.17/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 312. ruamel.yaml.clib — 0.2.15

- 范围/位置：B；`wheels/ruamel_yaml_clib-0.2.15-cp310-cp310-win_amd64.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2019-2025 Anthon van der Neut, Ruamel bvba。
- 来源：[对应来源](https://pypi.org/project/ruamel.yaml.clib/0.2.15/)；[对应来源](https://sourceforge.net/p/ruamel-yaml-clib/)；[对应来源](https://sourceforge.net/p/ruamel-yaml-clib/code/ci/default/tree/)；[对应来源](https://sourceforge.net/p/ruamel-yaml-clib/tickets/)；[对应来源](https://yaml.dev/doc/ruamel.yaml.clib/)。版本依据及SHA见机器索引对应`wheel:wheels/ruamel_yaml_clib-0.2.15-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/ruamel.yaml.clib-0.2.15/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 313. safehttpx — 0.1.7

- 范围/位置：B；`wheels/safehttpx-0.1.7-py3-none-any.whl`。
- 许可：元数据未声明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/safehttpx/0.1.7/)；[对应来源](https://github.com/gradio-app/safehttpx)。版本依据及SHA见机器索引对应`wheel:wheels/safehttpx-0.1.7-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/safehttpx-0.1.7/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 314. safetensors — 0.8.0

- 范围/位置：B；`wheels/safetensors-0.8.0-cp310-abi3-win_amd64.whl`。
- 许可：元数据未声明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/safetensors/0.8.0/)；[对应来源](https://github.com/huggingface/safetensors)。版本依据及SHA见机器索引对应`wheel:wheels/safetensors-0.8.0-cp310-abi3-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/safetensors-0.8.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 315. scikit-learn — 1.7.2

- 范围/位置：B；`wheels/scikit_learn-1.7.2-cp310-cp310-win_amd64.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2007-2024 The scikit-learn developers.；Copyright (c) 2022 Consortium for Python Data API Standards；Copyright (c) 2024 Consortium for Python Data API Standards。
- 来源：[对应来源](https://pypi.org/project/scikit-learn/1.7.2/)；[对应来源](https://scikit-learn.org)；[对应来源](https://github.com/scikit-learn/scikit-learn)；[对应来源](https://pypi.org/project/scikit-learn/#files)；[对应来源](https://github.com/scikit-learn/scikit-learn/issues)；[对应来源](https://scikit-learn.org/stable/whats_new)。版本依据及SHA见机器索引对应`wheel:wheels/scikit_learn-1.7.2-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[COPYING](materials/wheel/scikit-learn-1.7.2/COPYING)；[LICENSE](materials/wheel/scikit-learn-1.7.2/LICENSE)；[8b2e8a4aa8-LICENSE](materials/wheel/scikit-learn-1.7.2/8b2e8a4aa8-LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 316. scipy — 1.15.3

- 范围/位置：B；`wheels/scipy-1.15.3-cp310-cp310-win_amd64.whl`。
- 许可：Copyright (c) 2001-2002 Enthought, Inc. 2003-2024, SciPy Developers. All rights reserved. Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following。组件版权声明：Copyright (C) 2010-2019 Max-Planck-Society；Copyright (c) 1996-2008 Rice University.；Copyright (c) 2001-2011 - Scilab Enterprises；Copyright (c) 2010 - Jordi Gutiérrez Hermoso (Octave patch)；Copyright (c) 2007 - Sébastien Fabbro (gentoo patch)；Copyright (c) 2018, Quansight-Labs；Copyright (c) 2001-2002 Enthought, Inc. 2003-2024, SciPy Developers.。
- 来源：[对应来源](https://pypi.org/project/scipy/1.15.3/)；[对应来源](https://scipy.org/)；[对应来源](https://docs.scipy.org/doc/scipy/)；[对应来源](https://github.com/scipy/scipy)；[对应来源](https://github.com/scipy/scipy/releases)；[对应来源](https://github.com/scipy/scipy/issues)。版本依据及SHA见机器索引对应`wheel:wheels/scipy-1.15.3-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE.md](materials/wheel/scipy-1.15.3/LICENSE.md)；[COPYING](materials/wheel/scipy-1.15.3/COPYING)；[COPYING.txt](materials/wheel/scipy-1.15.3/COPYING.txt)；[LICENSE](materials/wheel/scipy-1.15.3/LICENSE)；[LICENSE.txt](materials/wheel/scipy-1.15.3/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 317. semantic-version — 2.10.0

- 范围/位置：B；`wheels/semantic_version-2.10.0-py2.py3-none-any.whl`。
- 许可：BSD。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/semantic-version/2.10.0/)；[对应来源](https://github.com/rbarrois/python-semanticversion)。版本依据及SHA见机器索引对应`wheel:wheels/semantic_version-2.10.0-py2.py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/semantic-version-2.10.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 318. sentencepiece — 0.2.2

- 范围/位置：B；`wheels/sentencepiece-0.2.2-cp310-cp310-win_amd64.whl`。
- 许可：Apache-2.0。组件版权声明：Copyright (c) 2008-2011, Susumu Yata；Copyright (c) 2010 Daisuke Okanohara All Rights Reserved.；Copyright 2008 Google Inc.  All rights reserved.。
- 来源：[对应来源](https://pypi.org/project/sentencepiece/0.2.2/)；[对应来源](https://github.com/google/sentencepiece)。版本依据及SHA见机器索引对应`wheel:wheels/sentencepiece-0.2.2-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[54da7462-LICENSE](materials/python-exact/sentencepiece-0.2.2/54da7462-LICENSE)；[85a162a6-LICENSE](materials/python-exact/sentencepiece-0.2.2/85a162a6-LICENSE)；[8e314a11-LICENSE](materials/python-exact/sentencepiece-0.2.2/8e314a11-LICENSE)；[ba5b4c16-LICENSE](materials/python-exact/sentencepiece-0.2.2/ba5b4c16-LICENSE)；[7d606f49-LICENSE](materials/python-exact/sentencepiece-0.2.2/7d606f49-LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 319. setuptools — 80.9.0

- 范围/位置：B；`wheels/setuptools-80.9.0-py3-none-any.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2010-202x The platformdirs developers；Copyright (c) 2018, Michal Horejsek；Copyright (c) 2012 Erik Rose；Copyright (c) 2021 Taneli Hukkinen；Copyright (c) 2012 Daniel Holth <dholth@fastmail.fm> and contributors。
- 来源：[对应来源](https://pypi.org/project/setuptools/80.9.0/)；[对应来源](https://github.com/pypa/setuptools)；[对应来源](https://setuptools.pypa.io/)；[对应来源](https://setuptools.pypa.io/en/stable/history.html)。版本依据及SHA见机器索引对应`wheel:wheels/setuptools-80.9.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/setuptools-80.9.0/LICENSE)；[cad1ef5bd3-LICENSE](materials/wheel/setuptools-80.9.0/cad1ef5bd3-LICENSE)；[LICENSE.APACHE](materials/wheel/setuptools-80.9.0/LICENSE.APACHE)；[LICENSE.BSD](materials/wheel/setuptools-80.9.0/LICENSE.BSD)；[NOTICE](materials/wheel/setuptools-80.9.0/NOTICE)；[5d300dbfa6-NOTICE](materials/wheel/setuptools-80.9.0/5d300dbfa6-NOTICE)；[86da0f01ae-LICENSE](materials/wheel/setuptools-80.9.0/86da0f01ae-LICENSE)；[ade78d0498-LICENSE](materials/wheel/setuptools-80.9.0/ade78d0498-LICENSE)；[cfc7749b96-LICENSE](materials/wheel/setuptools-80.9.0/cfc7749b96-LICENSE)；[09f1c8c9e9-LICENSE](materials/wheel/setuptools-80.9.0/09f1c8c9e9-LICENSE)；[b80816b0d5-LICENSE](materials/wheel/setuptools-80.9.0/b80816b0d5-LICENSE)；[6163f7987d-LICENSE](materials/wheel/setuptools-80.9.0/6163f7987d-LICENSE)；[3b2f81fe21-LICENSE](materials/wheel/setuptools-80.9.0/3b2f81fe21-LICENSE)；[LICENSE.txt](materials/wheel/setuptools-80.9.0/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 320. shellingham — 1.5.4

- 范围/位置：B；`wheels/shellingham-1.5.4-py2.py3-none-any.whl`。
- 许可：ISC License。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/shellingham/1.5.4/)；[对应来源](https://github.com/sarugaku/shellingham)。版本依据及SHA见机器索引对应`wheel:wheels/shellingham-1.5.4-py2.py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/shellingham-1.5.4/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 321. six — 1.17.0

- 范围/位置：B；`wheels/six-1.17.0-py2.py3-none-any.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2010-2024 Benjamin Peterson。
- 来源：[对应来源](https://pypi.org/project/six/1.17.0/)；[对应来源](https://github.com/benjaminp/six)。版本依据及SHA见机器索引对应`wheel:wheels/six-1.17.0-py2.py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/six-1.17.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 322. soundfile — 0.14.0

- 范围/位置：B；`wheels/soundfile-0.14.0-py2.py3-none-win_amd64.whl`。
- 许可：BSD 3-Clause License。组件版权声明：Copyright (c) 2013, Bastian Bechtold。
- 来源：[对应来源](https://pypi.org/project/soundfile/0.14.0/)；[对应来源](https://github.com/bastibe/python-soundfile)。版本依据及SHA见机器索引对应`wheel:wheels/soundfile-0.14.0-py2.py3-none-win_amd64.whl`。
- 完整原文及现有材料：[COPYING](materials/wheel/soundfile-0.14.0/COPYING)；[license_notes.md](materials/wheel/soundfile-0.14.0/license_notes.md)；[LICENSE](materials/wheel/soundfile-0.14.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 323. soxr — 1.1.0

- 范围/位置：B；`wheels/soxr-1.1.0-cp310-cp310-win_amd64.whl`。
- 许可：LGPL-2.1-or-later。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/soxr/1.1.0/)；[对应来源](https://github.com/dofuuz/python-soxr)；[对应来源](https://python-soxr.readthedocs.io)；[对应来源](https://github.com/dofuuz/python-soxr/releases)；[对应来源](https://github.com/dofuuz/python-soxr/issues)。版本依据及SHA见机器索引对应`wheel:wheels/soxr-1.1.0-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[COPYING.LGPL](materials/wheel/soxr-1.1.0/COPYING.LGPL)；[LICENSE-libsoxr.txt](materials/wheel/soxr-1.1.0/LICENSE-libsoxr.txt)；[LICENSE-PFFFT.txt](materials/wheel/soxr-1.1.0/LICENSE-PFFFT.txt)；[LICENSE.txt](materials/wheel/soxr-1.1.0/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 324. soxr — 1.1.0

- 范围/位置：B；`wheels/soxr-1.1.0-cp312-abi3-win_amd64.whl`。
- 许可：LGPL-2.1-or-later。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/soxr/1.1.0/)；[对应来源](https://github.com/dofuuz/python-soxr)；[对应来源](https://python-soxr.readthedocs.io)；[对应来源](https://github.com/dofuuz/python-soxr/releases)；[对应来源](https://github.com/dofuuz/python-soxr/issues)。版本依据及SHA见机器索引对应`wheel:wheels/soxr-1.1.0-cp312-abi3-win_amd64.whl`。
- 完整原文及现有材料：[COPYING.LGPL](materials/wheel/soxr-1.1.0/COPYING.LGPL)；[LICENSE-libsoxr.txt](materials/wheel/soxr-1.1.0/LICENSE-libsoxr.txt)；[LICENSE-PFFFT.txt](materials/wheel/soxr-1.1.0/LICENSE-PFFFT.txt)；[LICENSE.txt](materials/wheel/soxr-1.1.0/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 325. soynlp — 0.0.493

- 范围/位置：B；`wheels/soynlp-0.0.493-py3-none-any.whl`。
- 许可：UNKNOWN。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/soynlp/0.0.493/)；[对应来源](https://github.com/lovit/soynlp)。版本依据及SHA见机器索引对应`wheel:wheels/soynlp-0.0.493-py3-none-any.whl`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 326. speechbrain — 1.0.3

- 范围/位置：B；`wheels/speechbrain-1.0.3-py3-none-any.whl`。
- 许可：元数据未声明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/speechbrain/1.0.3/)；[对应来源](https://speechbrain.github.io/)。版本依据及SHA见机器索引对应`wheel:wheels/speechbrain-1.0.3-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/speechbrain-1.0.3/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 327. sympy — 1.14.0

- 范围/位置：B；`wheels/sympy-1.14.0-py3-none-any.whl`。
- 许可：BSD。组件版权声明：Copyright 2016, latex2sympy；Copyright (c) 2006-2023 SymPy Development Team。
- 来源：[对应来源](https://pypi.org/project/sympy/1.14.0/)；[对应来源](https://github.com/sympy/sympy)。版本依据及SHA见机器索引对应`wheel:wheels/sympy-1.14.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/sympy-1.14.0/LICENSE.txt)；[LICENSE](materials/wheel/sympy-1.14.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 328. tokenizers — 0.22.2

- 范围/位置：B；`wheels/tokenizers-0.22.2-cp39-abi3-win_amd64.whl`。
- 许可：元数据未声明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/tokenizers/0.22.2/)；[对应来源](https://github.com/huggingface/tokenizers)。版本依据及SHA见机器索引对应`wheel:wheels/tokenizers-0.22.2-cp39-abi3-win_amd64.whl`。
- 完整原文及现有材料：[ce7b22be-LICENSE](materials/python-exact/tokenizers-0.22.2/ce7b22be-LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 329. tomlkit — 0.14.0

- 范围/位置：B；`wheels/tomlkit-0.14.0-py3-none-any.whl`。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Sébastien Eustace。
- 来源：[对应来源](https://pypi.org/project/tomlkit/0.14.0/)；[对应来源](https://github.com/sdispater/tomlkit)。版本依据及SHA见机器索引对应`wheel:wheels/tomlkit-0.14.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/tomlkit-0.14.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 330. torch — 2.11.0+cpu

- 范围/位置：B；`wheels/torch-2.11.0+cpu-cp310-cp310-win_amd64.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2016-     Facebook, Inc            (Adam Paszke)；Copyright (c) 2014-     Facebook, Inc            (Soumith Chintala)；Copyright (c) 2011-2014 Idiap Research Institute (Ronan Collobert)；Copyright (c) 2012-2014 Deepmind Technologies    (Koray Kavukcuoglu)；Copyright (c) 2011-2012 NEC Laboratories America (Koray Kavukcuoglu)；Copyright (c) 2011-2013 NYU                      (Clement Farabet)；Copyright (c) 2006-2010 NEC Laboratories America (Ronan Collobert, Leon Bottou, Iain Melvin, Jason Weston)；Copyright (c) 2006      Idiap Research Institute (Samy Bengio)；Copyright (c) 2001-2004 Idiap Research Institute (Ronan Collobert, Samy Bengio, Johnny Mariethoz)；Copyright (c) 2016-present, Facebook Inc. All rights reserved.；Copyright (c) 2016 Facebook Inc.；Copyright (c) 2015 Google Inc.；Copyright (c) 2015 Yangqing Jia；Copyright 2019-2020 Kakao Brain；Copyright (c) 2022 Cruise LLC.；Copyright (c) 2024 Tri Dao.；Copyright (c) 2021, 2023-2025 Arm Limited and/or its affiliates；Copyright(c) 2013, 2014, 2015, the respective contributors；Copyright(c) 2015, 2016 the respective contributors。
- 来源：[对应来源](https://pypi.org/project/torch/2.11.0%2Bcpu/)；[对应来源](https://pytorch.org)；[对应来源](https://github.com/pytorch/pytorch)；[对应来源](https://pytorch.org/docs)；[对应来源](https://github.com/pytorch/pytorch/issues)；[对应来源](https://discuss.pytorch.org)。版本依据及SHA见机器索引对应`wheel:wheels/torch-2.11.0+cpu-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/torch-2.11.0_cpu/LICENSE)；[NOTICE](materials/wheel/torch-2.11.0_cpu/NOTICE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：BSD式主许可及wheel内完整第三方许可/NOTICE；逐项识别内嵌本地库。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：实际附带CPU wheel；不要写成未附带PyTorch，也不要将构建机cu128许可误报为CUDA二进制已附带。

## 331. torch — 2.11.0+cpu

- 范围/位置：B；`wheels/torch-2.11.0+cpu-cp312-cp312-win_amd64.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2016-     Facebook, Inc            (Adam Paszke)；Copyright (c) 2014-     Facebook, Inc            (Soumith Chintala)；Copyright (c) 2011-2014 Idiap Research Institute (Ronan Collobert)；Copyright (c) 2012-2014 Deepmind Technologies    (Koray Kavukcuoglu)；Copyright (c) 2011-2012 NEC Laboratories America (Koray Kavukcuoglu)；Copyright (c) 2011-2013 NYU                      (Clement Farabet)；Copyright (c) 2006-2010 NEC Laboratories America (Ronan Collobert, Leon Bottou, Iain Melvin, Jason Weston)；Copyright (c) 2006      Idiap Research Institute (Samy Bengio)；Copyright (c) 2001-2004 Idiap Research Institute (Ronan Collobert, Samy Bengio, Johnny Mariethoz)；Copyright (c) 2016-present, Facebook Inc. All rights reserved.；Copyright (c) 2016 Facebook Inc.；Copyright (c) 2015 Google Inc.；Copyright (c) 2015 Yangqing Jia；Copyright 2019-2020 Kakao Brain；Copyright (c) 2022 Cruise LLC.；Copyright (c) 2024 Tri Dao.；Copyright (c) 2021, 2023-2025 Arm Limited and/or its affiliates；Copyright(c) 2013, 2014, 2015, the respective contributors；Copyright(c) 2015, 2016 the respective contributors。
- 来源：[对应来源](https://pypi.org/project/torch/2.11.0%2Bcpu/)；[对应来源](https://pytorch.org)；[对应来源](https://github.com/pytorch/pytorch)；[对应来源](https://pytorch.org/docs)；[对应来源](https://github.com/pytorch/pytorch/issues)；[对应来源](https://discuss.pytorch.org)。版本依据及SHA见机器索引对应`wheel:wheels/torch-2.11.0+cpu-cp312-cp312-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/torch-2.11.0_cpu/LICENSE)；[NOTICE](materials/wheel/torch-2.11.0_cpu/NOTICE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：BSD式主许可及wheel内完整第三方许可/NOTICE；逐项识别内嵌本地库。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：实际附带CPU wheel；不要写成未附带PyTorch，也不要将构建机cu128许可误报为CUDA二进制已附带。

## 332. torchaudio — 2.11.0+cpu

- 范围/位置：B；`wheels/torchaudio-2.11.0+cpu-cp310-cp310-win_amd64.whl`。
- 许可：元数据未声明。组件版权声明：Copyright (c) 2017 Facebook Inc. (Soumith Chintala),。
- 来源：[对应来源](https://pypi.org/project/torchaudio/2.11.0%2Bcpu/)；[对应来源](https://github.com/pytorch/audio)。版本依据及SHA见机器索引对应`wheel:wheels/torchaudio-2.11.0+cpu-cp310-cp310-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/torchaudio-2.11.0_cpu/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：BSD式主许可及wheel内完整第三方许可/NOTICE；逐项识别内嵌本地库。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：实际附带CPU wheel；不要写成未附带PyTorch，也不要将构建机cu128许可误报为CUDA二进制已附带。

## 333. torchaudio — 2.11.0+cpu

- 范围/位置：B；`wheels/torchaudio-2.11.0+cpu-cp312-cp312-win_amd64.whl`。
- 许可：元数据未声明。组件版权声明：Copyright (c) 2017 Facebook Inc. (Soumith Chintala),。
- 来源：[对应来源](https://pypi.org/project/torchaudio/2.11.0%2Bcpu/)；[对应来源](https://github.com/pytorch/audio)。版本依据及SHA见机器索引对应`wheel:wheels/torchaudio-2.11.0+cpu-cp312-cp312-win_amd64.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/torchaudio-2.11.0_cpu/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：BSD式主许可及wheel内完整第三方许可/NOTICE；逐项识别内嵌本地库。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：实际附带CPU wheel；不要写成未附带PyTorch，也不要将构建机cu128许可误报为CUDA二进制已附带。

## 334. transformers — 4.57.6

- 范围/位置：B；`wheels/transformers-4.57.6-py3-none-any.whl`。
- 许可：Apache 2.0 License。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/transformers/4.57.6/)；[对应来源](https://github.com/huggingface/transformers)。版本依据及SHA见机器索引对应`wheel:wheels/transformers-4.57.6-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/transformers-4.57.6/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 335. transformers — 5.14.1

- 范围/位置：B；`wheels/transformers-5.14.1-py3-none-any.whl`。
- 许可：Apache 2.0 License。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/transformers/5.14.1/)；[对应来源](https://github.com/huggingface/transformers)。版本依据及SHA见机器索引对应`wheel:wheels/transformers-5.14.1-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/transformers-5.14.1/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 336. typing_extensions — 4.16.0

- 范围/位置：B；`wheels/typing_extensions-4.16.0-py3-none-any.whl`。
- 许可：PSF-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/typing_extensions/4.16.0/)；[对应来源](https://github.com/python/typing_extensions/issues)；[对应来源](https://github.com/python/typing_extensions/blob/main/CHANGELOG.md)；[对应来源](https://typing-extensions.readthedocs.io/)；[对应来源](https://github.com/python/typing_extensions)；[对应来源](https://github.com/python/typing/discussions)。版本依据及SHA见机器索引对应`wheel:wheels/typing_extensions-4.16.0-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE](materials/wheel/typing_extensions-4.16.0/LICENSE)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 337. Werkzeug — 3.1.8

- 范围/位置：B；`wheels/werkzeug-3.1.8-py3-none-any.whl`。
- 许可：BSD-3-Clause。组件版权声明：Copyright 2007 Pallets。
- 来源：[对应来源](https://pypi.org/project/Werkzeug/3.1.8/)；[对应来源](https://werkzeug.palletsprojects.com/page/changes/)；[对应来源](https://discord.gg/pallets)；[对应来源](https://werkzeug.palletsprojects.com/)；[对应来源](https://palletsprojects.com/donate)；[对应来源](https://github.com/pallets/werkzeug/)。版本依据及SHA见机器索引对应`wheel:wheels/werkzeug-3.1.8-py3-none-any.whl`。
- 完整原文及现有材料：[LICENSE.txt](materials/wheel/Werkzeug-3.1.8/LICENSE.txt)
- 用途/集成：原wheel归档随包，模型准备时安装到私有Python环境；修改/补丁：80个归档均匹配随包model_wheels.json的SHA256；不等于全部逐一重验上游。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 338. aliyun-python-sdk-core — 2.16.0

- 范围/位置：B；`2ByteASR.exe!PYZ:aliyunsdkcore`、`aliyunsdkcore/`。
- 许可：Apache License 2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/aliyun-python-sdk-core/2.16.0/)。版本依据及SHA见机器索引对应`frozen:aliyun-python-sdk-core`。
- 完整原文及现有材料：[LICENSE](materials/frozen/aliyun-python-sdk-core-2.16.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 339. aliyun-python-sdk-kms — 2.16.5

- 范围/位置：B；`2ByteASR.exe!PYZ:aliyunsdkkms`、`aliyunsdkkms/`。
- 许可：Apache。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/aliyun-python-sdk-kms/2.16.5/)。版本依据及SHA见机器索引对应`frozen:aliyun-python-sdk-kms`。
- 完整原文及现有材料：[LICENSE](materials/frozen/aliyun-python-sdk-kms-2.16.5/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 340. attrs — 26.1.0

- 范围/位置：B；`2ByteASR.exe!PYZ:attrs`、`attrs/`。
- 许可：MIT。组件版权声明：Copyright (c) 2015 Hynek Schlawack and the attrs contributors。
- 来源：[对应来源](https://pypi.org/project/attrs/26.1.0/)。版本依据及SHA见机器索引对应`frozen:attrs`。
- 完整原文及现有材料：[LICENSE](materials/frozen/attrs-26.1.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 341. av — 17.1.0

- 范围/位置：B；`2ByteASR.exe!PYZ:av`、`av/`。
- 许可：BSD-3-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/av/17.1.0/)。版本依据及SHA见机器索引对应`frozen:av`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/av-17.1.0/LICENSE.txt)；[pyav-source.tar.gz](source-materials/pyav-17.1.0/pyav-source.tar.gz)；[pyav-ffmpeg-build-source.tar.gz](source-materials/pyav-17.1.0/pyav-ffmpeg-build-source.tar.gz)；[ffmpeg-source.tar.xz](source-materials/pyav-17.1.0/ffmpeg-source.tar.xz)；[COPYING.LGPLv2.1](materials/pyav-codecs/ffmpeg-source/COPYING.LGPLv2.1)；[COPYING.GPLv2](materials/pyav-codecs/ffmpeg-source/COPYING.GPLv2)；[COPYING.LGPLv3](materials/pyav-codecs/ffmpeg-source/COPYING.LGPLv3)；[COPYING.GPLv3](materials/pyav-codecs/ffmpeg-source/COPYING.GPLv3)；[x264-source.tar.bz2](source-materials/pyav-17.1.0/x264-source.tar.bz2)；[COPYING](materials/pyav-codecs/x264-source/COPYING)；[x265-source.tar.gz](source-materials/pyav-17.1.0/x265-source.tar.gz)；[COPYING](materials/pyav-codecs/x265-source/COPYING)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位；新增：pyav-ffmpeg README写x264 32c3b801，但pkg.py固定b35605ac；后者源码SHA已匹配上游脚本，DLL源码对应关系仍未闭合。x2654.2源码和原文已取得，不等于组合授权问题已解决。。

## 342. brotli — 1.2.0

- 范围/位置：B；`2ByteASR.exe!PYZ:brotli`、`brotli/`。
- 许可：MIT。组件版权声明：Copyright (c) 2009, 2010, 2013-2016 by the Brotli Authors.。
- 来源：[对应来源](https://pypi.org/project/brotli/1.2.0/)。版本依据及SHA见机器索引对应`frozen:brotli`。
- 完整原文及现有材料：[LICENSE](materials/frozen/brotli-1.2.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 343. certifi — 2026.7.22

- 范围/位置：B；`2ByteASR.exe!PYZ:certifi`、`certifi/`。
- 许可：MPL-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/certifi/2026.7.22/)。版本依据及SHA见机器索引对应`frozen:certifi`。
- 完整原文及现有材料：[LICENSE](materials/frozen/certifi-2026.7.22/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 344. cffi — 2.1.0

- 范围/位置：B；`2ByteASR.exe!PYZ:cffi`、`cffi/`。
- 许可：MIT-0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/cffi/2.1.0/)。版本依据及SHA见机器索引对应`frozen:cffi`。
- 完整原文及现有材料：[LICENSE](materials/frozen/cffi-2.1.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 345. charset-normalizer — 3.4.9

- 范围/位置：B；`2ByteASR.exe!PYZ:charset_normalizer`、`charset_normalizer/`。
- 许可：MIT。组件版权声明：Copyright (c) 2025 TAHRI Ahmed R.。
- 来源：[对应来源](https://pypi.org/project/charset-normalizer/3.4.9/)。版本依据及SHA见机器索引对应`frozen:charset-normalizer`。
- 完整原文及现有材料：[LICENSE](materials/frozen/charset-normalizer-3.4.9/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 346. colorama — 0.4.6

- 范围/位置：B；`2ByteASR.exe!PYZ:colorama`、`colorama/`。
- 许可：未声明。组件版权声明：Copyright (c) 2010 Jonathan Hartley。
- 来源：[对应来源](https://pypi.org/project/colorama/0.4.6/)。版本依据及SHA见机器索引对应`frozen:colorama`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/colorama-0.4.6/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 347. comtypes — 1.4.16

- 范围/位置：B；`2ByteASR.exe!PYZ:comtypes`、`comtypes/`。
- 许可：MIT。组件版权声明：Copyright (c) 2006-2013, Thomas Heller.；Copyright (c) 2014, Comtypes Developers.。
- 来源：[对应来源](https://pypi.org/project/comtypes/1.4.16/)。版本依据及SHA见机器索引对应`frozen:comtypes`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/comtypes-1.4.16/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 348. crcmod — 1.7

- 范围/位置：B；`2ByteASR.exe!PYZ:crcmod`、`crcmod/`。
- 许可：MIT。组件版权声明：Copyright (c) 2010  Raymond L. Buvel；Copyright (c) 2010  Craig McQueen。
- 来源：[对应来源](https://pypi.org/project/crcmod/1.7/)。版本依据及SHA见机器索引对应`frozen:crcmod`。
- 完整原文及现有材料：[LICENSE](materials/frozen/crcmod-1.7/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 349. cryptography — 50.0.0

- 范围/位置：B；`2ByteASR.exe!PYZ:cryptography`、`cryptography/`。
- 许可：Apache-2.0 OR BSD-3-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/cryptography/50.0.0/)。版本依据及SHA见机器索引对应`frozen:cryptography`。
- 完整原文及现有材料：[LICENSE](materials/frozen/cryptography-50.0.0/LICENSE)；[LICENSE.APACHE](materials/frozen/cryptography-50.0.0/LICENSE.APACHE)；[LICENSE.BSD](materials/frozen/cryptography-50.0.0/LICENSE.BSD)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 350. Cython — 3.2.9

- 范围/位置：B；`2ByteASR.exe!PYZ:cython`、`cython/`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/Cython/3.2.9/)。版本依据及SHA见机器索引对应`frozen:Cython`。
- 完整原文及现有材料：[898377e0-COPYING.txt](materials/python-exact/Cython-3.2.9/898377e0-COPYING.txt)；[4adcfb77-LICENSE.txt](materials/python-exact/Cython-3.2.9/4adcfb77-LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 351. idna — 3.18

- 范围/位置：B；`2ByteASR.exe!PYZ:idna`、`idna/`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2013-2026, Kim Davies and contributors.。
- 来源：[对应来源](https://pypi.org/project/idna/3.18/)。版本依据及SHA见机器索引对应`frozen:idna`。
- 完整原文及现有材料：[LICENSE.md](materials/frozen/idna-3.18/LICENSE.md)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 352. jieba — 0.42.1

- 范围/位置：B；`2ByteASR.exe!PYZ:jieba`、`jieba/`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/jieba/0.42.1/)。版本依据及SHA见机器索引对应`frozen:jieba`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 353. jmespath — 0.10.0

- 范围/位置：B；`2ByteASR.exe!PYZ:jmespath`、`jmespath/`。
- 许可：MIT。组件版权声明：Copyright (c) 2013 Amazon.com, Inc. or its affiliates.  All Rights Reserved。
- 来源：[对应来源](https://pypi.org/project/jmespath/0.10.0/)。版本依据及SHA见机器索引对应`frozen:jmespath`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/jmespath-0.10.0/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 354. jsonschema — 4.26.0

- 范围/位置：B；`2ByteASR.exe!PYZ:jsonschema`、`jsonschema/`。
- 许可：MIT。组件版权声明：Copyright (c) 2013 Julian Berman。
- 来源：[对应来源](https://pypi.org/project/jsonschema/4.26.0/)。版本依据及SHA见机器索引对应`frozen:jsonschema`。
- 完整原文及现有材料：[COPYING](materials/frozen/jsonschema-4.26.0/COPYING)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 355. jsonschema-specifications — 2025.9.1

- 范围/位置：B；`2ByteASR.exe!PYZ:jsonschema_specifications`、`jsonschema_specifications/`。
- 许可：MIT。组件版权声明：Copyright (c) 2022 Julian Berman。
- 来源：[对应来源](https://pypi.org/project/jsonschema-specifications/2025.9.1/)。版本依据及SHA见机器索引对应`frozen:jsonschema-specifications`。
- 完整原文及现有材料：[COPYING](materials/frozen/jsonschema-specifications-2025.9.1/COPYING)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 356. MarkupSafe — 3.0.3

- 范围/位置：B；`2ByteASR.exe!PYZ:markupsafe`、`markupsafe/`。
- 许可：BSD-3-Clause。组件版权声明：Copyright 2010 Pallets。
- 来源：[对应来源](https://pypi.org/project/MarkupSafe/3.0.3/)。版本依据及SHA见机器索引对应`frozen:MarkupSafe`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/MarkupSafe-3.0.3/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 357. numpy — 2.2.6

- 范围/位置：B；`2ByteASR.exe!PYZ:numpy`、`numpy/`。
- 许可：Copyright (c) 2005-2024, NumPy Developers. All rights reserved. Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met: * Redistributions of source code。组件版权声明：Copyright (c) 2005-2024, NumPy Developers.。
- 来源：[对应来源](https://pypi.org/project/numpy/2.2.6/)。版本依据及SHA见机器索引对应`frozen:numpy`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/numpy-2.2.6/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 358. oss2 — 2.19.1

- 范围/位置：B；`2ByteASR.exe!PYZ:oss2`、`oss2/`。
- 许可：未声明。组件版权声明：Copyright (c) 2015 aliyun.com。
- 来源：[对应来源](https://pypi.org/project/oss2/2.19.1/)。版本依据及SHA见机器索引对应`frozen:oss2`。
- 完整原文及现有材料：[LICENSE](materials/frozen/oss2-2.19.1/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 359. packaging — 26.2

- 范围/位置：B；`2ByteASR.exe!PYZ:packaging`、`packaging/`。
- 许可：Apache-2.0 OR BSD-2-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/packaging/26.2/)。版本依据及SHA见机器索引对应`frozen:packaging`。
- 完整原文及现有材料：[LICENSE](materials/frozen/packaging-26.2/LICENSE)；[LICENSE.APACHE](materials/frozen/packaging-26.2/LICENSE.APACHE)；[LICENSE.BSD](materials/frozen/packaging-26.2/LICENSE.BSD)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 360. pillow — 12.3.0

- 范围/位置：B；`2ByteASR.exe!PYZ:PIL`、`PIL/`。
- 许可：MIT-CMU。组件版权声明：Copyright © 1997-2011 by Secret Labs AB；Copyright © 1995-2011 by Fredrik Lundh and contributors；Copyright © 2010 by Jeffrey 'Alex' Clark and contributors；Copyright (c) 2009, 2010, 2013-2016 by the Brotli Authors.。
- 来源：[对应来源](https://pypi.org/project/pillow/12.3.0/)。版本依据及SHA见机器索引对应`frozen:pillow`。
- 完整原文及现有材料：[LICENSE](materials/frozen/pillow-12.3.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 361. platformdirs — 4.11.0

- 范围/位置：B；`2ByteASR.exe!PYZ:platformdirs`、`platformdirs/`。
- 许可：MIT。组件版权声明：Copyright (c) 2010-202x The platformdirs developers。
- 来源：[对应来源](https://pypi.org/project/platformdirs/4.11.0/)。版本依据及SHA见机器索引对应`frozen:platformdirs`。
- 完整原文及现有材料：[LICENSE](materials/frozen/platformdirs-4.11.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 362. psutil — 7.2.2

- 范围/位置：B；`2ByteASR.exe!PYZ:psutil`、`psutil/`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2009, Jay Loden, Dave Daeschler, Giampaolo Rodola。
- 来源：[对应来源](https://pypi.org/project/psutil/7.2.2/)。版本依据及SHA见机器索引对应`frozen:psutil`。
- 完整原文及现有材料：[LICENSE](materials/frozen/psutil-7.2.2/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 363. pycaw — 20251023

- 范围/位置：B；`2ByteASR.exe!PYZ:pycaw`、`pycaw/`。
- 许可：未声明。组件版权声明：Copyright (c) 2016 AndreMiras。
- 来源：[对应来源](https://pypi.org/project/pycaw/20251023/)。版本依据及SHA见机器索引对应`frozen:pycaw`。
- 完整原文及现有材料：[LICENSE](materials/frozen/pycaw-20251023/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 364. pycparser — 3.0

- 范围/位置：B；`2ByteASR.exe!PYZ:pycparser`、`pycparser/`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2008-2022, Eli Bendersky。
- 来源：[对应来源](https://pypi.org/project/pycparser/3.0/)。版本依据及SHA见机器索引对应`frozen:pycparser`。
- 完整原文及现有材料：[LICENSE](materials/frozen/pycparser-3.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 365. pycryptodome — 3.23.0

- 范围/位置：B；`2ByteASR.exe!PYZ:Crypto`、`Crypto/`。
- 许可：BSD, Public Domain。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/pycryptodome/3.23.0/)。版本依据及SHA见机器索引对应`frozen:pycryptodome`。
- 完整原文及现有材料：[LICENSE.rst](materials/frozen/pycryptodome-3.23.0/LICENSE.rst)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 366. Pygments — 2.20.0

- 范围/位置：B；`2ByteASR.exe!PYZ:pygments`、`pygments/`。
- 许可：BSD-2-Clause。组件版权声明：Copyright (c) 2006-2022 by the respective authors (see AUTHORS file).。
- 来源：[对应来源](https://pypi.org/project/Pygments/2.20.0/)。版本依据及SHA见机器索引对应`frozen:Pygments`。
- 完整原文及现有材料：[LICENSE](materials/frozen/Pygments-2.20.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 367. pypinyin — 0.55.0

- 范围/位置：B；`2ByteASR.exe!PYZ:pypinyin`、`pypinyin/`。
- 许可：MIT。组件版权声明：Copyright (c) 2016 mozillazg, 闲耘 <hotoo.cn@gmail.com>。
- 来源：[对应来源](https://pypi.org/project/pypinyin/0.55.0/)。版本依据及SHA见机器索引对应`frozen:pypinyin`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/pypinyin-0.55.0/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 368. PySide6 — 6.9.2

- 范围/位置：B；`2ByteASR.exe!PYZ:PySide6`、`PySide6/`。
- 许可：LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/PySide6/6.9.2/)。版本依据及SHA见机器索引对应`frozen:PySide6`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/frozen/PySide6-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 369. PySide6_Addons — 6.9.2

- 范围/位置：B；`2ByteASR.exe!PYZ:PySide6`、`PySide6/`。
- 许可：LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/PySide6_Addons/6.9.2/)。版本依据及SHA见机器索引对应`frozen:PySide6_Addons`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/frozen/PySide6_Addons-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 370. PySide6_Essentials — 6.9.2

- 范围/位置：B；`2ByteASR.exe!PYZ:PySide6`、`PySide6/`。
- 许可：LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/PySide6_Essentials/6.9.2/)。版本依据及SHA见机器索引对应`frozen:PySide6_Essentials`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/frozen/PySide6_Essentials-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 371. PyYAML — 6.0.3

- 范围/位置：B；`2ByteASR.exe!PYZ:yaml`、`yaml/`。
- 许可：MIT。组件版权声明：Copyright (c) 2017-2021 Ingy döt Net；Copyright (c) 2006-2016 Kirill Simonov。
- 来源：[对应来源](https://pypi.org/project/PyYAML/6.0.3/)。版本依据及SHA见机器索引对应`frozen:PyYAML`。
- 完整原文及现有材料：[LICENSE](materials/frozen/PyYAML-6.0.3/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 372. QtAwesome — 1.4.0

- 范围/位置：B；`2ByteASR.exe!PYZ:qtawesome`、`qtawesome/`。
- 许可：MIT。组件版权声明：Copyright (c) 2015 The Spyder development team。
- 来源：[对应来源](https://pypi.org/project/QtAwesome/1.4.0/)。版本依据及SHA见机器索引对应`frozen:QtAwesome`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/QtAwesome-1.4.0/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 373. QtPy — 2.4.3

- 范围/位置：B；`2ByteASR.exe!PYZ:qtpy`、`qtpy/`。
- 许可：MIT。组件版权声明：Copyright (c) 2011- QtPy contributors and others (see AUTHORS.md)。
- 来源：[对应来源](https://pypi.org/project/QtPy/2.4.3/)。版本依据及SHA见机器索引对应`frozen:QtPy`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/QtPy-2.4.3/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 374. referencing — 0.37.0

- 范围/位置：B；`2ByteASR.exe!PYZ:referencing`、`referencing/`。
- 许可：MIT。组件版权声明：Copyright (c) 2022 Julian Berman。
- 来源：[对应来源](https://pypi.org/project/referencing/0.37.0/)。版本依据及SHA见机器索引对应`frozen:referencing`。
- 完整原文及现有材料：[COPYING](materials/frozen/referencing-0.37.0/COPYING)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 375. requests — 2.33.0

- 范围/位置：B；`2ByteASR.exe!PYZ:requests`、`requests/`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/requests/2.33.0/)。版本依据及SHA见机器索引对应`frozen:requests`。
- 完整原文及现有材料：[LICENSE](materials/frozen/requests-2.33.0/LICENSE)；[NOTICE](materials/frozen/requests-2.33.0/NOTICE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 376. rpds-py — 0.30.0

- 范围/位置：B；`2ByteASR.exe!PYZ:rpds`、`rpds/`。
- 许可：MIT。组件版权声明：Copyright (c) 2023 Julian Berman。
- 来源：[对应来源](https://pypi.org/project/rpds-py/0.30.0/)。版本依据及SHA见机器索引对应`frozen:rpds-py`。
- 完整原文及现有材料：[LICENSE](materials/frozen/rpds-py-0.30.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 377. setuptools — 81.0.0

- 范围/位置：B；`2ByteASR.exe!PYZ:setuptools`、`setuptools/`。
- 许可：MIT。组件版权声明：Copyright (c) 2026 <copyright holders>；Copyright (c) 2025 <copyright holders>；Copyright (c) 2012 Erik Rose；Copyright (c) 2010-202x The platformdirs developers；Copyright (c) 2021 Taneli Hukkinen；Copyright (c) 2012 Daniel Holth <dholth@fastmail.fm> and contributors。
- 来源：[对应来源](https://pypi.org/project/setuptools/81.0.0/)。版本依据及SHA见机器索引对应`frozen:setuptools`。
- 完整原文及现有材料：[LICENSE](materials/frozen/setuptools-81.0.0/LICENSE)；[ade78d0498-LICENSE](materials/frozen/setuptools-81.0.0/ade78d0498-LICENSE)；[458502e12d-LICENSE](materials/frozen/setuptools-81.0.0/458502e12d-LICENSE)；[9755a18519-LICENSE](materials/frozen/setuptools-81.0.0/9755a18519-LICENSE)；[5a57cb4db8-LICENSE](materials/frozen/setuptools-81.0.0/5a57cb4db8-LICENSE)；[09f1c8c9e9-LICENSE](materials/frozen/setuptools-81.0.0/09f1c8c9e9-LICENSE)；[cad1ef5bd3-LICENSE](materials/frozen/setuptools-81.0.0/cad1ef5bd3-LICENSE)；[LICENSE.APACHE](materials/frozen/setuptools-81.0.0/LICENSE.APACHE)；[LICENSE.BSD](materials/frozen/setuptools-81.0.0/LICENSE.BSD)；[29e0fd62e9-LICENSE](materials/frozen/setuptools-81.0.0/29e0fd62e9-LICENSE)；[b80816b0d5-LICENSE](materials/frozen/setuptools-81.0.0/b80816b0d5-LICENSE)；[LICENSE.txt](materials/frozen/setuptools-81.0.0/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 378. shiboken6 — 6.9.2

- 范围/位置：B；`2ByteASR.exe!PYZ:shiboken6`、`shiboken6/`。
- 许可：LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/shiboken6/6.9.2/)。版本依据及SHA见机器索引对应`frozen:shiboken6`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/frozen/shiboken6-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 379. six — 1.17.0

- 范围/位置：B；`2ByteASR.exe!PYZ:six`、`six/`。
- 许可：MIT。组件版权声明：Copyright (c) 2010-2024 Benjamin Peterson。
- 来源：[对应来源](https://pypi.org/project/six/1.17.0/)。版本依据及SHA见机器索引对应`frozen:six`。
- 完整原文及现有材料：[LICENSE](materials/frozen/six-1.17.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 380. SoundCard — 0.4.6

- 范围/位置：B；`2ByteASR.exe!PYZ:soundcard`、`soundcard/`。
- 许可：BSD 3-clause。组件版权声明：Copyright (c) 2016 Bastian Bechtold。
- 来源：[对应来源](https://pypi.org/project/SoundCard/0.4.6/)。版本依据及SHA见机器索引对应`frozen:SoundCard`。
- 完整原文及现有材料：[LICENSE](materials/frozen/SoundCard-0.4.6/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 381. threadpoolctl — 3.6.0

- 范围/位置：B；`2ByteASR.exe!PYZ:threadpoolctl`、`threadpoolctl/`。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2019, threadpoolctl contributors。
- 来源：[对应来源](https://pypi.org/project/threadpoolctl/3.6.0/)。版本依据及SHA见机器索引对应`frozen:threadpoolctl`。
- 完整原文及现有材料：[LICENSE](materials/frozen/threadpoolctl-3.6.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 382. tomli — 2.4.1

- 范围/位置：B；`2ByteASR.exe!PYZ:tomli`、`tomli/`。
- 许可：MIT。组件版权声明：Copyright (c) 2021 Taneli Hukkinen。
- 来源：[对应来源](https://pypi.org/project/tomli/2.4.1/)。版本依据及SHA见机器索引对应`frozen:tomli`。
- 完整原文及现有材料：[LICENSE](materials/frozen/tomli-2.4.1/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 383. typing_extensions — 4.16.0

- 范围/位置：B；`2ByteASR.exe!PYZ:typing_extensions`、`typing_extensions/`。
- 许可：PSF-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/typing_extensions/4.16.0/)。版本依据及SHA见机器索引对应`frozen:typing_extensions`。
- 完整原文及现有材料：[LICENSE](materials/frozen/typing_extensions-4.16.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 384. urllib3 — 2.7.0

- 范围/位置：B；`2ByteASR.exe!PYZ:urllib3`、`urllib3/`。
- 许可：MIT。组件版权声明：Copyright (c) 2008-2020 Andrey Petrov and contributors.。
- 来源：[对应来源](https://pypi.org/project/urllib3/2.7.0/)。版本依据及SHA见机器索引对应`frozen:urllib3`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/urllib3-2.7.0/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 385. websockets — 16.1.1

- 范围/位置：B；`2ByteASR.exe!PYZ:websockets`、`websockets/`。
- 许可：BSD-3-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/websockets/16.1.1/)。版本依据及SHA见机器索引对应`frozen:websockets`。
- 完整原文及现有材料：[LICENSE](materials/frozen/websockets-16.1.1/LICENSE)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 386. Werkzeug — 3.1.8

- 范围/位置：B；`2ByteASR.exe!PYZ:werkzeug`、`werkzeug/`。
- 许可：BSD-3-Clause。组件版权声明：Copyright 2007 Pallets。
- 来源：[对应来源](https://pypi.org/project/Werkzeug/3.1.8/)。版本依据及SHA见机器索引对应`frozen:Werkzeug`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/Werkzeug-3.1.8/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 387. wheel — 0.45.1

- 范围/位置：B；`2ByteASR.exe!PYZ:wheel`、`wheel/`。
- 许可：未声明。组件版权声明：Copyright (c) 2012 Daniel Holth <dholth@fastmail.fm> and contributors。
- 来源：[对应来源](https://pypi.org/project/wheel/0.45.1/)。版本依据及SHA见机器索引对应`frozen:wheel`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/wheel-0.45.1/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块/CPython扩展；本地DLL见native evidence；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 388. CPython — 3.10.11

- 范围/位置：B；`python310.dll`、`python3.dll`、`base_library.zip`。
- 许可：PSF-2.0 and bundled component licenses。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://raw.githubusercontent.com/python/cpython/v3.10.11/LICENSE)。版本依据及SHA见机器索引对应`runtime:python`。
- 完整原文及现有材料：[LICENSE.txt](materials/python/3.10.11/LICENSE.txt)
- 用途/集成：PyInstaller内嵌解释器/动态DLL；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：Python 3.10.11 LICENSE及完整第三方声明；OpenSSL/Tcl/Tk/zlib等实际版本通知。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：已核实；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未发现明确的独立CPython 3.10.11完整许可交付路径，后续补齐；拆分各本地传递库来源。

## 389. PyInstaller bootloader — 6.22.2

- 范围/位置：B,E；`2ByteASR.exe`。
- 许可：GPL-2.0-or-later with PyInstaller bootloader exception。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://raw.githubusercontent.com/pyinstaller/pyinstaller/v6.22.2/COPYING.txt)。版本依据及SHA见机器索引对应`runtime:pyinstaller`。
- 完整原文及现有材料：[COPYING.txt](materials/pyinstaller/6.22.2/COPYING.txt)
- 用途/集成：构建工具E；bootloader代码嵌入EXE属B；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：COPYING及bootloader exception、对应来源。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对对应版本上游原文、传递依赖和再分发范围。

## 390. Qt6Core — 6.9.2

- 范围/位置：B；`PySide6/Qt6Core.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6Core`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6Core-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 391. Qt6DataVisualization — 6.9.2

- 范围/位置：B；`PySide6/Qt6DataVisualization.dll`。
- 许可：GPL-3.0-only OR commercial。组件版权声明：Copyright (C) 2016 The Qt Company Ltd.。
- 来源：[对应来源](https://raw.githubusercontent.com/qt/qtdatavis3d/v6.9.2/src/datavisualization/data/qbardataitem.h)。版本依据及SHA见机器索引对应`qt:Qt6DataVisualization`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6DataVisualization-6.9.2/LicenseRef-Qt-Commercial.txt)；[qbardataitem.h.txt](materials/qt/6.9.2/qbardataitem.h.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：已核实；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未见商业Qt授权凭据；GPL/LGPL全文、对应源码交付缺口；GPL模块不得按LGPL处理。

## 392. Qt6Gui — 6.9.2

- 范围/位置：B；`PySide6/Qt6Gui.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6Gui`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6Gui-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 393. Qt6Multimedia — 6.9.2

- 范围/位置：B；`PySide6/Qt6Multimedia.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6Multimedia`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6Multimedia-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 394. Qt6MultimediaWidgets — 6.9.2

- 范围/位置：B；`PySide6/Qt6MultimediaWidgets.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6MultimediaWidgets`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6MultimediaWidgets-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 395. Qt6Network — 6.9.2

- 范围/位置：B；`PySide6/Qt6Network.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6Network`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6Network-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 396. Qt6OpenGL — 6.9.2

- 范围/位置：B；`PySide6/Qt6OpenGL.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6OpenGL`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6OpenGL-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 397. Qt6OpenGLWidgets — 6.9.2

- 范围/位置：B；`PySide6/Qt6OpenGLWidgets.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6OpenGLWidgets`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6OpenGLWidgets-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 398. Qt6Pdf — 6.9.2

- 范围/位置：B；`PySide6/Qt6Pdf.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6Pdf`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6Pdf-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 399. Qt6Qml — 6.9.2

- 范围/位置：B；`PySide6/Qt6Qml.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6Qml`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6Qml-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 400. Qt6QmlMeta — 6.9.2

- 范围/位置：B；`PySide6/Qt6QmlMeta.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6QmlMeta`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6QmlMeta-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 401. Qt6QmlModels — 6.9.2

- 范围/位置：B；`PySide6/Qt6QmlModels.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6QmlModels`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6QmlModels-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 402. Qt6QmlWorkerScript — 6.9.2

- 范围/位置：B；`PySide6/Qt6QmlWorkerScript.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6QmlWorkerScript`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6QmlWorkerScript-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 403. Qt6Quick — 6.9.2

- 范围/位置：B；`PySide6/Qt6Quick.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6Quick`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6Quick-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 404. Qt6Svg — 6.9.2

- 范围/位置：B；`PySide6/Qt6Svg.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6Svg`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6Svg-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 405. Qt6Test — 6.9.2

- 范围/位置：B；`PySide6/Qt6Test.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6Test`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6Test-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 406. Qt6VirtualKeyboard — 6.9.2

- 范围/位置：B；`PySide6/Qt6VirtualKeyboard.dll`。
- 许可：GPL-3.0-only OR commercial。组件版权声明：Copyright (C) 2016 The Qt Company Ltd.。
- 来源：[对应来源](https://raw.githubusercontent.com/qt/qtvirtualkeyboard/v6.9.2/src/virtualkeyboard/qvirtualkeyboardinputcontext.h)。版本依据及SHA见机器索引对应`qt:Qt6VirtualKeyboard`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6VirtualKeyboard-6.9.2/LicenseRef-Qt-Commercial.txt)；[qvirtualkeyboardinputcontext.h.txt](materials/qt/6.9.2/qvirtualkeyboardinputcontext.h.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：已核实；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未见商业Qt授权凭据；GPL/LGPL全文、对应源码交付缺口；GPL模块不得按LGPL处理。

## 407. Qt6Widgets — 6.9.2

- 范围/位置：B；`PySide6/Qt6Widgets.dll`。
- 许可：LGPL/GPL/commercial；须按具体Qt模块及第三方代码拆分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qtforpython-6/licenses.html)。版本依据及SHA见机器索引对应`qt:Qt6Widgets`。
- 完整原文及现有材料：[LicenseRef-Qt-Commercial.txt](materials/qt/Qt6Widgets-6.9.2/LicenseRef-Qt-Commercial.txt)；[AFL-2.1.txt](materials/qt/6.9.2/qtbase/AFL-2.1.txt)；[Apache-2.0.txt](materials/qt/6.9.2/qtbase/Apache-2.0.txt)；[BSD-2-Clause.txt](materials/qt/6.9.2/qtbase/BSD-2-Clause.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/qtbase/BSD-3-Clause.txt)；[BSD-4-Clause.txt](materials/qt/6.9.2/qtbase/BSD-4-Clause.txt)；[BSL-1.0.txt](materials/qt/6.9.2/qtbase/BSL-1.0.txt)；[Bitstream-Vera.txt](materials/qt/6.9.2/qtbase/Bitstream-Vera.txt)；[CC0-1.0.txt](materials/qt/6.9.2/qtbase/CC0-1.0.txt)；[FTL.txt](materials/qt/6.9.2/qtbase/FTL.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/qtbase/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/qtbase/GPL-2.0-only.txt)；[GPL-2.0-or-later.txt](materials/qt/6.9.2/qtbase/GPL-2.0-or-later.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/qtbase/GPL-3.0-only.txt)；[HPND.txt](materials/qt/6.9.2/qtbase/HPND.txt)；[IJG.txt](materials/qt/6.9.2/qtbase/IJG.txt)；[IPL-1.0.txt](materials/qt/6.9.2/qtbase/IPL-1.0.txt)；[Imlib2.txt](materials/qt/6.9.2/qtbase/Imlib2.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/qtbase/LGPL-3.0-only.txt)；[Libpng.txt](materials/qt/6.9.2/qtbase/Libpng.txt)；[LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt](materials/qt/6.9.2/qtbase/LicenseRef-BSD-3-Clause-with-PCRE2-Binary-Like-Packages-Exception.txt)；[LicenseRef-ICC-License.txt](materials/qt/6.9.2/qtbase/LicenseRef-ICC-License.txt)；[LicenseRef-Lcs-Telegraphics.txt](materials/qt/6.9.2/qtbase/LicenseRef-Lcs-Telegraphics.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/qtbase/LicenseRef-Qt-Commercial.txt)；[LicenseRef-SHA1-Public-Domain.txt](materials/qt/6.9.2/qtbase/LicenseRef-SHA1-Public-Domain.txt)；[Linux-syscall-note.txt](materials/qt/6.9.2/qtbase/Linux-syscall-note.txt)；[MIT-Khronos-old.txt](materials/qt/6.9.2/qtbase/MIT-Khronos-old.txt)；[MIT-open-group.txt](materials/qt/6.9.2/qtbase/MIT-open-group.txt)；[MIT.txt](materials/qt/6.9.2/qtbase/MIT.txt)；[MPL-2.0.txt](materials/qt/6.9.2/qtbase/MPL-2.0.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/qtbase/Qt-GPL-exception-1.0.txt)；[SPL-1.0.txt](materials/qt/6.9.2/qtbase/SPL-1.0.txt)；[Unicode-3.0.txt](materials/qt/6.9.2/qtbase/Unicode-3.0.txt)；[X11.txt](materials/qt/6.9.2/qtbase/X11.txt)；[Xerox.txt](materials/qt/6.9.2/qtbase/Xerox.txt)；[Zlib.txt](materials/qt/6.9.2/qtbase/Zlib.txt)；[blessing.txt](materials/qt/6.9.2/qtbase/blessing.txt)；[libpng-2.0.txt](materials/qt/6.9.2/qtbase/libpng-2.0.txt)；[Apache-2.0.txt](materials/qt/6.9.2/pyside/Apache-2.0.txt)；[BSD-3-Clause.txt](materials/qt/6.9.2/pyside/BSD-3-Clause.txt)；[GFDL-1.3-no-invariants-only.txt](materials/qt/6.9.2/pyside/GFDL-1.3-no-invariants-only.txt)；[GPL-2.0-only.txt](materials/qt/6.9.2/pyside/GPL-2.0-only.txt)；[GPL-3.0-only.txt](materials/qt/6.9.2/pyside/GPL-3.0-only.txt)；[LGPL-3.0-only.txt](materials/qt/6.9.2/pyside/LGPL-3.0-only.txt)；[LicenseRef-Qt-Commercial.txt](materials/qt/6.9.2/pyside/LicenseRef-Qt-Commercial.txt)；[Qt-GPL-exception-1.0.txt](materials/qt/6.9.2/pyside/Qt-GPL-exception-1.0.txt)
- 用途/集成：动态DLL/PySide6绑定；VirtualKeyboard另有Qt输入法插件；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应6.9.2模块许可、Qt第三方声明、对应源码和补丁/构建资料；适用LGPL的替换及调试修改例外。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：模块第三方清单尚未逐项闭合；QtPdf包含PDFium等内容，不因没有QtWebEngine而消失。

## 408. FFmpeg / ffprobe (BtbN FFmpeg-Builds win64-gpl-9.0) — n9.0.2-17-g2a571b6068

- 范围/位置：B；`tools/ffmpeg/bin/ffmpeg.exe`、`tools/ffmpeg/bin/ffprobe.exe`（2026-10-14 起开发树；截至 0.7.1 的已发布安装包为 gyan 9.0-essentials，见本条末尾）。
- 许可：GPL-3.0-or-later (actual enabled build)。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://ffmpeg.org/legal.html)；[构建项目固定提交](https://github.com/BtbN/FFmpeg-Builds/tree/6c9aec5fc9a72ec3abedd1fa84db141fa18cf52b)；[Release autobuild-2026-09-30-13-08](https://github.com/BtbN/FFmpeg-Builds/releases/tag/autobuild-2026-09-30-13-08)。版本依据及SHA见机器索引对应`media:ffmpeg-cli`。
- 完整原文及现有材料：[ffmpeg-GPLv3.txt](ffmpeg-GPLv3.txt)（与包内 LICENSE.txt 逐字节相同）；[对应源码材料说明](source-materials/btbn-ffmpeg-builds-6c9aec5f/README.md)；[构建仓库快照](source-materials/btbn-ffmpeg-builds-6c9aec5f/FFmpeg-Builds-6c9aec5fc9a72ec3abedd1fa84db141fa18cf52b.tar.gz)；[依赖清单](source-materials/btbn-ffmpeg-builds-6c9aec5f/dependencies.json)；[BtbN 构建项目许可](source-materials/btbn-ffmpeg-builds-6c9aec5f/BtbN-FFmpeg-Builds-LICENSE.txt)；[版本](source-materials/build-records/btbn-ffmpeg-version.txt)；[buildconf](source-materials/build-records/btbn-ffmpeg-buildconf.txt)
- 用途/集成：独立CLI进程，文件/管道媒体接口；修改/补丁：与固定 Release 压缩包内文件逐字节相同；BtbN 不修改 FFmpeg 源码，构建补丁仅 `patches/aom`、`patches/aribb24`（在构建仓库内）。
- 源码与配套义务：FFmpeg 提交 `2a571b606854520cf89804d8030c8b328e621689`、构建脚本与补丁（已附快照），105 个依赖固定来源（依赖清单，按 §6(d) 指向上游）；GNU GPL 及版权。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：已核实；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：各静态依赖库许可原文（BSD/MIT 版权声明）逐项收集；编译工具链未按提交固定（不属对应源码，影响逐字节重建）；静态链接 libdvdcss（GPL-2.0-or-later，用户 2026-10-14 确认可随附）。

- 截至 0.7.1 的已发布安装包随附 gyan.dev 9.0-essentials（`ffmpeg.exe` `227af069…`、`ffprobe.exe` `901f0efe…`）：精确上游构建来源链、每个静态外部库版本及可实际取得的对应源码未闭合，材料见 [gyan README](source-materials/gyan-ffmpeg-9.0-essentials/README.txt)、[版本](source-materials/build-records/ffmpeg-version.txt)、[buildconf](source-materials/build-records/ffmpeg-buildconf.txt) 与 SOURCES.md。

## 409. mpv — v0.41.0-923-g7b8915bc1

- 范围/位置：B；`tools/mpv/mpv.exe`、`tools/mpv/mpv.com`。
- 许可：GPL-2.0-or-later for mpv; linked libraries may impose additional/version3 terms。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://raw.githubusercontent.com/mpv-player/mpv/7b8915bc1d/Copyright)。版本依据及SHA见机器索引对应`media:mpv`。
- 完整原文及现有材料：[mpv-Copyright.txt](materials/media/mpv-v0.41.0-923-g7b8915bc1/mpv-Copyright.txt)
- 用途/集成：独立mpv.exe + Win32 HWND嵌入 + JSON命名管道/overlay，非Python libmpv绑定；修改/补丁：未修改（2026-10-17核对：随附 `tools/mpv/` 的13个文件与上游原包 `mpv-x86_64-20260814-git-7b8915bc1d.7z` 逐字节相同，见[构建记录](source-materials/build-records/mpv-upstream-run.txt)）。
- 源码与配套义务：精确mpv/FFmpeg/libplacebo/静态依赖对应源码、补丁与构建环境/脚本；实际适用GPL全文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：已核实；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未发现独立libmpv DLL/第三方Python-mpv绑定；不要因构建参数libmpv=true误报应用使用libmpv；完整对应源码和dirty来源未建立。

- test.4定点复核：载荷mpv.exe SHA256 `09dc5c35…a0243`、配对studio_mpv.py与封存PYZ一致；既有导出回执证实该EXE/--wid/JSON管道。已纠正REVIEW错误libmpv动态绑定推断；进程边界的GPL分析与内部对应源码仍独立开放。

## 410. PyAV linked FFmpeg / x264 / x265 — PyAV 17.1.0; FFmpeg 8.1.1; build 8.1.1-2

- 范围/位置：B；`av/`、`av.libs/`、`wheels/av-17.1.0-cp310-cp310-win_amd64.whl`。
- 许可：PyAV BSD-3-Clause; FFmpeg self-reports LGPL-3.0-or-later; x264 GPL-2.0-or-later unless additional rights。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://raw.githubusercontent.com/PyAV-Org/PyAV/v17.1.0/LICENSE.txt)；[对应来源](https://github.com/PyAV-Org/pyav-ffmpeg/blob/8.1.1-2/patches/ffmpeg.patch)；[对应来源](https://code.videolan.org/videolan/x264/-/blob/32c3b801191522961102d4bea292cdb61068d0dd/COPYING)。版本依据及SHA见机器索引对应`media:pyav-ffmpeg`。
- 完整原文及现有材料：[LICENSE.txt](materials/media/PyAV_linked_FFmpeg_x264_x265-PyAV_17.1.0_FFmpeg_8.1.1_build_8.1.1-2/LICENSE.txt)；[pyav-source.tar.gz](source-materials/pyav-17.1.0/pyav-source.tar.gz)；[pyav-ffmpeg-build-source.tar.gz](source-materials/pyav-17.1.0/pyav-ffmpeg-build-source.tar.gz)；[ffmpeg-source.tar.xz](source-materials/pyav-17.1.0/ffmpeg-source.tar.xz)；[COPYING.LGPLv2.1](materials/pyav-codecs/ffmpeg-source/COPYING.LGPLv2.1)；[COPYING.GPLv2](materials/pyav-codecs/ffmpeg-source/COPYING.GPLv2)；[COPYING.LGPLv3](materials/pyav-codecs/ffmpeg-source/COPYING.LGPLv3)；[COPYING.GPLv3](materials/pyav-codecs/ffmpeg-source/COPYING.GPLv3)；[x264-source.tar.bz2](source-materials/pyav-17.1.0/x264-source.tar.bz2)；[COPYING](materials/pyav-codecs/x264-source/COPYING)；[x265-source.tar.gz](source-materials/pyav-17.1.0/x265-source.tar.gz)；[COPYING](materials/pyav-codecs/x265-source/COPYING)
- 用途/集成：同进程CPython扩展→FFmpeg DLL→x264/x265 DLL，应用正常解码/帧/导出入口import av；修改/补丁：实际wheel匹配PyPI SHA256；25个av.libs文件与该wheel一致；上游构建有移除GPL检查的补丁。
- 源码与配套义务：核清x264/x265版本许可/额外商业授权；匹配版本对应源/上游补丁/构建脚本；完整库版权许可。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：已核实；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未见编码库额外授权；在来源授权闭合前不得按纯LGPL链批准；匹配LGPL构建或额外许可方案须先列出能力影响并验证，不直接换库或减编码能力；新增：pyav-ffmpeg README写x264 32c3b801，但pkg.py固定b35605ac；后者源码SHA已匹配上游脚本，DLL源码对应关系仍未闭合。x2654.2源码和原文已取得，不等于组合授权问题已解决。。

## 411. Qt Multimedia FFmpeg — avcodec 61.19.101 / avformat 61.7.100 / avutil 59.39.100

- 范围/位置：B；`PySide6/avcodec-61.dll`、`PySide6/avformat-61.dll`、`PySide6/avutil-59.dll`。
- 许可：LGPL-2.1-or-later (binary self-report)。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://doc.qt.io/qt-6.9/qtmultimedia-attribution-ffmpeg.html)。版本依据及SHA见机器索引对应`media:qt-ffmpeg`。
- 完整原文及现有材料：[lgpl-2.1.txt](materials/common/lgpl-2.1.txt)
- 用途/集成：QtMultimedia动态加载独立FFmpeg副本；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：该Qt实际FFmpeg二进制对应源码/Qt补丁与完整第三方声明。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：不能用gyan9.0或PyAV8.1.1源码替代；完整来源尚未闭合。

## 412. Remotion compositor FFmpeg — n7.1 / @remotion/compositor-win32-x64-msvc 4.0.513

- 范围/位置：B；`renderer/node_modules/@remotion/compositor-win32-x64-msvc/`、`avcodec-61.dll`、`avformat-61.dll`。
- 许可：GPL-2.0-or-later self-report; libfdk-aac interaction unresolved。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`media:remotion-ffmpeg`。
- 完整原文及现有材料：[gpl-2.0.txt](materials/common/gpl-2.0.txt)；[config.yml](source-materials/remotion-4.0.513/splitter/.circleci/config.yml)；[build.yml](source-materials/remotion-4.0.513/splitter/.github/workflows/build.yml)；[Cargo.lock](source-materials/remotion-4.0.513/splitter/Cargo.lock)；[Cargo.toml](source-materials/remotion-4.0.513/splitter/Cargo.toml)；[Dockerfile](source-materials/remotion-4.0.513/splitter/Dockerfile)；[Dockerfile-aws](source-materials/remotion-4.0.513/splitter/Dockerfile-aws)；[README.md](source-materials/remotion-4.0.513/splitter/README.md)；[aac.patch](source-materials/remotion-4.0.513/splitter/aac.patch)；[build.rs](source-materials/remotion-4.0.513/splitter/build.rs)；[clean.mjs](source-materials/remotion-4.0.513/splitter/clean.mjs)；[compile-av1.mjs](source-materials/remotion-4.0.513/splitter/compile-av1.mjs)；[compile-fdkaac.mjs](source-materials/remotion-4.0.513/splitter/compile-fdkaac.mjs)；[compile-ffmpeg.mjs](source-materials/remotion-4.0.513/splitter/compile-ffmpeg.mjs)；[compile-libmp3lame.mjs](source-materials/remotion-4.0.513/splitter/compile-libmp3lame.mjs)；[compile-nvenc.mjs](source-materials/remotion-4.0.513/splitter/compile-nvenc.mjs)；[compile-opus.mjs](source-materials/remotion-4.0.513/splitter/compile-opus.mjs)；[compile-vpx.mjs](source-materials/remotion-4.0.513/splitter/compile-vpx.mjs)；[compile-x264.mjs](source-materials/remotion-4.0.513/splitter/compile-x264.mjs)；[compile-x265.mjs](source-materials/remotion-4.0.513/splitter/compile-x265.mjs)；[compile-zimg.mjs](source-materials/remotion-4.0.513/splitter/compile-zimg.mjs)；[const.mjs](source-materials/remotion-4.0.513/splitter/const.mjs)；[fdk-aac-free.patch](source-materials/remotion-4.0.513/splitter/fdk-aac-free.patch)；[fix-links.mjs](source-materials/remotion-4.0.513/splitter/fix-links.mjs)；[fix-linux-links.mjs](source-materials/remotion-4.0.513/splitter/fix-linux-links.mjs)；[get-from-docker.mjs](source-materials/remotion-4.0.513/splitter/get-from-docker.mjs)；[hevc_ps.patch](source-materials/remotion-4.0.513/splitter/hevc_ps.patch)；[main.rs](source-materials/remotion-4.0.513/splitter/main.rs)；[x265-api.patch](source-materials/remotion-4.0.513/splitter/x265-api.patch)；[zip.mjs](source-materials/remotion-4.0.513/splitter/zip.mjs)；[sys-SOURCE.md](source-materials/remotion-4.0.513/sys-SOURCE.md)；[remotion-Cargo.lock](source-materials/remotion-4.0.513/remotion-Cargo.lock)；[remotion-Cargo.toml](source-materials/remotion-4.0.513/remotion-Cargo.toml)；[remotion-compositor-build.ts](source-materials/remotion-4.0.513/remotion-compositor-build.ts)；[remotion-ffmpeg-license.mdx](source-materials/remotion-4.0.513/remotion-ffmpeg-license.mdx)；[ffmpeg-7.1.tar.xz](source-materials/remotion-4.0.513/ffmpeg-7.1.tar.xz)；[x265-419182243-source.tar.gz](source-materials/remotion-4.0.513/x265-419182243-source.tar.gz)；[x265-419182243-COPYING.txt](source-materials/remotion-4.0.513/x265-419182243-COPYING.txt)；[x264-source.tar.bz2](source-materials/pyav-17.1.0/x264-source.tar.bz2)
- 用途/集成：Remotion子进程/原生compositor动态链接；部分DLL又被复制到冻结根目录；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：特定n7.1构建完整对应源码/补丁与所有编码库授权证明。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未建立此精确FFmpeg构建的源码/授权链；不据配置字符串独断整个包nonfree，也不予放行；compositor实际avcodec内嵌x264 r3222 b35605a、x265 3.4+28-419182243；对应基础源码已补，Windows预编译库构建参数/补丁与fdk-aac-free原文尚未闭合；不能与PyAV的x264矛盾混写。。

- 构建资料许可纠正：39ddfbb树无LICENSE/整体GPL声明；不能套Remotion主仓库许可。原样20件从明确GPL-2.0-or-later的50b6a0c0提供于[splitter-licensed/](source-materials/remotion-4.0.513/splitter-licensed/NOTICE.md)，每件blob同39；9件不同旧文件未获此授权。脚本/补丁许可与产出FDK混合二进制许可分开；Rust/Cargo源缺失已补，不再列缺，仅相容授权/实际静态输入开放。

## 413. Node.js — 24.13.0

- 范围/位置：B；`tools/node/node.exe`。
- 许可：MIT plus bundled notices。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://raw.githubusercontent.com/nodejs/node/v24.13.0/LICENSE)。版本依据及SHA见机器索引对应`runtime:node`。
- 完整原文及现有材料：[node-LICENSE.txt](materials/runtime/Node.js-24.13.0/node-LICENSE.txt)
- 用途/集成：应用自带Node运行renderer子进程；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：已核实；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未重建二进制；保留版本来源记录。

## 414. Chrome Headless Shell — 149.0.7790.0

- 范围/位置：B；`renderer/node_modules/.remotion/chrome-headless-shell/`。
- 许可：Chromium BSD and numerous bundled third-party licenses。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`runtime:chromium`。
- 完整原文及现有材料：[LICENSE.headless_shell](materials/runtime/Chrome_Headless_Shell-149.0.7790.0/LICENSE.headless_shell)
- 用途/集成：Remotion自带headless Chromium独立渲染进程；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：该2MB原文确实随包，但未逐项拆分Chrome全部传递组件及对应源码/构建revision；不能把它等同系统Chrome。

## 415. MOSS-Transcribe-Diarize — eda4b9f13f1574765a80438c9797780a9bd48112

- 范围/位置：B；`third_party/MOSS-Transcribe-Diarize`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://github.com/OpenMOSS/MOSS-Transcribe-Diarize.git)；[对应来源](https://raw.githubusercontent.com/OpenMOSS/MOSS-Transcribe-Diarize/eda4b9f13f1574765a80438c9797780a9bd48112/LICENSE)。版本依据及SHA见机器索引对应`source:moss`。
- 完整原文及现有材料：[LICENSE](materials/source/MOSS-Transcribe-Diarize-eda4b9f13f1574765a80438c9797780a9bd48112/LICENSE)
- 用途/集成：源码随包供私有模型Python运行；修改/补丁：本地仓库HEAD匹配锁定revision且status为空；包内子集匹配构建快照。
- 源码与配套义务：Apache-2.0正文、上游版权和NOTICE（如有）；修改文件显著变更说明；保存本地补丁。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：已核实；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：如公开源码包把忽略的third_party目录纳入，也归A；当前Git不跟踪该目录。

## 416. FireRedASR2S — 4e7d9aaf4482a47cec1724807026b9b151926eb5

- 范围/位置：B；`third_party/FireRedASR2S`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://github.com/FireRedTeam/FireRedASR2S.git)；[对应来源](https://raw.githubusercontent.com/FireRedTeam/FireRedASR2S/4e7d9aaf4482a47cec1724807026b9b151926eb5/LICENSE)。版本依据及SHA见机器索引对应`source:firered`。
- 完整原文及现有材料：[LICENSE](materials/source/FireRedASR2S-4e7d9aaf4482a47cec1724807026b9b151926eb5/LICENSE)；[firered-local.patch](source-materials/build-records/firered-local.patch)；[firered-current-with-notices.patch](source-materials/build-records/firered-current-with-notices.patch)
- 用途/集成：源码随包供私有模型Python运行；修改/补丁：5处实质修改、49处仅换行变化、6文件精确匹配；53上游文件未分发。
- 源码与配套义务：Apache-2.0正文、上游版权和NOTICE（如有）；修改文件显著变更说明；保存本地补丁。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：已核实；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：FireRed五处修改需明确标识；不能只写未修改或只链接主分支。

## 417. OpenMOSS-Team/MOSS-Transcribe-Diarize — e6d68cdfcddbdad1a7e8454f0cb859cad76e2502

- 范围/位置：C；`models/MOSS-Transcribe-Diarize`。
- 许可：apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/OpenMOSS-Team/MOSS-Transcribe-Diarize/tree/e6d68cdfcddbdad1a7e8454f0cb859cad76e2502)。版本依据及SHA见机器索引对应`model:moss`。
- 完整原文及现有材料：[model-moss-README_md.txt](materials/models/moss/model-moss-README_md.txt)；[apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 418. FireRedTeam/FireRedVAD — 7990aaccc6b7aec1e527743bd30201f2c4a03b8c

- 范围/位置：C；`models/FireRedVAD`。
- 许可：apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/FireRedTeam/FireRedVAD/tree/7990aaccc6b7aec1e527743bd30201f2c4a03b8c)。版本依据及SHA见机器索引对应`model:firered_vad`。
- 完整原文及现有材料：[model-firered_vad-README_md.txt](materials/models/firered_vad/model-firered_vad-README_md.txt)；[apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 419. FireRedTeam/FireRedASR2-AED — 2304afed56eacfee6256dee5937ed22ffa0b64ec

- 范围/位置：C；`models/FireRedASR2-AED`。
- 许可：apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/FireRedTeam/FireRedASR2-AED/tree/2304afed56eacfee6256dee5937ed22ffa0b64ec)。版本依据及SHA见机器索引对应`model:firered_aed`。
- 完整原文及现有材料：[model-firered_aed-README_md.txt](materials/models/firered_aed/model-firered_aed-README_md.txt)；[apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 420. Qwen/Qwen3-ASR-1.7B — 7278e1e70fe206f11671096ffdd38061171dd6e5

- 范围/位置：C；`models/Qwen3-ASR-1.7B`。
- 许可：apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/Qwen/Qwen3-ASR-1.7B/tree/7278e1e70fe206f11671096ffdd38061171dd6e5)。版本依据及SHA见机器索引对应`model:qwen_asr`。
- 完整原文及现有材料：[model-qwen_asr-README_md.txt](materials/models/qwen_asr/model-qwen_asr-README_md.txt)；[apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 421. Qwen/Qwen3-ForcedAligner-0.6B — c7cbfc2048c462b0d63a45797104fc9db3ad62b7

- 范围/位置：C；`models/Qwen3-ForcedAligner-0.6B`。
- 许可：apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B/tree/c7cbfc2048c462b0d63a45797104fc9db3ad62b7)。版本依据及SHA见机器索引对应`model:qwen_aligner`。
- 完整原文及现有材料：[model-qwen_aligner-README_md.txt](materials/models/qwen_aligner/model-qwen_aligner-README_md.txt)；[apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 422. openai/whisper-large-v3-turbo — 41f01f3fe87f28c78e2fbf8b568835947dd65ed9

- 范围/位置：C；`models/Whisper-large-v3-turbo`。
- 许可：mit。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/openai/whisper-large-v3-turbo/tree/41f01f3fe87f28c78e2fbf8b568835947dd65ed9)。版本依据及SHA见机器索引对应`model:whisper_turbo`。
- 完整原文及现有材料：[model-whisper_turbo-README_md.txt](materials/models/whisper_turbo/model-whisper_turbo-README_md.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 423. FunAudioLLM/SenseVoiceSmall — 3847d57b6bdf2dd8875cb1508d2af43d80a16bf7

- 范围/位置：C；`models/SenseVoiceSmall`。
- 许可：FunASR Model Open Source License Agreement v1.1 (linked mutable text)。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/FunAudioLLM/SenseVoiceSmall/tree/3847d57b6bdf2dd8875cb1508d2af43d80a16bf7)。版本依据及SHA见机器索引对应`model:sensevoice`。
- 完整原文及现有材料：[FunASR-MODEL_LICENSE-58830eca.txt](materials/models/sensevoice/FunASR-MODEL_LICENSE-58830eca.txt)；[model-sensevoice-README_md.txt](materials/models/sensevoice/model-sensevoice-README_md.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明；现已固定下载FunASR条款提交58830eca4012644aac0c3218c3ccc7d98f003fda；该提交仅固定本轮观察到的被链接条款，模型历史适用关系及单方更新条件仍须核实。。

## 424. funasr/paraformer-zh — d7811ee3ac581fbcfdeb37c98c6ba674028433dc

- 范围/位置：C；`models/Paraformer-zh`。
- 许可：apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/funasr/paraformer-zh/tree/d7811ee3ac581fbcfdeb37c98c6ba674028433dc)。版本依据及SHA见机器索引对应`model:paraformer`。
- 完整原文及现有材料：[model-paraformer-README_md.txt](materials/models/paraformer/model-paraformer-README_md.txt)；[apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 425. FunAudioLLM/Fun-ASR-Nano-2512 — 272c57b82523ada6fd87095e955f8e29100979ab

- 范围/位置：C；`models/Fun-ASR-Nano-2512`。
- 许可：apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/FunAudioLLM/Fun-ASR-Nano-2512/tree/272c57b82523ada6fd87095e955f8e29100979ab)。版本依据及SHA见机器索引对应`model:funasr_nano`。
- 完整原文及现有材料：[model-funasr_nano-README_md.txt](materials/models/funasr_nano/model-funasr_nano-README_md.txt)；[apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：锁字段FunAudioLLM Research License与固定revision模型卡Apache-2.0不一致；按权重/配置/基础Qwen资源逐项纠正；required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 426. FireRedTeam/FireRedASR2-LLM — 2c5e0f415b9afb8f67cb8b00ea4c54959f70e824

- 范围/位置：C；`models/FireRedASR2-LLM`。
- 许可：apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/FireRedTeam/FireRedASR2-LLM/tree/2c5e0f415b9afb8f67cb8b00ea4c54959f70e824)。版本依据及SHA见机器索引对应`model:firered_llm`。
- 完整原文及现有材料：[model-firered_llm-README_md.txt](materials/models/firered_llm/model-firered_llm-README_md.txt)；[firered_llm-Qwen2-7B-Instruct_LICENSE](materials/models/firered_llm/firered_llm-Qwen2-7B-Instruct_LICENSE)；[apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：包含Qwen2-7B-Instruct；子目录LICENSE已取得，但下载required_files未列入它；required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 427. zai-org/GLM-ASR-Nano-2512 — 61ba4e0b3309b6656edea3e93e419f7bd5c61957

- 范围/位置：C；`models/GLM-ASR-Nano-2512`。
- 许可：mit。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/zai-org/GLM-ASR-Nano-2512/tree/61ba4e0b3309b6656edea3e93e419f7bd5c61957)。版本依据及SHA见机器索引对应`model:glm_asr_nano`。
- 完整原文及现有材料：[model-glm_asr_nano-README_md.txt](materials/models/glm_asr_nano/model-glm_asr_nano-README_md.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 428. nvidia/canary-qwen-2.5b — b1469e1bba1cfe140205529c79c434ca47180960

- 范围/位置：C；`models/canary-qwen-2.5b`。
- 许可：cc-by-4.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/nvidia/canary-qwen-2.5b/tree/b1469e1bba1cfe140205529c79c434ca47180960)。版本依据及SHA见机器索引对应`model:canary_qwen`。
- 完整原文及现有材料：[model-canary_qwen-README_md.txt](materials/models/canary_qwen/model-canary_qwen-README_md.txt)；[canary_qwen-LICENSES](materials/models/canary_qwen/canary_qwen-LICENSES)；[ccby-4.0.txt](materials/common/ccby-4.0.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件；CC-BY-4.0署名、许可链接和修改说明；模型中的LICENSES已获取。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 429. facebook/omniASR-LLM-7B — 4b0bada258b398cb7e6c5b3a6ed5448fb914385b

- 范围/位置：C；`models/omniASR-LLM-7B`。
- 许可：apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/facebook/omniASR-LLM-7B/tree/4b0bada258b398cb7e6c5b3a6ed5448fb914385b)。版本依据及SHA见机器索引对应`model:omni_asr_llm_7b`。
- 完整原文及现有材料：[model-omni_asr_llm_7b-README_md.txt](materials/models/omni_asr_llm_7b/model-omni_asr_llm_7b-README_md.txt)；[apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 430. speechbrain/spkrec-ecapa-voxceleb — 0f99f2d0ebe89ac095bcc5903c4dd8f72b367286

- 范围/位置：C；`models/spkrec-ecapa-voxceleb`。
- 许可："apache-2.0"。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb/tree/0f99f2d0ebe89ac095bcc5903c4dd8f72b367286)。版本依据及SHA见机器索引对应`model:speaker_embedding`。
- 完整原文及现有材料：[model-speaker_embedding-README_md.txt](materials/models/speaker_embedding/model-speaker_embedding-README_md.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 431. nvidia/Nemotron-3-Diarization — f667ed73aee57d40cc39428eb768b4fd87a0a29e

- 范围/位置：C；`models/Nemotron-3-Diarization`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/nvidia/Nemotron-3-Diarization/tree/f667ed73aee57d40cc39428eb768b4fd87a0a29e)；[对应来源](https://openmdw.ai/license/1-1/)。版本依据及SHA见机器索引对应`model:nemotron`。
- 完整原文及现有材料：[nemotron-README.md](materials/models/nemotron/nemotron-README.md)；[openmdw.txt](materials/models/nemotron/openmdw.txt)；[OpenMDW-1.1.txt](materials/models/nemotron/OpenMDW-1.1.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 432. Qwen/Qwen3-1.7B — 70d244cc86ccca08cf5af4e1e306ecf908b1ad5e

- 范围/位置：C；`models/Canary-Qwen3-Tokenizer`。
- 许可：apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/Qwen/Qwen3-1.7B/tree/70d244cc86ccca08cf5af4e1e306ecf908b1ad5e)。版本依据及SHA见机器索引对应`model:canary_qwen_tokenizer`。
- 完整原文及现有材料：[model-canary_qwen_tokenizer-LICENSE.txt](materials/models/canary_qwen_tokenizer/model-canary_qwen_tokenizer-LICENSE.txt)；[model-canary_qwen_tokenizer-README_md.txt](materials/models/canary_qwen_tokenizer/model-canary_qwen_tokenizer-README_md.txt)；[canary_qwen_tokenizer-LICENSE](materials/models/canary_qwen_tokenizer/canary_qwen_tokenizer-LICENSE)；[apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→私有Python worker；配置/词表/权重与远程代码需分别审查；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：锁文件缺license字段；对应revision LICENSE已取得Apache-2.0；required_files只含运行文件，许可/模型卡通常未下载；在下载回执/材料包记录每项来源；部分模型卡引用可变main许可，需固定版本原文；不得以通用开源字样作为证明。

## 433. nemo_toolkit[asr] — 3.0.0

- 范围/位置：C；`dependencies.lock.json#environments.canary.packages.nemo_toolkit[asr]`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/nemo_toolkit/3.0.0/)。版本依据及SHA见机器索引对应`download:canary:nemo_toolkit[asr]`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 434. peft — 0.18.0

- 范围/位置：C；`dependencies.lock.json#environments.canary.packages.peft`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/peft/0.18.0/)。版本依据及SHA见机器索引对应`download:canary:peft`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 435. sacrebleu — 2.5.1

- 范围/位置：C；`dependencies.lock.json#environments.canary.packages.sacrebleu`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/sacrebleu/2.5.1/)。版本依据及SHA见机器索引对应`download:canary:sacrebleu`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 436. seaborn — 0.13.2

- 范围/位置：C；`dependencies.lock.json#environments.canary.packages.seaborn`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/seaborn/0.13.2/)。版本依据及SHA见机器索引对应`download:canary:seaborn`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 437. transformers — 4.57.1

- 范围/位置：C；`dependencies.lock.json#environments.canary.packages.transformers`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/transformers/4.57.1/)。版本依据及SHA见机器索引对应`download:canary:transformers`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 438. huggingface_hub — 0.36.2

- 范围/位置：C；`dependencies.lock.json#environments.canary.packages.huggingface_hub`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/huggingface_hub/0.36.2/)。版本依据及SHA见机器索引对应`download:canary:huggingface_hub`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 439. tokenizers — 0.22.2

- 范围/位置：C；`dependencies.lock.json#environments.canary.packages.tokenizers`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/tokenizers/0.22.2/)。版本依据及SHA见机器索引对应`download:canary:tokenizers`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 440. safetensors — 0.8.0

- 范围/位置：C；`dependencies.lock.json#environments.canary.packages.safetensors`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/safetensors/0.8.0/)。版本依据及SHA见机器索引对应`download:canary:safetensors`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 441. librosa — 0.11.0

- 范围/位置：C；`dependencies.lock.json#environments.canary.packages.librosa`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/librosa/0.11.0/)。版本依据及SHA见机器索引对应`download:canary:librosa`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 442. soundfile — 0.14.0

- 范围/位置：C；`dependencies.lock.json#environments.canary.packages.soundfile`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/soundfile/0.14.0/)。版本依据及SHA见机器索引对应`download:canary:soundfile`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 443. transformers — 5.14.1

- 范围/位置：C；`dependencies.lock.json#environments.glm_asr.packages.transformers`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/transformers/5.14.1/)。版本依据及SHA见机器索引对应`download:glm_asr:transformers`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 444. huggingface_hub — 1.24.0

- 范围/位置：C；`dependencies.lock.json#environments.glm_asr.packages.huggingface_hub`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/huggingface_hub/1.24.0/)。版本依据及SHA见机器索引对应`download:glm_asr:huggingface_hub`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 445. tokenizers — 0.22.2

- 范围/位置：C；`dependencies.lock.json#environments.glm_asr.packages.tokenizers`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/tokenizers/0.22.2/)。版本依据及SHA见机器索引对应`download:glm_asr:tokenizers`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 446. safetensors — 0.8.0

- 范围/位置：C；`dependencies.lock.json#environments.glm_asr.packages.safetensors`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/safetensors/0.8.0/)。版本依据及SHA见机器索引对应`download:glm_asr:safetensors`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 447. librosa — 0.11.0

- 范围/位置：C；`dependencies.lock.json#environments.glm_asr.packages.librosa`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/librosa/0.11.0/)。版本依据及SHA见机器索引对应`download:glm_asr:librosa`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 448. soundfile — 0.14.0

- 范围/位置：C；`dependencies.lock.json#environments.glm_asr.packages.soundfile`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/soundfile/0.14.0/)。版本依据及SHA见机器索引对应`download:glm_asr:soundfile`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 449. psutil — 7.2.2

- 范围/位置：C；`dependencies.lock.json#environments.main.packages.psutil`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/psutil/7.2.2/)。版本依据及SHA见机器索引对应`download:main:psutil`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 450. transformers — 4.57.6

- 范围/位置：C；`dependencies.lock.json#environments.main.packages.transformers`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/transformers/4.57.6/)。版本依据及SHA见机器索引对应`download:main:transformers`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 451. huggingface_hub — 0.36.2

- 范围/位置：C；`dependencies.lock.json#environments.main.packages.huggingface_hub`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/huggingface_hub/0.36.2/)。版本依据及SHA见机器索引对应`download:main:huggingface_hub`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 452. tokenizers — 0.22.2

- 范围/位置：C；`dependencies.lock.json#environments.main.packages.tokenizers`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/tokenizers/0.22.2/)。版本依据及SHA见机器索引对应`download:main:tokenizers`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 453. safetensors — 0.8.0

- 范围/位置：C；`dependencies.lock.json#environments.main.packages.safetensors`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/safetensors/0.8.0/)。版本依据及SHA见机器索引对应`download:main:safetensors`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 454. soundfile — 0.14.0

- 范围/位置：C；`dependencies.lock.json#environments.main.packages.soundfile`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/soundfile/0.14.0/)。版本依据及SHA见机器索引对应`download:main:soundfile`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 455. kaldiio — 2.18.1

- 范围/位置：C；`dependencies.lock.json#environments.main.packages.kaldiio`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/kaldiio/2.18.1/)。版本依据及SHA见机器索引对应`download:main:kaldiio`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 456. kaldi_native_fbank — 1.22.3

- 范围/位置：C；`dependencies.lock.json#environments.main.packages.kaldi_native_fbank`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/kaldi_native_fbank/1.22.3/)。版本依据及SHA见机器索引对应`download:main:kaldi_native_fbank`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 457. textgrid — 1.6.1

- 范围/位置：C；`dependencies.lock.json#environments.main.packages.textgrid`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/textgrid/1.6.1/)。版本依据及SHA见机器索引对应`download:main:textgrid`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 458. transformers — 5.14.1

- 范围/位置：C；`dependencies.lock.json#environments.moss.packages.transformers`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/transformers/5.14.1/)。版本依据及SHA见机器索引对应`download:moss:transformers`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 459. huggingface_hub — 1.24.0

- 范围/位置：C；`dependencies.lock.json#environments.moss.packages.huggingface_hub`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/huggingface_hub/1.24.0/)。版本依据及SHA见机器索引对应`download:moss:huggingface_hub`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 460. tokenizers — 0.22.2

- 范围/位置：C；`dependencies.lock.json#environments.moss.packages.tokenizers`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/tokenizers/0.22.2/)。版本依据及SHA见机器索引对应`download:moss:tokenizers`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 461. safetensors — 0.8.0

- 范围/位置：C；`dependencies.lock.json#environments.moss.packages.safetensors`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/safetensors/0.8.0/)。版本依据及SHA见机器索引对应`download:moss:safetensors`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 462. transformers — 4.57.6

- 范围/位置：C；`dependencies.lock.json#environments.firered_llm.packages.transformers`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/transformers/4.57.6/)。版本依据及SHA见机器索引对应`download:firered_llm:transformers`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 463. huggingface_hub — 0.36.2

- 范围/位置：C；`dependencies.lock.json#environments.firered_llm.packages.huggingface_hub`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/huggingface_hub/0.36.2/)。版本依据及SHA见机器索引对应`download:firered_llm:huggingface_hub`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 464. tokenizers — 0.22.2

- 范围/位置：C；`dependencies.lock.json#environments.firered_llm.packages.tokenizers`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/tokenizers/0.22.2/)。版本依据及SHA见机器索引对应`download:firered_llm:tokenizers`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 465. safetensors — 0.8.0

- 范围/位置：C；`dependencies.lock.json#environments.firered_llm.packages.safetensors`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/safetensors/0.8.0/)。版本依据及SHA见机器索引对应`download:firered_llm:safetensors`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 466. accelerate — 1.12.0

- 范围/位置：C；`dependencies.lock.json#environments.firered_llm.packages.accelerate`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/accelerate/1.12.0/)。版本依据及SHA见机器索引对应`download:firered_llm:accelerate`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 467. peft — 0.18.0

- 范围/位置：C；`dependencies.lock.json#environments.firered_llm.packages.peft`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/peft/0.18.0/)。版本依据及SHA见机器索引对应`download:firered_llm:peft`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 468. kaldiio — 2.18.1

- 范围/位置：C；`dependencies.lock.json#environments.firered_llm.packages.kaldiio`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/kaldiio/2.18.1/)。版本依据及SHA见机器索引对应`download:firered_llm:kaldiio`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 469. kaldi_native_fbank — 1.22.3

- 范围/位置：C；`dependencies.lock.json#environments.firered_llm.packages.kaldi_native_fbank`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/kaldi_native_fbank/1.22.3/)。版本依据及SHA见机器索引对应`download:firered_llm:kaldi_native_fbank`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 470. numpy — 2.2.6

- 范围/位置：C；`dependencies.lock.json#environments.firered_llm.packages.numpy`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/numpy/2.2.6/)。版本依据及SHA见机器索引对应`download:firered_llm:numpy`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 471. sentencepiece — 0.2.2

- 范围/位置：C；`dependencies.lock.json#environments.firered_llm.packages.sentencepiece`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/sentencepiece/0.2.2/)。版本依据及SHA见机器索引对应`download:firered_llm:sentencepiece`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 472. soundfile — 0.14.0

- 范围/位置：C；`dependencies.lock.json#environments.firered_llm.packages.soundfile`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/soundfile/0.14.0/)。版本依据及SHA见机器索引对应`download:firered_llm:soundfile`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 473. transformers — 5.18.0.dev0

- 范围/位置：C；`dependencies.lock.json#environments.nemotron.packages.transformers`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://github.com/huggingface/transformers/archive/4b28d51d0d5f17ec20c23a187d0475a8e68810c8.zip)。版本依据及SHA见机器索引对应`download:nemotron:transformers`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 474. huggingface_hub — 1.32.0

- 范围/位置：C；`dependencies.lock.json#environments.nemotron.packages.huggingface_hub`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/huggingface_hub/1.32.0/)。版本依据及SHA见机器索引对应`download:nemotron:huggingface_hub`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 475. tokenizers — 0.23.1

- 范围/位置：C；`dependencies.lock.json#environments.nemotron.packages.tokenizers`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/tokenizers/0.23.1/)。版本依据及SHA见机器索引对应`download:nemotron:tokenizers`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 476. safetensors — 0.8.0

- 范围/位置：C；`dependencies.lock.json#environments.nemotron.packages.safetensors`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/safetensors/0.8.0/)。版本依据及SHA见机器索引对应`download:nemotron:safetensors`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 477. librosa — 0.11.0

- 范围/位置：C；`dependencies.lock.json#environments.nemotron.packages.librosa`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/librosa/0.11.0/)。版本依据及SHA见机器索引对应`download:nemotron:librosa`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 478. numpy — 2.2.6

- 范围/位置：C；`dependencies.lock.json#environments.nemotron.packages.numpy`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/numpy/2.2.6/)。版本依据及SHA见机器索引对应`download:nemotron:numpy`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 479. soundfile — 0.13.1

- 范围/位置：C；`dependencies.lock.json#environments.nemotron.packages.soundfile`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/soundfile/0.13.1/)。版本依据及SHA见机器索引对应`download:nemotron:soundfile`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 480. requests — 2.32.5

- 范围/位置：C；`dependencies.lock.json#environments.nemotron.packages.requests`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/requests/2.32.5/)。版本依据及SHA见机器索引对应`download:nemotron:requests`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：uv安装到按role分隔的私有venv；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：此为直接版本约束，传递依赖未全锁；实际运行下载清单须由本机独立receipt补足，不能用开发机freeze冒充。

## 481. PyTorch/Torchaudio CUDA wheels — 2.11.0+cu126 or 2.11.0+cu128

- 范围/位置：C；`scripts/install_managed_backend.py`、`dependencies.lock.json#runtime`。
- 许可：PyTorch BSD-style + NVIDIA CUDA component terms。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://raw.githubusercontent.com/pytorch/pytorch/v2.11.0/LICENSE)；[对应来源](https://docs.nvidia.com/cuda/archive/12.8.0/eula/index.html)。版本依据及SHA见机器索引对应`download:torch-cuda`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：根据设备选择官方PyTorch索引；不是当前Setup内CUDA运行库；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：实际下载wheel内BSD/NOTICE/NVIDIA组件EULA与再分发清单；版本化下载回执。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：CUDA组件/cuDNN/NCCL等实际Windows wheel内容与再分发版本未逐一取得，不能由cu128标签推导全部SDK许可。

## 482. uv — 0.11.7

- 范围/位置：C；`scripts/setup_managed_backend.ps1`、`scripts/install_managed_backend.py`。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2025 Astral Software Inc.。
- 来源：[对应来源](https://github.com/astral-sh/uv/releases/tag/0.11.7)。版本依据及SHA见机器索引对应`download:uv`。
- 完整原文及现有材料：[LICENSE-MIT](materials/uv/0.11.7/LICENSE-MIT)；[LICENSE-APACHE](materials/uv/0.11.7/LICENSE-APACHE)
- 用途/集成：首次模型准备下载，不改系统Python；当前B不含uv.exe安装器；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：保存精确下载release/asset SHA与随附第三方材料；不能只依据Python版本号。

## 483. managed CPython — 3.10.19 / 3.12.13

- 范围/位置：C；`scripts/setup_managed_backend.ps1`、`scripts/install_managed_backend.py`。
- 许可：PSF and Python-build-standalone component licenses。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://github.com/astral-sh/python-build-standalone)。版本依据及SHA见机器索引对应`download:managed CPython`。
- 完整原文及现有材料：[LICENSE.txt](materials/python/3.10.19/LICENSE.txt)；[LICENSE.txt](materials/python/3.12.13/LICENSE.txt)
- 用途/集成：首次模型准备下载，不改系统Python；当前B不含uv.exe安装器；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：保存精确下载release/asset SHA与随附第三方材料；不能只依据Python版本号。

## 484. FunASR — 1.4.1

- 范围/位置：C；`scripts/install_managed_backend.py:91`。
- 许可：MIT for code; models separately licensed。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://github.com/modelscope/FunASR)。版本依据及SHA见机器索引对应`download:funasr`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：pip安装代码；模型工坊另取权重；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：获取该版本代码原文和全部传递依赖；不要把代码MIT套给SenseVoice权重。

## 485. api-ms-win-core-console-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-console-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-console-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 486. api-ms-win-core-datetime-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-datetime-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-datetime-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 487. api-ms-win-core-debug-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-debug-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-debug-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 488. api-ms-win-core-errorhandling-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-errorhandling-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-errorhandling-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 489. api-ms-win-core-fibers-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-fibers-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-fibers-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 490. api-ms-win-core-fibers-l1-1-1.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-fibers-l1-1-1.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-fibers-l1-1-1.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 491. api-ms-win-core-file-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-file-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-file-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 492. api-ms-win-core-file-l1-2-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-file-l1-2-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-file-l1-2-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 493. api-ms-win-core-file-l2-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-file-l2-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-file-l2-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 494. api-ms-win-core-handle-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-handle-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-handle-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 495. api-ms-win-core-heap-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-heap-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-heap-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 496. api-ms-win-core-interlocked-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-interlocked-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-interlocked-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 497. api-ms-win-core-kernel32-legacy-l1-1-1.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-kernel32-legacy-l1-1-1.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-kernel32-legacy-l1-1-1.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 498. api-ms-win-core-libraryloader-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-libraryloader-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-libraryloader-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 499. api-ms-win-core-localization-l1-2-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-localization-l1-2-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-localization-l1-2-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 500. api-ms-win-core-memory-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-memory-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-memory-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 501. api-ms-win-core-namedpipe-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-namedpipe-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-namedpipe-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 502. api-ms-win-core-processenvironment-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-processenvironment-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-processenvironment-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 503. api-ms-win-core-processthreads-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-processthreads-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-processthreads-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 504. api-ms-win-core-processthreads-l1-1-1.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-processthreads-l1-1-1.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-processthreads-l1-1-1.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 505. api-ms-win-core-profile-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-profile-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-profile-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 506. api-ms-win-core-rtlsupport-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-rtlsupport-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-rtlsupport-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 507. api-ms-win-core-string-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-string-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-string-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 508. api-ms-win-core-synch-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-synch-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-synch-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 509. api-ms-win-core-synch-l1-2-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-synch-l1-2-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-synch-l1-2-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 510. api-ms-win-core-sysinfo-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-sysinfo-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-sysinfo-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 511. api-ms-win-core-sysinfo-l1-2-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-sysinfo-l1-2-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-sysinfo-l1-2-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 512. api-ms-win-core-timezone-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-timezone-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-timezone-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 513. api-ms-win-core-util-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-core-util-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-core-util-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 514. api-ms-win-crt-conio-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-conio-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-conio-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 515. api-ms-win-crt-convert-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-convert-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-convert-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 516. api-ms-win-crt-environment-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-environment-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-environment-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 517. api-ms-win-crt-filesystem-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-filesystem-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-filesystem-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 518. api-ms-win-crt-heap-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-heap-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-heap-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 519. api-ms-win-crt-locale-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-locale-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-locale-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 520. api-ms-win-crt-math-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-math-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-math-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 521. api-ms-win-crt-multibyte-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-multibyte-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-multibyte-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 522. api-ms-win-crt-private-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-private-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-private-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 523. api-ms-win-crt-process-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-process-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-process-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 524. api-ms-win-crt-runtime-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-runtime-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-runtime-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 525. api-ms-win-crt-stdio-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-stdio-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-stdio-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 526. api-ms-win-crt-string-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-string-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-string-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 527. api-ms-win-crt-time-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-time-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-time-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 528. api-ms-win-crt-utility-l1-1-0.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`api-ms-win-crt-utility-l1-1-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:api-ms-win-crt-utility-l1-1-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 529. libcrypto-1_1.dll — 1.1.1t

- 范围/位置：B；`libcrypto-1_1.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:libcrypto-1_1.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 530. libcrypto-3-x64.dll — 3.6.4

- 范围/位置：B；`libcrypto-3-x64.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:libcrypto-3-x64.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 531. libffi-7.dll — 准确版本未查明

- 范围/位置：B；`libffi-7.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:libffi-7.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 532. libgcc_s_seh-1.dll — 准确版本未查明

- 范围/位置：B；`libgcc_s_seh-1.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:libgcc_s_seh-1.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 533. libssl-1_1.dll — 1.1.1t

- 范围/位置：B；`libssl-1_1.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:libssl-1_1.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 534. libssl-3-x64.dll — 3.6.4

- 范围/位置：B；`libssl-3-x64.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:libssl-3-x64.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 535. libssp-0.dll — 准确版本未查明

- 范围/位置：B；`libssp-0.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:libssp-0.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 536. libstdc++-6.dll — 准确版本未查明

- 范围/位置：B；`libstdc++-6.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:libstdc++-6.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 537. libvpx-1.dll — 准确版本未查明

- 范围/位置：B；`libvpx-1.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:libvpx-1.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 538. libwinpthread-1.dll — 1, 0, 0, 0

- 范围/位置：B；`libwinpthread-1.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:libwinpthread-1.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 539. MSVCR100.dll — 10.00.40219.473

- 范围/位置：B；`MSVCR100.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:MSVCR100.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 540. tcl86t.dll — 8.6.12

- 范围/位置：B；`tcl86t.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:tcl86t.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 541. tk86t.dll — 8.6.12

- 范围/位置：B；`tk86t.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:tk86t.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 542. ucrtbase.dll — 10.0.26100.4654 (WinBuild.160101.0800)

- 范围/位置：B；`ucrtbase.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:ucrtbase.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 543. VCRUNTIME140_1.dll — 14.29.30139.0 built by: vcwrkspc

- 范围/位置：B；`VCRUNTIME140_1.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:VCRUNTIME140_1.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 544. VCRUNTIME140.dll — 14.29.30139.0 built by: vcwrkspc

- 范围/位置：B；`VCRUNTIME140.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:VCRUNTIME140.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 545. zlib1.dll — 2.2.11

- 范围/位置：B；`zlib1.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:zlib1.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 546. avcodec-62-0f4d449c1bbaaa5eeb9f8a10b4cc7e85.dll — 62.28.101

- 范围/位置：B；`av.libs/avcodec-62-0f4d449c1bbaaa5eeb9f8a10b4cc7e85.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/avcodec-62-0f4d449c1bbaaa5eeb9f8a10b4cc7e85.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 547. avdevice-62-e71ffbe296e3d34589fb064328316bfc.dll — 62.3.101

- 范围/位置：B；`av.libs/avdevice-62-e71ffbe296e3d34589fb064328316bfc.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/avdevice-62-e71ffbe296e3d34589fb064328316bfc.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 548. avfilter-11-780a5681e7b21881ef585cd5ce000321.dll — 11.14.101

- 范围/位置：B；`av.libs/avfilter-11-780a5681e7b21881ef585cd5ce000321.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/avfilter-11-780a5681e7b21881ef585cd5ce000321.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 549. avformat-62-9c2d3ee2527a13ca0fdcb82b33ed040a.dll — 62.12.101

- 范围/位置：B；`av.libs/avformat-62-9c2d3ee2527a13ca0fdcb82b33ed040a.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/avformat-62-9c2d3ee2527a13ca0fdcb82b33ed040a.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 550. avutil-60-21bd72d722406bd9f4b24262cf4b35f3.dll — 60.26.101

- 范围/位置：B；`av.libs/avutil-60-21bd72d722406bd9f4b24262cf4b35f3.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/avutil-60-21bd72d722406bd9f4b24262cf4b35f3.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 551. libdav1d-d92ea30c3d9c9934f860c34d1ba70766.dll — 7.0.0

- 范围/位置：B；`av.libs/libdav1d-d92ea30c3d9c9934f860c34d1ba70766.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libdav1d-d92ea30c3d9c9934f860c34d1ba70766.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 552. libgcc_s_seh-1-eb70c1c038eb1106448e1bc7e15ae24a.dll — 准确版本未查明

- 范围/位置：B；`av.libs/libgcc_s_seh-1-eb70c1c038eb1106448e1bc7e15ae24a.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libgcc_s_seh-1-eb70c1c038eb1106448e1bc7e15ae24a.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 553. libiconv-2-52797ea4538a440d60943a017fb87a4f.dll — 1.19

- 范围/位置：B；`av.libs/libiconv-2-52797ea4538a440d60943a017fb87a4f.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libiconv-2-52797ea4538a440d60943a017fb87a4f.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 554. libmp3lame-0-7a64829d195e8823e9b581d29ebd8775.dll — 准确版本未查明

- 范围/位置：B；`av.libs/libmp3lame-0-7a64829d195e8823e9b581d29ebd8775.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libmp3lame-0-7a64829d195e8823e9b581d29ebd8775.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 555. libopencore-amrnb-0-39f66c13099c652115aad3e3dbebfd3a.dll — 准确版本未查明

- 范围/位置：B；`av.libs/libopencore-amrnb-0-39f66c13099c652115aad3e3dbebfd3a.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libopencore-amrnb-0-39f66c13099c652115aad3e3dbebfd3a.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 556. libopencore-amrwb-0-715bb0ad19b03fa41dd3753676655d28.dll — 准确版本未查明

- 范围/位置：B；`av.libs/libopencore-amrwb-0-715bb0ad19b03fa41dd3753676655d28.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libopencore-amrwb-0-715bb0ad19b03fa41dd3753676655d28.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 557. libopus-0-b7c59d64d75a04d4907fe3036e46c927.dll — 准确版本未查明

- 范围/位置：B；`av.libs/libopus-0-b7c59d64d75a04d4907fe3036e46c927.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libopus-0-b7c59d64d75a04d4907fe3036e46c927.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 558. libsharpyuv-25eb0c4836aeeccd9b98aeb9ee77a148.dll — 准确版本未查明

- 范围/位置：B；`av.libs/libsharpyuv-25eb0c4836aeeccd9b98aeb9ee77a148.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libsharpyuv-25eb0c4836aeeccd9b98aeb9ee77a148.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 559. libstdc++-6-6cc2d0c6172bc373353f289ef20782fe.dll — 准确版本未查明

- 范围/位置：B；`av.libs/libstdc++-6-6cc2d0c6172bc373353f289ef20782fe.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libstdc++-6-6cc2d0c6172bc373353f289ef20782fe.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 560. libSvtAv1Enc-5eeef79489c86980df49968253b5be77.dll — 准确版本未查明

- 范围/位置：B；`av.libs/libSvtAv1Enc-5eeef79489c86980df49968253b5be77.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libSvtAv1Enc-5eeef79489c86980df49968253b5be77.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 561. libvpl-7122e3918b8fda828a5af6af73ca944b.dll — 2.16.0.0

- 范围/位置：B；`av.libs/libvpl-7122e3918b8fda828a5af6af73ca944b.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libvpl-7122e3918b8fda828a5af6af73ca944b.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 562. libvpx-1-c0f634e6ca42adeec806716d1a9e5c3e.dll — 准确版本未查明

- 范围/位置：B；`av.libs/libvpx-1-c0f634e6ca42adeec806716d1a9e5c3e.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libvpx-1-c0f634e6ca42adeec806716d1a9e5c3e.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 563. libwebp-e5d4f9543eae6d381f6212f006b75bdc.dll — 准确版本未查明

- 范围/位置：B；`av.libs/libwebp-e5d4f9543eae6d381f6212f006b75bdc.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libwebp-e5d4f9543eae6d381f6212f006b75bdc.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 564. libwebpmux-c7c66c64054d42d6a25d9c92afeb2d3f.dll — 准确版本未查明

- 范围/位置：B；`av.libs/libwebpmux-c7c66c64054d42d6a25d9c92afeb2d3f.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libwebpmux-c7c66c64054d42d6a25d9c92afeb2d3f.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 565. libwinpthread-1-26b1e143f68b103d25cd0ba0a146f5b4.dll — 1, 0, 0, 0

- 范围/位置：B；`av.libs/libwinpthread-1-26b1e143f68b103d25cd0ba0a146f5b4.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libwinpthread-1-26b1e143f68b103d25cd0ba0a146f5b4.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 566. libx264-165-71900781b680e0e06a1b966b46fee000.dll — 0.165.x

- 范围/位置：B；`av.libs/libx264-165-71900781b680e0e06a1b966b46fee000.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libx264-165-71900781b680e0e06a1b966b46fee000.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖；新增：pyav-ffmpeg README写x264 32c3b801，但pkg.py固定b35605ac；后者源码SHA已匹配上游脚本，DLL源码对应关系仍未闭合。x2654.2源码和原文已取得，不等于组合授权问题已解决。。

## 567. libx265-7e74dd5103fd9dad5114dffeefd474ce.dll — 4.2+1-e444744

- 范围/位置：B；`av.libs/libx265-7e74dd5103fd9dad5114dffeefd474ce.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/libx265-7e74dd5103fd9dad5114dffeefd474ce.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 568. swresample-6-2f06f0ee7dafc4af6aa424f40df61d57.dll — 6.3.101

- 范围/位置：B；`av.libs/swresample-6-2f06f0ee7dafc4af6aa424f40df61d57.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/swresample-6-2f06f0ee7dafc4af6aa424f40df61d57.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 569. swscale-9-23c45a0fb3712fe0e8e3dafd8d2fd7d1.dll — 9.5.101

- 范围/位置：B；`av.libs/swscale-9-23c45a0fb3712fe0e8e3dafd8d2fd7d1.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/swscale-9-23c45a0fb3712fe0e8e3dafd8d2fd7d1.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 570. zlib1-df406c365e4a532adb993bd06f95ca24.dll — 准确版本未查明

- 范围/位置：B；`av.libs/zlib1-df406c365e4a532adb993bd06f95ca24.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:av.libs/zlib1-df406c365e4a532adb993bd06f95ca24.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 571. libscipy_openblas64_-13e2df515630b4a41f92893938845698.dll — 准确版本未查明

- 范围/位置：B；`numpy.libs/libscipy_openblas64_-13e2df515630b4a41f92893938845698.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:numpy.libs/libscipy_openblas64_-13e2df515630b4a41f92893938845698.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 572. msvcp140-263139962577ecda4cd9469ca360a746.dll — 14.40.33810.0

- 范围/位置：B；`numpy.libs/msvcp140-263139962577ecda4cd9469ca360a746.dll`。
- 许可：未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`native:numpy.libs/msvcp140-263139962577ecda4cd9469ca360a746.dll`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：PE动态依赖；导入边见evidence/pe-imports.json；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确切来源、license、对应源码或Microsoft再分发依据未逐项闭合；父库的许可证不可自动覆盖。

## 573. Cubic 11 / 俐方体11号 / 俐方體11号 / 俐方體11號 — 1.451

- 范围/位置：A,B；`assets/fonts/Cubic11.ttf`。
- 许可：OFL-1.1。组件版权声明：Copyright(c) 2005 M+ FONTS PROJECT；Copyright (C) 2002-2004 COZ。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:assets/fonts/Cubic11.ttf`。
- 完整原文及现有材料：[Cubic11-OFL.txt](materials/font/Cubic_11_11_11_11-1.451/Cubic11-OFL.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：上游字节版本对应仍需补来源URL。

## 574. Source Han Sans SC Heavy / 思源黑体 Heavy — Version 2.005;addfeatures 5.0.0b21

- 范围/位置：A,B；`assets/fonts/SourceHanSansSC-Heavy.otf`。
- 许可：OFL-1.1。组件版权声明：Copyright 2014-2025 Adobe (http://www.adobe.com/), with Reserved Font。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:assets/fonts/SourceHanSansSC-Heavy.otf`。
- 完整原文及现有材料：[LICENSE.txt](materials/font/Source_Han_Sans_SC_Heavy_Heavy-Version_2.005_addfeatures_5.0.0b21/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：上游字节版本对应仍需补来源URL。

## 575. Source Han Sans SC Medium / 思源黑体 Medium — Version 2.005;addfeatures 5.0.0b21

- 范围/位置：A,B；`assets/fonts/SourceHanSansSC-Medium.otf`。
- 许可：OFL-1.1。组件版权声明：Copyright 2014-2025 Adobe (http://www.adobe.com/), with Reserved Font。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:assets/fonts/SourceHanSansSC-Medium.otf`。
- 完整原文及现有材料：[LICENSE.txt](materials/font/Source_Han_Sans_SC_Medium_Medium-Version_2.005_addfeatures_5.0.0b21/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：上游字节版本对应仍需补来源URL。

## 576. ZCOOL KuaiLe — Version 2.001

- 范围/位置：A,B；`assets/fonts/ZCOOLKuaiLe-Regular.ttf`。
- 许可：OFL-1.1。组件版权声明：Copyright 2018 The ZCOOL KuaiLe Project Authors (https://github.com/googlefonts/zcool-kuaile)。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:assets/fonts/ZCOOLKuaiLe-Regular.ttf`。
- 完整原文及现有材料：[ZCOOLKuaiLe-OFL.txt](materials/font/ZCOOL_KuaiLe-Version_2.001/ZCOOLKuaiLe-OFL.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：上游字节版本对应仍需补来源URL。

## 577. ZCOOL QingKe HuangYou / Õ¾¿áÇì¿Æ»ÆÓÍÌå / 站酷庆科黄油体 — Version 1.000

- 范围/位置：A,B；`assets/fonts/ZCOOLQingKeHuangYou-Regular.ttf`。
- 许可：OFL-1.1。组件版权声明：Copyright 2018 The ZCOOL QingKe HuangYou Project Authors (https://www.github.com/googlefonts/zcool-qingke-huangyou)。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:assets/fonts/ZCOOLQingKeHuangYou-Regular.ttf`。
- 完整原文及现有材料：[ZCOOLQingKeHuangYou-OFL.txt](materials/font/ZCOOL_QingKe_HuangYou-Version_1.000/ZCOOLQingKeHuangYou-OFL.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：上游字节版本对应仍需补来源URL。

## 578. codicon — Version 1.11

- 范围/位置：B；`qtawesome/fonts/codicon-0.0.36.ttf`。
- 许可：CC-BY-4.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:qtawesome/fonts/codicon-0.0.36.ttf`。
- 完整原文及现有材料：[LICENSE.txt](materials/fonts/codicon-0.0.36/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未找到逐字体许可正文；FontAwesome5/6、Codicon、Elusive、MDI5/6、Phosphor、Remix需分别补齐；对应版本原文已补；字体二进制与上游源资产全量比对及图标例外仍需保持，不泛化为所有图标相同许可。。

## 579. elusiveicons — Version 001.000 

- 范围/位置：B；`qtawesome/fonts/elusiveicons-webfont-2.0.ttf`。
- 许可：各图标字体原许可，不能以QtAwesome代码MIT代替。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:qtawesome/fonts/elusiveicons-webfont-2.0.ttf`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未找到逐字体许可正文；FontAwesome5/6、Codicon、Elusive、MDI5/6、Phosphor、Remix需分别补齐。

## 580. Font Awesome 5 Brands Regular — 331.524 (Font Awesome version: 5.15.4)

- 范围/位置：B；`qtawesome/fonts/fontawesome5-brands-webfont-5.15.4.ttf`。
- 许可：Font Awesome Free: fonts OFL-1.1; icons CC-BY-4.0; code MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:qtawesome/fonts/fontawesome5-brands-webfont-5.15.4.ttf`。
- 完整原文及现有材料：[LICENSE.txt](materials/fonts/fontawesome-5.15.4/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未找到逐字体许可正文；FontAwesome5/6、Codicon、Elusive、MDI5/6、Phosphor、Remix需分别补齐；对应版本原文已补；字体二进制与上游源资产全量比对及图标例外仍需保持，不泛化为所有图标相同许可。。

## 581. Font Awesome 5 Free Regular — 331.524 (Font Awesome version: 5.15.4)

- 范围/位置：B；`qtawesome/fonts/fontawesome5-regular-webfont-5.15.4.ttf`。
- 许可：Font Awesome Free: fonts OFL-1.1; icons CC-BY-4.0; code MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:qtawesome/fonts/fontawesome5-regular-webfont-5.15.4.ttf`。
- 完整原文及现有材料：[LICENSE.txt](materials/fonts/fontawesome-5.15.4/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未找到逐字体许可正文；FontAwesome5/6、Codicon、Elusive、MDI5/6、Phosphor、Remix需分别补齐；对应版本原文已补；字体二进制与上游源资产全量比对及图标例外仍需保持，不泛化为所有图标相同许可。。

## 582. Font Awesome 5 Free Solid — 331.524 (Font Awesome version: 5.15.4)

- 范围/位置：B；`qtawesome/fonts/fontawesome5-solid-webfont-5.15.4.ttf`。
- 许可：Font Awesome Free: fonts OFL-1.1; icons CC-BY-4.0; code MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:qtawesome/fonts/fontawesome5-solid-webfont-5.15.4.ttf`。
- 完整原文及现有材料：[LICENSE.txt](materials/fonts/fontawesome-5.15.4/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未找到逐字体许可正文；FontAwesome5/6、Codicon、Elusive、MDI5/6、Phosphor、Remix需分别补齐；对应版本原文已补；字体二进制与上游源资产全量比对及图标例外仍需保持，不泛化为所有图标相同许可。。

## 583. Font Awesome 6 Brands Regular — Version 775.01953125 (Font Awesome version: 6.7.2)

- 范围/位置：B；`qtawesome/fonts/fontawesome6-brands-webfont-6.7.2.ttf`。
- 许可：Font Awesome Free: fonts OFL-1.1; icons CC-BY-4.0; code MIT。组件版权声明：Copyright (c) 2024 Fonticons, Inc. (https://fontawesome.com)。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:qtawesome/fonts/fontawesome6-brands-webfont-6.7.2.ttf`。
- 完整原文及现有材料：[LICENSE.txt](materials/fonts/fontawesome-6.7.2/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未找到逐字体许可正文；FontAwesome5/6、Codicon、Elusive、MDI5/6、Phosphor、Remix需分别补齐；对应版本原文已补；字体二进制与上游源资产全量比对及图标例外仍需保持，不泛化为所有图标相同许可。。

## 584. Font Awesome 6 Free Regular — Version 775.01953125 (Font Awesome version: 6.7.2)

- 范围/位置：B；`qtawesome/fonts/fontawesome6-regular-webfont-6.7.2.ttf`。
- 许可：Font Awesome Free: fonts OFL-1.1; icons CC-BY-4.0; code MIT。组件版权声明：Copyright (c) 2024 Fonticons, Inc. (https://fontawesome.com)。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:qtawesome/fonts/fontawesome6-regular-webfont-6.7.2.ttf`。
- 完整原文及现有材料：[LICENSE.txt](materials/fonts/fontawesome-6.7.2/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未找到逐字体许可正文；FontAwesome5/6、Codicon、Elusive、MDI5/6、Phosphor、Remix需分别补齐；对应版本原文已补；字体二进制与上游源资产全量比对及图标例外仍需保持，不泛化为所有图标相同许可。。

## 585. Font Awesome 6 Free Solid — Version 775.01953125 (Font Awesome version: 6.7.2)

- 范围/位置：B；`qtawesome/fonts/fontawesome6-solid-webfont-6.7.2.ttf`。
- 许可：Font Awesome Free: fonts OFL-1.1; icons CC-BY-4.0; code MIT。组件版权声明：Copyright (c) 2024 Fonticons, Inc. (https://fontawesome.com)。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:qtawesome/fonts/fontawesome6-solid-webfont-6.7.2.ttf`。
- 完整原文及现有材料：[LICENSE.txt](materials/fonts/fontawesome-6.7.2/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未找到逐字体许可正文；FontAwesome5/6、Codicon、Elusive、MDI5/6、Phosphor、Remix需分别补齐；对应版本原文已补；字体二进制与上游源资产全量比对及图标例外仍需保持，不泛化为所有图标相同许可。。

## 586. Material Design Icons 5.9.55 — Version 1.0

- 范围/位置：B；`qtawesome/fonts/materialdesignicons5-webfont-5.9.55.ttf`。
- 许可：Apache-2.0 (fonts); third-party icon exceptions retained in original。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:qtawesome/fonts/materialdesignicons5-webfont-5.9.55.ttf`。
- 完整原文及现有材料：[LICENSE.txt](materials/fonts/materialdesign-5.9.55/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未找到逐字体许可正文；FontAwesome5/6、Codicon、Elusive、MDI5/6、Phosphor、Remix需分别补齐；对应版本原文已补；字体二进制与上游源资产全量比对及图标例外仍需保持，不泛化为所有图标相同许可。。

## 587. Material Design Icons — Version 1.0

- 范围/位置：B；`qtawesome/fonts/materialdesignicons6-webfont-6.9.96.ttf`。
- 许可：Apache-2.0 (fonts); third-party icon exceptions retained in original。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:qtawesome/fonts/materialdesignicons6-webfont-6.9.96.ttf`。
- 完整原文及现有材料：[LICENSE.txt](materials/fonts/materialdesign-6.9.96/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未找到逐字体许可正文；FontAwesome5/6、Codicon、Elusive、MDI5/6、Phosphor、Remix需分别补齐；对应版本原文已补；字体二进制与上游源资产全量比对及图标例外仍需保持，不泛化为所有图标相同许可。。

## 588. Phosphor — Version 1.3

- 范围/位置：B；`qtawesome/fonts/phosphor-1.3.0.ttf`。
- 许可：MIT。组件版权声明：Copyright (c) 2020 Phosphor Icons。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:qtawesome/fonts/phosphor-1.3.0.ttf`。
- 完整原文及现有材料：[LICENSE.txt](materials/fonts/phosphor-license/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未找到逐字体许可正文；FontAwesome5/6、Codicon、Elusive、MDI5/6、Phosphor、Remix需分别补齐；对应版本原文已补；字体二进制与上游源资产全量比对及图标例外仍需保持，不泛化为所有图标相同许可。。

## 589. remixicon — Version 2.5

- 范围/位置：B；`qtawesome/fonts/remixicon-2.5.0.ttf`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:qtawesome/fonts/remixicon-2.5.0.ttf`。
- 完整原文及现有材料：[LICENSE.txt](materials/fonts/remixicon-2.5.0/LICENSE.txt)
- 用途/集成：TTF/OTF原文件随包与渲染加载；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：字体对应版本完整OFL/MIT/Apache/图标许可、版权与保留字体名称；格式转换/修改记录。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：未找到逐字体许可正文；FontAwesome5/6、Codicon、Elusive、MDI5/6、Phosphor、Remix需分别补齐；对应版本原文已补；字体二进制与上游源资产全量比对及图标例外仍需保持，不泛化为所有图标相同许可。。

## 590. Smiley Sans — 2.0.1 (local provenance)

- 范围/位置：A,B；`assets/fonts/SmileySans-Oblique.woff2`、`renderer/public/fonts/SmileySans-Oblique.woff2`。
- 许可：OFL-1.1。组件版权声明：Copyright (c) 2022--2024, atelierAnchor <https://atelier-anchor.com>,。
- 来源：[对应来源](https://github.com/atelier-anchor/smiley-sans/tree/v2.0.1)。版本依据及SHA见机器索引对应`font:smiley`。
- 完整原文及现有材料：[SmileySans-OFL.txt](materials/font/Smiley_Sans-2.0.1_local_provenance/SmileySans-OFL.txt)
- 用途/集成：原WOFF2文件随包；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：补精确下载来源与文件对应证据。

## 591. Source Han Sans Medium WOFF2 — 2.005 (converted from bundled OTF)

- 范围/位置：A,B；`assets/fonts/SourceHanSansSC-Medium.woff2`。
- 许可：OFL-1.1。组件版权声明：Copyright 2014-2025 Adobe (http://www.adobe.com/), with Reserved Font。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`font:sourcehan-woff`。
- 完整原文及现有材料：[LICENSE.txt](materials/font/Source_Han_Sans_Medium_WOFF2-2.005_converted_from_bundled_OTF/LICENSE.txt)
- 用途/集成：WOFF2原文件随包；修改/补丁：格式转换，保留字形表；renderer/public/fonts/README.md记录无子集化、DSIG省略。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核实OFL保留字体名与格式转换规则；不是仅分发渲染结果。

## 592. ag-psd — 31.0.2

- 范围/位置：A,B；`third_party/cover-psd.cjs`。
- 许可：MIT。组件版权声明：Copyright (c) 2016 Agamnentzar。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`vendored:ag-psd`。
- 完整原文及现有材料：[cover-psd-LICENSE.txt](materials/vendored/ag-psd-31.0.2/cover-psd-LICENSE.txt)；[cover-psd-NOTICE.md](materials/vendored/ag-psd-31.0.2/cover-psd-NOTICE.md)
- 用途/集成：esbuild合并源码/Node转换器；修改/补丁：经过打包minify；自有wrapper为scripts/cover_psd_adapter.cjs。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：ag-psd已记版本，pako/base64-js精确版本及原始构建lock尚未找到。

## 593. pako — 准确版本未查明

- 范围/位置：A,B；`third_party/cover-psd.cjs`。
- 许可：MIT/Zlib; upstream exact version unresolved。组件版权声明：Copyright (C) 2014-2017 by Vitaly Puzrin and Andrei Tuputcyn。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`vendored:pako`。
- 完整原文及现有材料：[cover-psd-pako-LICENSE.txt](materials/vendored/pako-None/cover-psd-pako-LICENSE.txt)；[cover-psd-NOTICE.md](materials/vendored/pako-None/cover-psd-NOTICE.md)
- 用途/集成：esbuild合并源码/Node转换器；修改/补丁：经过打包minify；自有wrapper为scripts/cover_psd_adapter.cjs。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：ag-psd已记版本，pako/base64-js精确版本及原始构建lock尚未找到。

## 594. base64-js — 准确版本未查明

- 范围/位置：A,B；`third_party/cover-psd.cjs`。
- 许可：MIT。组件版权声明：Copyright (c) 2014 Jameson Little。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`vendored:base64-js`。
- 完整原文及现有材料：[cover-psd-base64-LICENSE.txt](materials/vendored/base64-js-None/cover-psd-base64-LICENSE.txt)；[cover-psd-NOTICE.md](materials/vendored/base64-js-None/cover-psd-NOTICE.md)
- 用途/集成：esbuild合并源码/Node转换器；修改/补丁：经过打包minify；自有wrapper为scripts/cover_psd_adapter.cjs。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：ag-psd已记版本，pako/base64-js精确版本及原始构建lock尚未找到。

## 595. 游戏截图/参考图/封面模板 — 准确版本未查明

- 范围/位置：A,B；`assets/design-references/balatro/`、`assets/cover-templates/`。
- 许可：未查明原文件再分发授权。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://www.playbalatro.com/press-kit/)。版本依据及SHA见机器索引对应`assets:game-art`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：原PNG/JPG、裁切图册及含游戏截图的可编辑PSD/XCF随软件分发；修改/补丁：参考图裁切拼接，PSD/XCF嵌入录播冻结帧。
- 源码与配套义务：素材权利人和实际授权范围；软件原件再分发/改作/下游再分发许可。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：press kit与媒体网站图片下载不等于可捆绑素材库；“本轮授权录播截图”未证明永久无限再分发。

## 596. 模型厂商/项目标志 — 准确版本未查明

- 范围/位置：A,B；`assets/`、`website/public/assets/`。
- 许可：商标/版权各自保留，授权范围未查明。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`assets:marks`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：模型工坊识别标志及网站；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：精确文件与来源、商标使用/再分发范围应补到最终资产清单；不要暗示背书。

## 597. Windows System.Speech diagnostic audio — 5.97375 seconds

- 范围/位置：A,B；`assets/diagnostics/speech_en.wav`、`assets/diagnostics/README.txt`。
- 许可：Windows voice-generated output; provenance known, output redistribution terms not verified。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`assets:diagnostic`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：模型准备测试夹具；修改/补丁：合成英文诊断语音；未发现真实私人录音证据。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核实所用系统语音的输出使用条件；不要把它列作用户真实语音泄漏。

## 598. README/网页演示与示例字幕 — 准确版本未查明

- 范围/位置：A；`docs/assets/readme/`、`website/public/assets/woodland.mp4`、`website/deliverables/`。
- 许可：自有编排+第三方品牌/GSAP等需分别确认。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`assets:readme-demo`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：分发渲染输出、网页源码及素材；README不进入当前B；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：本轮检查15个图像文件和5个GIF的首中末采样，共25画面；未OCR全部历史图片/逐帧全部视频；保持原README设计。

## 599. 2ByteASR GIMP cover bridge — local source snapshot

- 范围/位置：A,B；`assets/gimp/2byte-cover-bridge.py`、`assets/gimp/COPYING-GIMP.txt`。
- 许可：GPL-3.0-or-later (explicit local grant)。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`gimp:bridge`。
- 完整原文及现有材料：[COPYING-GIMP.txt](materials/gimp/2ByteASR_GIMP_cover_bridge-local_source_snapshot/COPYING-GIMP.txt)；[RUNTIME-NOTICE.md](materials/gimp/2ByteASR_GIMP_cover_bridge-local_source_snapshot/RUNTIME-NOTICE.md)
- 用途/集成：独立GIMP插件/文件队列；当前封面入口是Qt，完整GIMP不在B；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：现存GPL授权保留；若归属完全自有仍不能撤销既有接受者授权。

## 600. GIMP — 3.2.6 referenced local optional runtime

- 范围/位置：D,E；`assets/gimp/runtime.json`、`scripts/deploy_gimp_runtime.py`。
- 许可：GPL-3.0-or-later and dependencies。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`tool:gimp-external`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：用户另行安装/选择；开发机原运行时存在，但当前B不含tools/gimp-3.2.6；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：不将开发机GIMP全包当成当前Setup组件。

## 601. 随源/随包字幕指导文本 — per-file SHA256

- 范围/位置：A,B；`.agents/skills/2byteskill/SKILL.md`、`.agents/skills/subtitle-theme-aesthetics/SKILL.md`、`assets/design-skills/`。
- 许可：作者自有文本及参考来源需区分。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`skills:shipped`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：直接分发skill/模板文本；不是只分发渲染成片；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：核对文字作者/复制来源；HyperFrames参考提交2be82f00999569e2e2d462a9f3eab57bd36d371e只证明参考版本，非全部授权。

## 602. 本机设计技能/Codex插件工具 — 准确版本未查明

- 范围/位置：E；`.agents/skills/* (except two tracked skills)`、`skills-lock.json`。
- 许可：各自许可，未逐项核实。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`skills:local-only`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：本地开发用；大量技能被gitignore，未在当前B；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：如果未来源ZIP手动包含隐藏目录则重新归A，不得继续称开发专用。

## 603. 用户配置的云ASR/LLM/OSS及CLI服务 — 准确版本未查明

- 范围/位置：D；`twobyteasr/ai_providers.py`、`twobyteasr/spark_asr.py`、`twobyteasr/llm_config.py`。
- 许可：各服务条款；客户SDK另列B。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：**官方精确来源未查明**。版本依据及SHA见机器索引对应`services:external`。
- 完整原文及现有材料：**未取得独立原文**（不是空文件占位）。
- 用途/集成：网络调用或用户安装的CLI；凭据不随包；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：服务品牌、用户同意/数据传输说明与SDK许可分开；未验证外部账户或调用付费接口。

## 604. Inno Setup — 6.7.3

- 范围/位置：B,E；`installer/2ByteASR-frozen.iss`、`Setup embedded installer / installed unins000.exe`。
- 许可：Inno Setup license (BSD-like)。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://raw.githubusercontent.com/jrsoftware/issrc/is-6_7_3/license.txt)。版本依据及SHA见机器索引对应`tool:inno`。
- 完整原文及现有材料：[LICENSE.txt](materials/inno/6.7.3/LICENSE.txt)
- 用途/集成：构建工具及安装器/卸载器代码；解包器报格式6.7.0不是构建工具版本；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：保留实际编译器版本与许可；解包仅验证载荷，不重建安装器。

## 605. mcp — 2.3.0

- 范围/位置：B；`2ByteASR.exe!PYZ:mcp`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/mcp/2.3.0/)；[对应来源](https://github.com/modelcontextprotocol/python-sdk)。版本依据及SHA见机器索引对应`frozen:mcp`。
- 完整原文及现有材料：[LICENSE](materials/frozen/mcp-2.3.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 606. mcp-types — 2.3.0

- 范围/位置：B；`2ByteASR.exe!PYZ:mcp_types`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/mcp-types/2.3.0/)；[对应来源](https://github.com/modelcontextprotocol/python-sdk)。版本依据及SHA见机器索引对应`frozen:mcp-types`。
- 完整原文及现有材料：[LICENSE](materials/frozen/mcp-types-2.3.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 607. pydantic — 2.13.4

- 范围/位置：B；`2ByteASR.exe!PYZ:pydantic`、`pydantic-2.13.4.dist-info/`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/pydantic/2.13.4/)；[对应来源](https://github.com/pydantic/pydantic)。版本依据及SHA见机器索引对应`frozen:pydantic`。
- 完整原文及现有材料：[LICENSE](materials/frozen/pydantic-2.13.4/LICENSE)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 608. pydantic_core — 2.46.4

- 范围/位置：B；`2ByteASR.exe!PYZ:pydantic_core`、`pydantic_core/_pydantic_core.cp310-win_amd64.pyd`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/pydantic_core/2.46.4/)；[对应来源](https://github.com/sponsors/samuelcolvin)。版本依据及SHA见机器索引对应`frozen:pydantic_core`。
- 完整原文及现有材料：[LICENSE](materials/frozen/pydantic_core-2.46.4/LICENSE)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；CPython扩展/DLL随包；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 609. starlette — 1.3.1

- 范围/位置：B；`2ByteASR.exe!PYZ:starlette`。
- 许可：BSD-3-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/starlette/1.3.1/)；[对应来源](https://github.com/Kludex/starlette)。版本依据及SHA见机器索引对应`frozen:starlette`。
- 完整原文及现有材料：[LICENSE.md](materials/frozen/starlette-1.3.1/LICENSE.md)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 610. uvicorn — 0.52.0

- 范围/位置：B；`2ByteASR.exe!PYZ:uvicorn`。
- 许可：BSD-3-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/uvicorn/0.52.0/)；[对应来源](https://github.com/sponsors/encode)。版本依据及SHA见机器索引对应`frozen:uvicorn`。
- 完整原文及现有材料：[LICENSE.md](materials/frozen/uvicorn-0.52.0/LICENSE.md)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 611. sse-starlette — 3.5.0

- 范围/位置：B；`2ByteASR.exe!PYZ:sse_starlette`。
- 许可：BSD-3-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/sse-starlette/3.5.0/)；[对应来源](https://github.com/sysid/sse-starlette)。版本依据及SHA见机器索引对应`frozen:sse-starlette`。
- 完整原文及现有材料：[AUTHORS](materials/frozen/sse-starlette-3.5.0/AUTHORS)；[LICENSE](materials/frozen/sse-starlette-3.5.0/LICENSE)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 612. anyio — 4.14.2

- 范围/位置：B；`2ByteASR.exe!PYZ:anyio`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/anyio/4.14.2/)；[对应来源](https://github.com/agronholm/anyio)。版本依据及SHA见机器索引对应`frozen:anyio`。
- 完整原文及现有材料：[LICENSE](materials/frozen/anyio-4.14.2/LICENSE)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 613. httpx2 — 2.13.1

- 范围/位置：B；`2ByteASR.exe!PYZ:httpx2`、`httpx2-2.13.1.dist-info/`。
- 许可：BSD-3-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/httpx2/2.13.1/)；[对应来源](https://github.com/pydantic/httpx2/blob/main/src/httpx2/CHANGELOG.md)。版本依据及SHA见机器索引对应`frozen:httpx2`。
- 完整原文及现有材料：[LICENSE.md](materials/frozen/httpx2-2.13.1/LICENSE.md)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 614. httpcore2 — 2.13.1

- 范围/位置：B；`2ByteASR.exe!PYZ:httpcore2`、`httpcore2-2.13.1.dist-info/`。
- 许可：BSD-3-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/httpcore2/2.13.1/)；[对应来源](https://github.com/pydantic/httpx2/blob/main/src/httpcore2/CHANGELOG.md)。版本依据及SHA见机器索引对应`frozen:httpcore2`。
- 完整原文及现有材料：[LICENSE.md](materials/frozen/httpcore2-2.13.1/LICENSE.md)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 615. click — 8.4.2

- 范围/位置：B；`2ByteASR.exe!PYZ:click`、`click-8.4.2.dist-info/`。
- 许可：BSD-3-Clause。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/click/8.4.2/)。版本依据及SHA见机器索引对应`frozen:click`。
- 完整原文及现有材料：[LICENSE.txt](materials/frozen/click-8.4.2/LICENSE.txt)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 616. opentelemetry-api — 1.45.1

- 范围/位置：B；`2ByteASR.exe!PYZ:opentelemetry`、`opentelemetry_api-1.45.1.dist-info/`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/opentelemetry-api/1.45.1/)；[对应来源](https://github.com/open-telemetry/opentelemetry-python/tree/main/opentelemetry-api)。版本依据及SHA见机器索引对应`frozen:opentelemetry-api`。
- 完整原文及现有材料：[LICENSE](materials/frozen/opentelemetry-api-1.45.1/LICENSE)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 617. truststore — 0.10.4

- 范围/位置：B；`2ByteASR.exe!PYZ:truststore`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/truststore/0.10.4/)；[对应来源](https://github.com/sethmlarson/truststore)。版本依据及SHA见机器索引对应`frozen:truststore`。
- 完整原文及现有材料：[LICENSE](materials/frozen/truststore-0.10.4/LICENSE)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 618. typing-inspection — 0.4.2

- 范围/位置：B；`2ByteASR.exe!PYZ:typing_inspection`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/typing-inspection/0.4.2/)；[对应来源](https://github.com/pydantic/typing-inspection)。版本依据及SHA见机器索引对应`frozen:typing-inspection`。
- 完整原文及现有材料：[LICENSE](materials/frozen/typing-inspection-0.4.2/LICENSE)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位。

## 619. tzdata — 2026.3

- 范围/位置：B；`2ByteASR.exe!PYZ:tzdata`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/tzdata/2026.3/)；[对应来源](https://github.com/python/tzdata/issues)。版本依据及SHA见机器索引对应`frozen:tzdata`。
- 完整原文及现有材料：[LICENSE](materials/frozen/tzdata-2026.3/LICENSE)；[LICENSE_APACHE](materials/frozen/tzdata-2026.3/licenses/LICENSE_APACHE)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位；IANA 时区数据本身另有公共领域声明，见原文 licenses/LICENSE_APACHE 与上游说明。

## 620. pywin32 — 312

- 范围/位置：B；`2ByteASR.exe!PYZ:pywintypes`、`2ByteASR.exe!PYZ:win32con`、`2ByteASR.exe!PYZ:win32evtlogutil`、`2ByteASR.exe!PYZ:winerror`、`pywin32_system32/pywintypes310.dll`、`win32/_win32sysloader.pyd`、`win32/win32api.pyd`、`win32/win32evtlog.pyd`、`win32/win32job.pyd`、`win32/win32pdh.pyd`。
- 许可：PSF。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/pywin32/312/)；[对应来源](https://github.com/mhammond/pywin32)。版本依据及SHA见机器索引对应`frozen:pywin32`。
- 完整原文及现有材料：[license.txt](materials/frozen/pywin32-312/adodbapi/license.txt)；[License.txt](materials/frozen/pywin32-312/com/License.txt)；[LICENSE](materials/frozen/pywin32-312/com/win32comext/mapi/src/MAPIStubLibrary/LICENSE)；[README.txt](materials/frozen/pywin32-312/isapi/README.txt)；[License.txt](materials/frozen/pywin32-312/pythonwin/License.txt)；[LICENSE.txt](materials/frozen/pywin32-312/pythonwin/pywin/idle/LICENSE.txt)；[License.txt](materials/frozen/pywin32-312/pythonwin/Scintilla/License.txt)；[License.txt](materials/frozen/pywin32-312/win32/License.txt)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；CPython扩展/DLL随包；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位；pywin32 各子目录另有许可原文（adodbapi、Pythonwin、Scintilla、MAPIStubLibrary 等），实际随包的只是 win32 核心扩展与 pywintypes；逐项范围待核。

## 621. pytest — 9.1.1

- 范围/位置：B；`2ByteASR.exe!PYZ:_pytest`。
- 许可：MIT。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://pypi.org/project/pytest/9.1.1/)。版本依据及SHA见机器索引对应`frozen:pytest`。
- 完整原文及现有材料：[LICENSE](materials/frozen/pytest-9.1.1/LICENSE)
- 用途/集成：PyInstaller PYZ模块；0.7.0 起随主程序（本机 MCP 服务的官方 SDK 依赖链）；修改/补丁：未证明逐字节未修改。
- 源码与配套义务：对应版本许可全文、版权与适用NOTICE；先核查原文。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：确认实际模块与该版本来源的字节对应；元数据不可代替上游许可，原文路径已定位；程序不运行测试：0.7.0 起 _pytest 模块被 PyInstaller 沿依赖链一并收入（MCP 依赖链的可选插件导入），之后应在 spec 里排除。

## 622. jonatasgrosman/wav2vec2-large-xlsr-53-japanese — cf031e020336460d15a417eba710bbc5bb43be9a

- 范围/位置：C；`models/wav2vec2-large-xlsr-53-japanese`。
- 许可：Apache-2.0。组件版权声明：组件权利人尚未单独核实；完整原文及其各自版权声明保留，不以许可模板作者代替组件作者。
- 来源：[对应来源](https://huggingface.co/jonatasgrosman/wav2vec2-large-xlsr-53-japanese/tree/cf031e020336460d15a417eba710bbc5bb43be9a)；ModelScope 固定提交 `18a6b5970be543c1171a30e5f2889c63878acd2e`（5 个必需文件与锁定 SHA-256 逐个相同）。版本依据及SHA见机器索引对应`model:ja_ctc_aligner`。
- 完整原文及现有材料：[model-ja_ctc_aligner-README_md.txt](materials/models/ja_ctc_aligner/model-ja_ctc_aligner-README_md.txt)；[apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：模型工坊→download_models.ps1/模型完整性校验→主运行环境 ctc_aligner_worker.py；只用于日语句首校正；修改/补丁：包内没有该模型权重；下载时按文件哈希校验。未修改模型的声明仅限无本轮修改，不代替模型衍生关系证明。
- 源码与配套义务：精确revision模型卡、许可全文、版权/NOTICE、基础模型/词表条款；向用户提供来源及适用条件。第三方源码不是一律强制：以该项实际许可为准；当前收集结果和取得方式见SOURCES.md及上列材料。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；当前组合与源码问题见GPL3_ROUTE.md。待查：required_files只含运行文件；模型卡已按固定revision取得；基础模型 facebook/wav2vec2-large-xlsr-53 与训练数据（Common Voice 6.1、CSS10、JSUT）的条款未逐项核实；模型卡的 Apache-2.0 不自动覆盖数据集条件。

## 624. Khronos Vulkan-Loader（LunarG Vulkan Runtime，`vulkan-1.dll`）— 1.4.363.0

- 范围/位置：B；`third_party/vulkan-loader/vulkan-1.dll`、`third_party/vulkan-loader/VulkanRT-License.txt`（源码树由 `scripts/collect_tools.ps1` 放在 `tools/vulkan-loader/`）。2026-10-17 起，下一版安装包随附；已发布的安装包都没有。
- 许可：Apache-2.0 AND MIT AND HPND-Kevlin-Henney。组件版权声明：The Khronos Group Inc.、LunarG, Inc.、Valve Corporation（2015-2026）；cJSON 为 Dave Gamble（2009）；另有 joseph werle（2014）；`dirent_on_windows` 为 Kevlin Henney（1997, 2003, 2012）。版权行不代表穷尽全部权利人。
- 来源：[LunarG Runtime 组件包 1.4.363.0](https://sdk.lunarg.com/sdk/download/1.4.363.0/windows/VulkanRT-X64-1.4.363.0-Components.zip)（SHA-256 `a25a927a…5769a`），只取 `x64/vulkan-1.dll`（SHA-256 `e1fcfc94…314a3`，LunarG, Inc. Authenticode 签名有效）；[上游固定标签 v1.4.363](https://github.com/KhronosGroup/Vulkan-Loader/tree/v1.4.363)（`9e9518d2`）。版本依据及 SHA 见机器索引对应 `runtime:vulkan-loader` 和 `dependencies.lock.json` 的 `tools.vulkan_loader`。
- 完整原文及现有材料：[VulkanRT-License.txt](materials/vulkan-loader/1.4.363.0/VulkanRT-License.txt)（LunarG 包内原文，含两段 MIT）；[Vulkan-Loader-LICENSE.txt](materials/vulkan-loader/1.4.363.0/Vulkan-Loader-LICENSE.txt)（上游 Apache-2.0 全文）；[HPND-Kevlin-Henney.txt](materials/vulkan-loader/1.4.363.0/HPND-Kevlin-Henney.txt)；[apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：随包 `mpv.exe` 的导入表直接依赖 `vulkan-1.dll`，它只随显卡驱动安装。Windows 工作台启动 mpv 时把这个文件夹追加到 mpv 进程 PATH 的末尾，所以系统 System32 里有（显卡驱动带的）就用系统的，只有没有时才用这份。mpv 只用 D3D11，不创建 Vulkan 实例。修改/补丁：无，官方签名二进制原样随附。
- 源码与配套义务：Apache-2.0、MIT、HPND 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。上游仓库没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用，旧禁售目标撤销；Apache-2.0 与 GPLv3 兼容，且是独立 DLL；当前组合与源码问题见GPL3_ROUTE.md。待查：固定标签与二进制的逐字节对应未自行重建核实。

<!-- native-engine-crates:start -->

以下第 625–755 条由 `scripts/collect_native_engine_licenses.py` 生成，不要手改：合成内核 `twobyte_gpu` 静态链接的 130 个 Rust crate（Windows 版 120 个、Mac 版 108 个）和 Rust 标准库。只在编译时运行的过程宏、构建脚本，以及只给测试、两个平台都用不到的 crate 不进模块，列在 [native-engine-crates.json](native-engine-crates.json)。

## 625. adler2（Rust crate）— 2.0.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：0BSD OR MIT OR Apache-2.0。组件版权声明：Copyright (C) Jonas Schievink <jonasschievink@gmail.com>。版权行不代表穷尽全部权利人。
- 来源：[crates.io adler2 2.0.1](https://crates.io/crates/adler2/2.0.1)（发行包 SHA-256 `32011957…abefa`，与 Cargo.lock 一致）；[上游固定提交 89a031a0](https://github.com/oyvindln/adler2/tree/89a031a0f42eeff31c70dc598b398cbf31f1680f)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#adler2@2.0.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-0BSD](materials/rust/adler2-2.0.1/LICENSE-0BSD)；[LICENSE-APACHE](materials/rust/adler2-2.0.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/adler2-2.0.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：0BSD、Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；许可里有 0BSD，与 GPLv3 的关系待查；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 626. alloc-no-stdlib（Rust crate）— 3.0.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2016 Dropbox, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io alloc-no-stdlib 3.0.0](https://crates.io/crates/alloc-no-stdlib/3.0.0)（发行包 SHA-256 `c2fb6cfd…fcc7a`，与 Cargo.lock 一致）；[上游固定提交 c8778125](https://github.com/dropbox/rust-alloc-no-stdlib/tree/c87781251c135aa8d099da54b60287f4ff0ccf1c)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#alloc-no-stdlib@3.0.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/alloc-no-stdlib-3.0.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：BSD-3-Clause 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 627. allocator-api2（Rust crate）— 0.2.22

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Zakarum。版权行不代表穷尽全部权利人。
- 来源：[crates.io allocator-api2 0.2.22](https://crates.io/crates/allocator-api2/0.2.22)（发行包 SHA-256 `57b212da…5a014`，与 Cargo.lock 一致）；[上游固定提交 e5f95eb0](https://github.com/zakarumych/allocator-api2/tree/e5f95eb0f8ec7569c816d01bd9a4bb1415fb995e)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#allocator-api2@0.2.22` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/allocator-api2-0.2.22/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/allocator-api2-0.2.22/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 628. arrayref（Rust crate）— 0.3.9

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：BSD-2-Clause。组件版权声明：Copyright (c) 2015 David Roundy <roundyd@physics.oregonstate.edu>。版权行不代表穷尽全部权利人。
- 来源：[crates.io arrayref 0.3.9](https://crates.io/crates/arrayref/0.3.9)（发行包 SHA-256 `76a2e812…8fecb`，与 Cargo.lock 一致）；[上游固定提交 f8d0299d](https://github.com/droundy/arrayref/tree/f8d0299d863922db6c409d08098941e833b70d69)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#arrayref@0.3.9` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/arrayref-0.3.9/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：BSD-2-Clause 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 629. arrayvec（Rust crate）— 0.7.9

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Ulrik Sverdrup "bluss" 2015-2023。版权行不代表穷尽全部权利人。
- 来源：[crates.io arrayvec 0.7.9](https://crates.io/crates/arrayvec/0.7.9)（发行包 SHA-256 `47a64a0f…9675d`，与 Cargo.lock 一致）；[上游固定提交 f1a57539](https://github.com/bluss/arrayvec/tree/f1a57539648565150cace9873f86240a7186aa0e)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#arrayvec@0.7.9` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/arrayvec-0.7.9/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/arrayvec-0.7.9/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 630. ash（Rust crate）— 0.38.0+1.3.281

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright 2016 Maik Klein；Copyright (c) 2016 ASH。版权行不代表穷尽全部权利人。
- 来源：[crates.io ash 0.38.0+1.3.281](https://crates.io/crates/ash/0.38.0+1.3.281)（发行包 SHA-256 `0bb44936…3a46f`，与 Cargo.lock 一致）；[上游固定提交 b724b78d](https://github.com/ash-rs/ash/tree/b724b78dac8d83879ed7a1aad2b91bb9f2beb5cf/ash)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#ash@0.38.0+1.3.281` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/ash-0.38.0+1.3.281/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/ash-0.38.0+1.3.281/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 631. bit-set（Rust crate）— 0.11.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2023 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io bit-set 0.11.1](https://crates.io/crates/bit-set/0.11.1)（发行包 SHA-256 `56d87354…a691c`，与 Cargo.lock 一致）；[上游固定提交 cd5b4392](https://github.com/contain-rs/bit-vec/tree/cd5b4392be151fb507f3bdbf71ce1e73885dbc28/set)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#bit-set@0.11.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/bit-set-0.11.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/bit-set-0.11.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 632. bit-vec（Rust crate）— 0.10.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2023 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io bit-vec 0.10.2](https://crates.io/crates/bit-vec/0.10.2)（发行包 SHA-256 `72503af1…082a0`，与 Cargo.lock 一致）；[上游固定提交 3de27646](https://github.com/contain-rs/bit-vec/tree/3de27646deb47a4bd01a6ebfc29e973f5fa32506/vec)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#bit-vec@0.10.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/bit-vec-0.10.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/bit-vec-0.10.2/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 633. bitflags（Rust crate）— 2.13.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2014 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io bitflags 2.13.2](https://crates.io/crates/bitflags/2.13.2)（发行包 SHA-256 `3ded4057…c0b06`，与 Cargo.lock 一致）；[上游固定提交 80ce9b54](https://github.com/bitflags/bitflags/tree/80ce9b545acb0bd42150695fc351889cac1d8eb4)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#bitflags@2.13.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/bitflags-2.13.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/bitflags-2.13.2/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 634. block2（Rust crate）— 0.6.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Mads Marquart。版权行不代表穷尽全部权利人。
- 来源：[crates.io block2 0.6.2](https://crates.io/crates/block2/0.6.2)（发行包 SHA-256 `cdeb9d87…58ef5`，与 Cargo.lock 一致）；[上游固定提交 b4167b58](https://github.com/madsmtm/objc2/tree/b4167b582b2f75f9a1be75495c41b765344fd03c/crates/block2)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#block2@0.6.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-MIT.txt](materials/rust/block2-0.6.2/LICENSE-MIT.txt)；[LICENSE.md](materials/rust/block2-0.6.2/LICENSE.md)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验；上游 LICENSE.md 说这些 crate 多数由 Apple 的 Xcode SDK 生成，SDK 许可对分发派生作品怎么说它没有定论；只有 Mac 版链接它们，Mac 版带内核发行前要由用户决定。

## 635. brotli-decompressor（Rust crate）— 6.4.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：BSD-3-Clause/MIT。组件版权声明：Copyright (c) 2016 Dropbox, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io brotli-decompressor 6.4.2](https://crates.io/crates/brotli-decompressor/6.4.2)（发行包 SHA-256 `968e28b5…502c2`，与 Cargo.lock 一致）；[上游固定提交 e41b4179](https://github.com/dropbox/rust-brotli-decompressor/tree/e41b4179f5c500f1d7d4df8c38ac8d6d616fab4e)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#brotli-decompressor@6.4.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/brotli-decompressor-6.4.2/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：BSD-3-Clause、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 636. bytemuck（Rust crate）— 1.25.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Zlib OR Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2019 Daniel "Lokathor" Gee.。版权行不代表穷尽全部权利人。
- 来源：[crates.io bytemuck 1.25.2](https://crates.io/crates/bytemuck/1.25.2)（发行包 SHA-256 `95832e84…53797`，与 Cargo.lock 一致）；[上游固定提交 f363643e](https://github.com/Lokathor/bytemuck/tree/f363643e951a7ac9e4b9921de982f2b0918902e3)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#bytemuck@1.25.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/bytemuck-1.25.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/bytemuck-1.25.2/LICENSE-MIT)；[LICENSE-ZLIB](materials/rust/bytemuck-1.25.2/LICENSE-ZLIB)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT、Zlib 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 637. cfg-if（Rust crate）— 1.0.5

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2014 Alex Crichton。版权行不代表穷尽全部权利人。
- 来源：[crates.io cfg-if 1.0.5](https://crates.io/crates/cfg-if/1.0.5)（发行包 SHA-256 `4e764817…14600`，与 Cargo.lock 一致）；[上游固定提交 8b0a2b0f](https://github.com/rust-lang/cfg-if/tree/8b0a2b0fc1fa3b3741b9e72895f390cf499fe36f)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#cfg-if@1.0.5` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/cfg-if-1.0.5/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/cfg-if-1.0.5/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 638. codespan-reporting（Rust crate）— 0.13.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Brendan Zabarauskas。版权行不代表穷尽全部权利人。
- 来源：[crates.io codespan-reporting 0.13.1](https://crates.io/crates/codespan-reporting/0.13.1)（发行包 SHA-256 `af491d56…ff681`，与 Cargo.lock 一致）；[上游固定提交 ef354877](https://github.com/brendanzab/codespan/tree/ef354877a16c83e678051830b260a8f9a53778bd/codespan-reporting)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#codespan-reporting@0.13.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/codespan-reporting-0.13.1/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 639. concurrent-queue（Rust crate）— 2.5.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Stjepan Glavina、Taiki Endo、John Nunley。版权行不代表穷尽全部权利人。
- 来源：[crates.io concurrent-queue 2.5.0](https://crates.io/crates/concurrent-queue/2.5.0)（发行包 SHA-256 `4ca0197a…d3973`，与 Cargo.lock 一致）；[上游固定提交 e874f701](https://github.com/smol-rs/concurrent-queue/tree/e874f701f8413de01948c4903f894e5c845d8950)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#concurrent-queue@2.5.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/concurrent-queue-2.5.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/concurrent-queue-2.5.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 640. crossbeam-utils（Rust crate）— 0.8.23

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2019 The Crossbeam Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io crossbeam-utils 0.8.23](https://crates.io/crates/crossbeam-utils/0.8.23)（发行包 SHA-256 `a31eee39…08ac6`，与 Cargo.lock 一致）；[上游固定提交 2920c984](https://github.com/crossbeam-rs/crossbeam/tree/2920c984290229ab4e0ca0452ef09e48a82063f3/crossbeam-utils)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#crossbeam-utils@0.8.23` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/crossbeam-utils-0.8.23/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/crossbeam-utils-0.8.23/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 641. equivalent（Rust crate）— 1.0.3

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2016--2023。版权行不代表穷尽全部权利人。
- 来源：[crates.io equivalent 1.0.3](https://crates.io/crates/equivalent/1.0.3)（发行包 SHA-256 `00d174d5…bd826`，与 Cargo.lock 一致）；[上游固定提交 4ee88130](https://github.com/indexmap-rs/equivalent/tree/4ee88130bd4ab3229e785533da2af641be22deac)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#equivalent@1.0.3` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/equivalent-1.0.3/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/equivalent-1.0.3/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 642. foldhash（Rust crate）— 0.2.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Zlib。组件版权声明：Copyright (c) 2024 Orson Peters。版权行不代表穷尽全部权利人。
- 来源：[crates.io foldhash 0.2.0](https://crates.io/crates/foldhash/0.2.0)（发行包 SHA-256 `77ce24cb…56fdb`，与 Cargo.lock 一致）；[上游固定提交 8f878c63](https://github.com/orlp/foldhash/tree/8f878c636fda9c9e93384824ea45e06d03f009f5)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#foldhash@0.2.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/foldhash-0.2.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Zlib 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 643. font-types（Rust crate）— 0.12.7

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright 2019 Fontations Developers；Copyright (c) 2019 Fontations Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io font-types 0.12.7](https://crates.io/crates/font-types/0.12.7)（发行包 SHA-256 `835ae9d7…2f35d`，与 Cargo.lock 一致）；[上游固定提交 ef666662](https://github.com/googlefonts/fontations/tree/ef666662f5985965bbbb726c4f77d15481831a1b/font-types)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#font-types@0.12.7` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/font-types-0.12.7/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/font-types-0.12.7/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 644. glam（Rust crate）— 0.34.3

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright 2020 Cameron Hart。版权行不代表穷尽全部权利人。
- 来源：[crates.io glam 0.34.3](https://crates.io/crates/glam/0.34.3)（发行包 SHA-256 `62700391…cd0ff`，与 Cargo.lock 一致）；[上游固定提交 26f184cb](https://github.com/bitshifter/glam-rs/tree/26f184cbb7e6e71c35c624aad1eeb5e33d6ac88d)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#glam@0.34.3` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/glam-0.34.3/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/glam-0.34.3/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 645. glow（Rust crate）— 0.18.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0 OR Zlib。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Joshua Groves、Dzmitry Malyshau。版权行不代表穷尽全部权利人。
- 来源：[crates.io glow 0.18.0](https://crates.io/crates/glow/0.18.0)（发行包 SHA-256 `263218b0…d1386`，与 Cargo.lock 一致）；[上游固定提交 62250dc6](https://github.com/grovesNL/glow/tree/62250dc64e7e531c280beea251f39aa49ba0b2f1)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#glow@0.18.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/glow-0.18.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/glow-0.18.0/LICENSE-MIT)；[LICENSE-ZLIB](materials/rust/glow-0.18.0/LICENSE-ZLIB)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT、Zlib 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 646. glutin_wgl_sys（Rust crate）— 0.6.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0。组件版权声明：Copyright 2022 Kirill Chibisov。版权行不代表穷尽全部权利人。
- 来源：[crates.io glutin_wgl_sys 0.6.1](https://crates.io/crates/glutin_wgl_sys/0.6.1)（发行包 SHA-256 `2c4ee00b…2cf3e`，与 Cargo.lock 一致）；[上游固定提交 d9b4fd70](https://github.com/rust-windowing/glutin/tree/d9b4fd7036386c5f23b0a1015a31a986805d4db3/glutin_wgl_sys)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#glutin_wgl_sys@0.6.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/glutin_wgl_sys-0.6.1/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 647. gpu-allocator（Rust crate）— 0.28.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright 2021 Traverse Research B.V.；Copyright (c) 2021 Traverse Research B.V.。版权行不代表穷尽全部权利人。
- 来源：[crates.io gpu-allocator 0.28.0](https://crates.io/crates/gpu-allocator/0.28.0)（发行包 SHA-256 `51255ea7…f8795`，与 Cargo.lock 一致）；[上游固定提交 3d4466e3](https://github.com/Traverse-Research/gpu-allocator/tree/3d4466e3331c43d1f85b937b775427b07d7a32fe)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#gpu-allocator@0.28.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/gpu-allocator-0.28.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/gpu-allocator-0.28.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 648. half（Rust crate）— 2.7.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Kathryn Long。版权行不代表穷尽全部权利人。
- 来源：[crates.io half 2.7.1](https://crates.io/crates/half/2.7.1)（发行包 SHA-256 `6ea2d84b…0d84b`，与 Cargo.lock 一致）；[上游固定提交 8cc891f3](https://github.com/VoidStarKat/half-rs/tree/8cc891f3e4aad956eca7fa79b1f42f87ecd141ae)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#half@2.7.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/half-2.7.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/half-2.7.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 649. harfrust（Rust crate）— 0.16.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：Copyright (c) HarfBuzz developers；Copyright (c) 2020 Yevhenii Reizner；Copyright © 1991-2026 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io harfrust 0.16.2](https://crates.io/crates/harfrust/0.16.2)（发行包 SHA-256 `d29463af…e155f`，与 Cargo.lock 一致）；[上游固定提交 bc38b4e8](https://github.com/harfbuzz/harfrust/tree/bc38b4e8f1e42a67b063e23151346edcabdb0a91/harfrust)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#harfrust@0.16.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/harfrust-0.16.2/LICENSE)；[LICENSE-UNICODE](materials/rust/harfrust-0.16.2/LICENSE-UNICODE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 650. hashbrown（Rust crate）— 0.16.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2016 Amanieu d'Antras。版权行不代表穷尽全部权利人。
- 来源：[crates.io hashbrown 0.16.1](https://crates.io/crates/hashbrown/0.16.1)（发行包 SHA-256 `841d1cc9…d9100`，与 Cargo.lock 一致）；[上游固定提交 1876e4f0](https://github.com/rust-lang/hashbrown/tree/1876e4f02708b93903d55ef598f68e82a826518f)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#hashbrown@0.16.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/hashbrown-0.16.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/hashbrown-0.16.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 651. hashbrown（Rust crate）— 0.17.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2016 Amanieu d'Antras。版权行不代表穷尽全部权利人。
- 来源：[crates.io hashbrown 0.17.2](https://crates.io/crates/hashbrown/0.17.2)（发行包 SHA-256 `735eaa21…921bc`，与 Cargo.lock 一致）；[上游固定提交 83846431](https://github.com/rust-lang/hashbrown/tree/838464314d0fac9e797c9dc1da99e5a4c07c54ae)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#hashbrown@0.17.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/hashbrown-0.17.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/hashbrown-0.17.2/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 652. i_float（Rust crate）— 5.0.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：Copyright (c) 2023 iShape-Rust。版权行不代表穷尽全部权利人。
- 来源：[crates.io i_float 5.0.0](https://crates.io/crates/i_float/5.0.0)（发行包 SHA-256 `9ecaff1c…141e2`，与 Cargo.lock 一致）；[上游固定提交 1f3c41ef](https://github.com/iShape-Rust/iFloat/tree/1f3c41ef54bcdd2a7aa8b85b60e2c52c4ffdd543)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#i_float@5.0.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/i_float-5.0.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 653. i_key_sort（Rust crate）— 0.12.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：Copyright (c) 2024 iShape-Rust。版权行不代表穷尽全部权利人。
- 来源：[crates.io i_key_sort 0.12.0](https://crates.io/crates/i_key_sort/0.12.0)（发行包 SHA-256 `14269ee3…90b6f`，与 Cargo.lock 一致）；[上游固定提交 688424e0](https://github.com/iShape-Rust/iKeySort/tree/688424e09b7758d04e62e350160d164c7384f54b/iKeySort)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#i_key_sort@0.12.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/i_key_sort-0.12.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 654. i_overlay（Rust crate）— 9.3.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Nail Sharipov。版权行不代表穷尽全部权利人。
- 来源：[crates.io i_overlay 9.3.0](https://crates.io/crates/i_overlay/9.3.0)（发行包 SHA-256 `a30d80d5…bc363`，与 Cargo.lock 一致）；[上游固定提交 5fc87dfa](https://github.com/iShape-Rust/iOverlay/tree/5fc87dfa69706b65dadb3779c2a78cedd1ce762b/iOverlay)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#i_overlay@9.3.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：crates.io 发行包里没有许可文件；按 Apache-2.0 使用，全文见 [apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验；上游固定提交的许可文件未取回比对。

## 655. i_shape（Rust crate）— 5.0.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：Copyright (c) 2023 iShape-Rust。版权行不代表穷尽全部权利人。
- 来源：[crates.io i_shape 5.0.0](https://crates.io/crates/i_shape/5.0.0)（发行包 SHA-256 `fa1878f9…20ae5`，与 Cargo.lock 一致）；[上游固定提交 761e9400](https://github.com/iShape-Rust/i_shape/tree/761e9400bce203b27e916e4a5cee56d8b5714d54)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#i_shape@5.0.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/i_shape-5.0.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 656. i_tree（Rust crate）— 0.20.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：Copyright (c) 2024 iShape-Rust。版权行不代表穷尽全部权利人。
- 来源：[crates.io i_tree 0.20.0](https://crates.io/crates/i_tree/0.20.0)（发行包 SHA-256 `048af31d…07d84`，与 Cargo.lock 一致）；[上游固定提交 9563ed41](https://github.com/iShape-Rust/iTree/tree/9563ed41d7f81c2b3503554895160af4c3985054)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#i_tree@0.20.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/i_tree-0.20.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 657. icu_collections（Rust crate）— 2.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io icu_collections 2.4.0](https://crates.io/crates/icu_collections/2.4.0)（发行包 SHA-256 `fe090a42…105dd`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/components/collections)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#icu_collections@2.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/icu_collections-2.4.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 658. icu_locale_core（Rust crate）— 2.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io icu_locale_core 2.4.0](https://crates.io/crates/icu_locale_core/2.4.0)（发行包 SHA-256 `25d29b57…984c0`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/components/locale_core)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#icu_locale_core@2.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/icu_locale_core-2.4.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 659. icu_locale_fallback（Rust crate）— 2.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io icu_locale_fallback 2.4.0](https://crates.io/crates/icu_locale_fallback/2.4.0)（发行包 SHA-256 `406e9ae5…8a43c`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/components/locale_fallback)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#icu_locale_fallback@2.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/icu_locale_fallback-2.4.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 660. icu_locale_fallback_data（Rust crate）— 2.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io icu_locale_fallback_data 2.4.0](https://crates.io/crates/icu_locale_fallback_data/2.4.0)（发行包 SHA-256 `3632ebbd…aa87c`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/provider/data/locale_fallback)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#icu_locale_fallback_data@2.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/icu_locale_fallback_data-2.4.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 661. icu_normalizer（Rust crate）— 2.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io icu_normalizer 2.4.0](https://crates.io/crates/icu_normalizer/2.4.0)（发行包 SHA-256 `404a3b8c…7c599`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/components/normalizer)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#icu_normalizer@2.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/icu_normalizer-2.4.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 662. icu_normalizer_data（Rust crate）— 2.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io icu_normalizer_data 2.4.0](https://crates.io/crates/icu_normalizer_data/2.4.0)（发行包 SHA-256 `20f0088b…e8cbc`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/provider/data/normalizer)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#icu_normalizer_data@2.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/icu_normalizer_data-2.4.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 663. icu_properties（Rust crate）— 2.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io icu_properties 2.4.0](https://crates.io/crates/icu_properties/2.4.0)（发行包 SHA-256 `2ea83d99…a379f`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/components/properties)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#icu_properties@2.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/icu_properties-2.4.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 664. icu_properties_data（Rust crate）— 2.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io icu_properties_data 2.4.0](https://crates.io/crates/icu_properties_data/2.4.0)（发行包 SHA-256 `b98f29af…ddfcf`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/provider/data/properties)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#icu_properties_data@2.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/icu_properties_data-2.4.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 665. icu_provider（Rust crate）— 2.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io icu_provider 2.4.0](https://crates.io/crates/icu_provider/2.4.0)（发行包 SHA-256 `41309931…68514`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/provider/core)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#icu_provider@2.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/icu_provider-2.4.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 666. icu_segmenter（Rust crate）— 2.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io icu_segmenter 2.4.0](https://crates.io/crates/icu_segmenter/2.4.0)（发行包 SHA-256 `61b195dc…7a710`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/components/segmenter)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#icu_segmenter@2.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/icu_segmenter-2.4.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 667. icu_segmenter_data（Rust crate）— 2.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io icu_segmenter_data 2.4.0](https://crates.io/crates/icu_segmenter_data/2.4.0)（发行包 SHA-256 `913a7d29…4b9a3`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/provider/data/segmenter)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#icu_segmenter_data@2.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/icu_segmenter_data-2.4.0/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 668. indexmap（Rust crate）— 2.14.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2016--2017。版权行不代表穷尽全部权利人。
- 来源：[crates.io indexmap 2.14.2](https://crates.io/crates/indexmap/2.14.2)（发行包 SHA-256 `cc4e190f…4c855`，与 Cargo.lock 一致）；[上游固定提交 41a87088](https://github.com/indexmap-rs/indexmap/tree/41a870887c4c77adf665886e63df08f406bfe37a)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#indexmap@2.14.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/indexmap-2.14.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/indexmap-2.14.2/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 669. itoa（Rust crate）— 1.0.19

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io itoa 1.0.19](https://crates.io/crates/itoa/1.0.19)（发行包 SHA-256 `3bd1574e…284d4`，与 Cargo.lock 一致）；[上游固定提交 9339ca99](https://github.com/dtolnay/itoa/tree/9339ca99a43c550b5ee36e2afe524d1c90413461)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#itoa@1.0.19` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/itoa-1.0.19/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/itoa-1.0.19/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 670. khronos-egl（Rust crate）— 6.0.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT/Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Timothée Haudebourg、Sean Kerr。版权行不代表穷尽全部权利人。
- 来源：[crates.io khronos-egl 6.0.0](https://crates.io/crates/khronos-egl/6.0.0)（发行包 SHA-256 `6aae1df2…fdf76`，与 Cargo.lock 一致）；[上游固定提交 5605af04](https://github.com/timothee-haudebourg/khronos-egl/tree/5605af04fb91ca3e5cc314ac374d21c452bb6855)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#khronos-egl@6.0.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/khronos-egl-6.0.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/khronos-egl-6.0.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 671. kurbo（Rust crate）— 0.13.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2018 Raph Levien。版权行不代表穷尽全部权利人。
- 来源：[crates.io kurbo 0.13.1](https://crates.io/crates/kurbo/0.13.1)（发行包 SHA-256 `4b60dfc3…450e2`，与 Cargo.lock 一致）；[上游固定提交 838b69ef](https://github.com/linebender/kurbo/tree/838b69ef35f3381cefc007d86aa8364f5a6dc673/kurbo)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#kurbo@0.13.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/kurbo-0.13.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/kurbo-0.13.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 672. libc（Rust crate）— 0.2.191

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io libc 0.2.191](https://crates.io/crates/libc/0.2.191)（发行包 SHA-256 `65cd87c9…1240a`，与 Cargo.lock 一致）；[上游固定提交 ccc2ff4a](https://github.com/rust-lang/libc/tree/ccc2ff4aaab962f7fde7b8edda7379c045b1ca12)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#libc@0.2.191` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/libc-0.2.191/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/libc-0.2.191/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 673. libloading（Rust crate）— 0.8.9

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：ISC。组件版权声明：Copyright © 2015, Simonas Kazlauskas。版权行不代表穷尽全部权利人。
- 来源：[crates.io libloading 0.8.9](https://crates.io/crates/libloading/0.8.9)（发行包 SHA-256 `d7c4b021…fdc55`，与 Cargo.lock 一致）；[上游固定提交 f4ec9e70](https://github.com/nagisa/rust_libloading/tree/f4ec9e702de2d0778bccff8525dc44e4cacac2d1)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#libloading@0.8.9` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/libloading-0.8.9/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：ISC 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 674. libm（Rust crate）— 0.2.16

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：Copyright (c) 2018 Jorge Aparicio；Copyright © 2005-2020 Rich Felker, et al.；Copyright © 1993,2004 Sun Microsystems or；Copyright © 2003-2011 David Schultz or；Copyright © 2003-2009 Steven G. Kargl or；Copyright © 2003-2009 Bruce D. Evans or；Copyright © 2008 Stephen L. Moshier or；Copyright © 2017-2018 Arm Limited。版权行不代表穷尽全部权利人。
- 来源：[crates.io libm 0.2.16](https://crates.io/crates/libm/0.2.16)（发行包 SHA-256 `b6d2cec3…07981`，与 Cargo.lock 一致）；[上游固定提交 dfd2203a](https://github.com/rust-lang/compiler-builtins/tree/dfd2203a4d6110820ad7bb65cafe1bf331a03a3d/libm)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#libm@0.2.16` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE.txt](materials/rust/libm-0.2.16/LICENSE.txt)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 675. linebender_resource_handle（Rust crate）— 0.1.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT。组件版权声明：许可文件里没有版权行，Cargo.toml 也没写作者。版权行不代表穷尽全部权利人。
- 来源：[crates.io linebender_resource_handle 0.1.1](https://crates.io/crates/linebender_resource_handle/0.1.1)（发行包 SHA-256 `d4a5ff6b…e64f4`，与 Cargo.lock 一致）；[上游固定提交 bd8694ff](https://github.com/linebender/raw_resource_handle/tree/bd8694ffca7550e8d569346c50de5fdcb5c51a7f)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#linebender_resource_handle@0.1.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/linebender_resource_handle-0.1.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/linebender_resource_handle-0.1.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 676. litemap（Rust crate）— 0.8.3

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io litemap 0.8.3](https://crates.io/crates/litemap/0.8.3)（发行包 SHA-256 `47d9d19d…cefae`，与 Cargo.lock 一致）；[上游固定提交 a14f2dad](https://github.com/unicode-org/icu4x/tree/a14f2dad852be26bad277ae704abf27a15cbfed1/utils/litemap)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#litemap@0.8.3` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/litemap-0.8.3/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 677. lock_api（Rust crate）— 0.4.14

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2016 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io lock_api 0.4.14](https://crates.io/crates/lock_api/0.4.14)（发行包 SHA-256 `224399e7…ce965`，与 Cargo.lock 一致）；[上游固定提交 d7828fff](https://github.com/Amanieu/parking_lot/tree/d7828fff7b5d6327ae608e82db45f888b344449a/lock_api)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#lock_api@0.4.14` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/lock_api-0.4.14/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/lock_api-0.4.14/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 678. log（Rust crate）— 0.4.35

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2014 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io log 0.4.35](https://crates.io/crates/log/0.4.35)（发行包 SHA-256 `5d15f86d…1005c`，与 Cargo.lock 一致）；[上游固定提交 a46450ba](https://github.com/rust-lang/log/tree/a46450ba763280c29d35b53aa8ad0ff1fc1d78d0)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#log@0.4.35` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/log-0.4.35/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/log-0.4.35/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 679. macro_rules_attribute（Rust crate）— 0.2.3

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT OR Zlib。组件版权声明：Copyright 2019 Daniel Henry-Mantilla <daniel.henry.mantilla@gmail.com>；Copyright (c) 2019 Daniel Henry-Mantilla <daniel.henry.mantilla@gmail.com>；(C) 2019 Daniel Henry-Mantilla <daniel.henry.mantilla@gmail.com>。版权行不代表穷尽全部权利人。
- 来源：[crates.io macro_rules_attribute 0.2.3](https://crates.io/crates/macro_rules_attribute/0.2.3)（发行包 SHA-256 `b3ae8f6d…ded3c`，与 Cargo.lock 一致）；[上游固定提交 ecc27fb0](https://github.com/danielhenrymantilla/macro_rules_attribute-rs/tree/ecc27fb03c53d885036a4fa053db65a889991e0d)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#macro_rules_attribute@0.2.3` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/macro_rules_attribute-0.2.3/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/macro_rules_attribute-0.2.3/LICENSE-MIT)；[LICENSE-ZLIB](materials/rust/macro_rules_attribute-0.2.3/LICENSE-ZLIB)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT、Zlib 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 680. memchr（Rust crate）— 2.8.4

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unlicense OR MIT。组件版权声明：Copyright (c) 2015 Andrew Gallant。版权行不代表穷尽全部权利人。
- 来源：[crates.io memchr 2.8.4](https://crates.io/crates/memchr/2.8.4)（发行包 SHA-256 `4566d79b…6eb36`，与 Cargo.lock 一致）；[上游固定提交 9a179612](https://github.com/BurntSushi/memchr/tree/9a179612d1a534ccd33546b9b21b44cc4ab3dfa6)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#memchr@2.8.4` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[COPYING](materials/rust/memchr-2.8.4/COPYING)；[LICENSE-MIT](materials/rust/memchr-2.8.4/LICENSE-MIT)；[UNLICENSE](materials/rust/memchr-2.8.4/UNLICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT、Unlicense 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 681. miniz_oxide（Rust crate）— 0.9.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Zlib OR Apache-2.0。组件版权声明：Copyright 2013-2014 RAD Game Tools and Valve Software；Copyright 2010-2014 Rich Geldreich and Tenacious Software LLC；Copyright (c) 2017 Frommi；Copyright (c) 2017-2024 oyvindln；Copyright (c) 2020 Frommi。版权行不代表穷尽全部权利人。
- 来源：[crates.io miniz_oxide 0.9.1](https://crates.io/crates/miniz_oxide/0.9.1)（发行包 SHA-256 `b63fbc4a…c4b4c`，与 Cargo.lock 一致）；[上游固定提交 4e582392](https://github.com/Frommi/miniz_oxide/tree/master/miniz_oxide/tree/4e582392df3a739d2b0dfd2c537dc33e8942be38/miniz_oxide)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#miniz_oxide@0.9.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/miniz_oxide-0.9.1/LICENSE)；[LICENSE-APACHE.md](materials/rust/miniz_oxide-0.9.1/LICENSE-APACHE.md)；[LICENSE-MIT.md](materials/rust/miniz_oxide-0.9.1/LICENSE-MIT.md)；[LICENSE-ZLIB.md](materials/rust/miniz_oxide-0.9.1/LICENSE-ZLIB.md)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT、Zlib 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 682. naga（Rust crate）— 31.0.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2026 The gfx-rs developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io naga 31.0.1](https://crates.io/crates/naga/31.0.1)（发行包 SHA-256 `17ba9a16…7f508`，与 Cargo.lock 一致）；[上游固定提交 c1581b33](https://github.com/gfx-rs/wgpu/tree/c1581b33f57e9fa48a2fa9dcaa2f7d367abd4951/naga)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#naga@31.0.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE.APACHE](materials/rust/naga-31.0.1/LICENSE.APACHE)；[LICENSE.MIT](materials/rust/naga-31.0.1/LICENSE.MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 683. naga-types（Rust crate）— 31.0.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2026 The gfx-rs developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io naga-types 31.0.1](https://crates.io/crates/naga-types/31.0.1)（发行包 SHA-256 `2428c828…80cc3`，与 Cargo.lock 一致）；[上游固定提交 c1581b33](https://github.com/gfx-rs/wgpu/tree/c1581b33f57e9fa48a2fa9dcaa2f7d367abd4951/naga-types)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#naga-types@31.0.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE.APACHE](materials/rust/naga-types-31.0.1/LICENSE.APACHE)；[LICENSE.MIT](materials/rust/naga-types-31.0.1/LICENSE.MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 684. num-traits（Rust crate）— 0.2.19

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2014 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io num-traits 0.2.19](https://crates.io/crates/num-traits/0.2.19)（发行包 SHA-256 `071dfc06…62841`，与 Cargo.lock 一致）；[上游固定提交 7ec3d41d](https://github.com/rust-num/num-traits/tree/7ec3d41d39b28190ec1d42db38021107b3951f3a)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#num-traits@0.2.19` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/num-traits-0.2.19/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/num-traits-0.2.19/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 685. objc2（Rust crate）— 0.6.5

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Mads Marquart。版权行不代表穷尽全部权利人。
- 来源：[crates.io objc2 0.6.5](https://crates.io/crates/objc2/0.6.5)（发行包 SHA-256 `08849bbd…981f8`，与 Cargo.lock 一致）；[上游固定提交 d7d2fa23](https://github.com/madsmtm/objc2/tree/d7d2fa23ceaa5e6096c923b081040e5d81b3b9df/crates/objc2)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#objc2@0.6.5` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-MIT.txt](materials/rust/objc2-0.6.5/LICENSE-MIT.txt)；[LICENSE.md](materials/rust/objc2-0.6.5/LICENSE.md)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验；上游 LICENSE.md 说这些 crate 多数由 Apple 的 Xcode SDK 生成，SDK 许可对分发派生作品怎么说它没有定论；只有 Mac 版链接它们，Mac 版带内核发行前要由用户决定。

## 686. objc2-core-foundation（Rust crate）— 0.3.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Zlib OR Apache-2.0 OR MIT。组件版权声明：许可文件里没有版权行，Cargo.toml 也没写作者。版权行不代表穷尽全部权利人。
- 来源：[crates.io objc2-core-foundation 0.3.2](https://crates.io/crates/objc2-core-foundation/0.3.2)（发行包 SHA-256 `2a180dd8…9d536`，与 Cargo.lock 一致）；[上游固定提交 7b1abfd7](https://github.com/madsmtm/objc2/tree/7b1abfd750a2cacaea71d6a56ecfb83cb7de560b/framework-crates/objc2-core-foundation)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#objc2-core-foundation@0.3.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：crates.io 发行包里没有许可文件；按 Apache-2.0 使用，全文见 [apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT、Zlib 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验；上游固定提交的许可文件未取回比对；上游 LICENSE.md 说这些 crate 多数由 Apple 的 Xcode SDK 生成，SDK 许可对分发派生作品怎么说它没有定论；只有 Mac 版链接它们，Mac 版带内核发行前要由用户决定。

## 687. objc2-core-graphics（Rust crate）— 0.3.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Zlib OR Apache-2.0 OR MIT。组件版权声明：许可文件里没有版权行，Cargo.toml 也没写作者。版权行不代表穷尽全部权利人。
- 来源：[crates.io objc2-core-graphics 0.3.2](https://crates.io/crates/objc2-core-graphics/0.3.2)（发行包 SHA-256 `e022c9d0…0a807`，与 Cargo.lock 一致）；[上游固定提交 7b1abfd7](https://github.com/madsmtm/objc2/tree/7b1abfd750a2cacaea71d6a56ecfb83cb7de560b/framework-crates/objc2-core-graphics)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#objc2-core-graphics@0.3.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：crates.io 发行包里没有许可文件；按 Apache-2.0 使用，全文见 [apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT、Zlib 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验；上游固定提交的许可文件未取回比对；上游 LICENSE.md 说这些 crate 多数由 Apple 的 Xcode SDK 生成，SDK 许可对分发派生作品怎么说它没有定论；只有 Mac 版链接它们，Mac 版带内核发行前要由用户决定。

## 688. objc2-encode（Rust crate）— 4.1.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Mads Marquart。版权行不代表穷尽全部权利人。
- 来源：[crates.io objc2-encode 4.1.0](https://crates.io/crates/objc2-encode/4.1.0)（发行包 SHA-256 `ef25abbc…d0c33`，与 Cargo.lock 一致）；[上游固定提交 8d214f54](https://github.com/madsmtm/objc2/tree/8d214f5477365ffcbcbb7de058c86ed9a518efb7/crates/objc2-encode)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#objc2-encode@4.1.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-MIT.txt](materials/rust/objc2-encode-4.1.0/LICENSE-MIT.txt)；[LICENSE.md](materials/rust/objc2-encode-4.1.0/LICENSE.md)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验；上游 LICENSE.md 说这些 crate 多数由 Apple 的 Xcode SDK 生成，SDK 许可对分发派生作品怎么说它没有定论；只有 Mac 版链接它们，Mac 版带内核发行前要由用户决定。

## 689. objc2-foundation（Rust crate）— 0.3.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：许可文件里没有版权行，Cargo.toml 也没写作者。版权行不代表穷尽全部权利人。
- 来源：[crates.io objc2-foundation 0.3.2](https://crates.io/crates/objc2-foundation/0.3.2)（发行包 SHA-256 `e3e0adef…f3272`，与 Cargo.lock 一致）；[上游固定提交 7b1abfd7](https://github.com/madsmtm/objc2/tree/7b1abfd750a2cacaea71d6a56ecfb83cb7de560b/framework-crates/objc2-foundation)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#objc2-foundation@0.3.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-MIT.txt](materials/rust/objc2-foundation-0.3.2/LICENSE-MIT.txt)；[LICENSE.md](materials/rust/objc2-foundation-0.3.2/LICENSE.md)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验；上游 LICENSE.md 说这些 crate 多数由 Apple 的 Xcode SDK 生成，SDK 许可对分发派生作品怎么说它没有定论；只有 Mac 版链接它们，Mac 版带内核发行前要由用户决定。

## 690. objc2-metal（Rust crate）— 0.3.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Zlib OR Apache-2.0 OR MIT。组件版权声明：许可文件里没有版权行，Cargo.toml 也没写作者。版权行不代表穷尽全部权利人。
- 来源：[crates.io objc2-metal 0.3.2](https://crates.io/crates/objc2-metal/0.3.2)（发行包 SHA-256 `a0125f77…04794`，与 Cargo.lock 一致）；[上游固定提交 7b1abfd7](https://github.com/madsmtm/objc2/tree/7b1abfd750a2cacaea71d6a56ecfb83cb7de560b/framework-crates/objc2-metal)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#objc2-metal@0.3.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：crates.io 发行包里没有许可文件；按 Apache-2.0 使用，全文见 [apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT、Zlib 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验；上游固定提交的许可文件未取回比对；上游 LICENSE.md 说这些 crate 多数由 Apple 的 Xcode SDK 生成，SDK 许可对分发派生作品怎么说它没有定论；只有 Mac 版链接它们，Mac 版带内核发行前要由用户决定。

## 691. objc2-quartz-core（Rust crate）— 0.3.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Zlib OR Apache-2.0 OR MIT。组件版权声明：许可文件里没有版权行，Cargo.toml 也没写作者。版权行不代表穷尽全部权利人。
- 来源：[crates.io objc2-quartz-core 0.3.2](https://crates.io/crates/objc2-quartz-core/0.3.2)（发行包 SHA-256 `96c13584…37f1f`，与 Cargo.lock 一致）；[上游固定提交 7b1abfd7](https://github.com/madsmtm/objc2/tree/7b1abfd750a2cacaea71d6a56ecfb83cb7de560b/framework-crates/objc2-quartz-core)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#objc2-quartz-core@0.3.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：crates.io 发行包里没有许可文件；按 Apache-2.0 使用，全文见 [apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT、Zlib 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验；上游固定提交的许可文件未取回比对；上游 LICENSE.md 说这些 crate 多数由 Apple 的 Xcode SDK 生成，SDK 许可对分发派生作品怎么说它没有定论；只有 Mac 版链接它们，Mac 版带内核发行前要由用户决定。

## 692. once_cell（Rust crate）— 1.21.4

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Aleksey Kladov。版权行不代表穷尽全部权利人。
- 来源：[crates.io once_cell 1.21.4](https://crates.io/crates/once_cell/1.21.4)（发行包 SHA-256 `9f7c3e4b…13b50`，与 Cargo.lock 一致）；[上游固定提交 80fe900b](https://github.com/matklad/once_cell/tree/80fe900b21f6d76c1a2ed74d3343e8a3a88c46d0)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#once_cell@1.21.4` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/once_cell-1.21.4/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/once_cell-1.21.4/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 693. ordered-float（Rust crate）— 5.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：Copyright (c) 2015 Jonathan Reem。版权行不代表穷尽全部权利人。
- 来源：[crates.io ordered-float 5.4.0](https://crates.io/crates/ordered-float/5.4.0)（发行包 SHA-256 `c860fd32…62e96`，与 Cargo.lock 一致）；[上游固定提交 2409c9f6](https://github.com/reem/rust-ordered-float/tree/2409c9f6bb3c6d8ebaa7678d07629cd56bf7f0b7)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#ordered-float@5.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-MIT](materials/rust/ordered-float-5.4.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 694. parking_lot（Rust crate）— 0.12.5

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2016 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io parking_lot 0.12.5](https://crates.io/crates/parking_lot/0.12.5)（发行包 SHA-256 `93857453…45a1a`，与 Cargo.lock 一致）；[上游固定提交 d7828fff](https://github.com/Amanieu/parking_lot/tree/d7828fff7b5d6327ae608e82db45f888b344449a)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#parking_lot@0.12.5` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/parking_lot-0.12.5/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/parking_lot-0.12.5/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 695. parking_lot_core（Rust crate）— 0.9.12

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2016 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io parking_lot_core 0.9.12](https://crates.io/crates/parking_lot_core/0.9.12)（发行包 SHA-256 `26216859…b64c1`，与 Cargo.lock 一致）；[上游固定提交 d7828fff](https://github.com/Amanieu/parking_lot/tree/d7828fff7b5d6327ae608e82db45f888b344449a/core)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#parking_lot_core@0.9.12` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/parking_lot_core-0.9.12/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/parking_lot_core-0.9.12/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 696. parlance（Rust crate）— 0.1.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright 2020 the Parley Authors。版权行不代表穷尽全部权利人。
- 来源：[crates.io parlance 0.1.2](https://crates.io/crates/parlance/0.1.2)（发行包 SHA-256 `d4dcf649…e03ef`，与 Cargo.lock 一致）；[上游固定提交 030e8f77](https://github.com/linebender/parley/tree/030e8f77d21a23591412c9b77d22d2c48cf65e40/parlance)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#parlance@0.1.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/parlance-0.1.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/parlance-0.1.2/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 697. parley_data（Rust crate）— 0.14.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright 2020 the Parley Authors。版权行不代表穷尽全部权利人。
- 来源：[crates.io parley_data 0.14.0](https://crates.io/crates/parley_data/0.14.0)（发行包 SHA-256 `adaec415…de6fb`，与 Cargo.lock 一致）；[上游固定提交 030e8f77](https://github.com/linebender/parley/tree/030e8f77d21a23591412c9b77d22d2c48cf65e40/parley_data)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#parley_data@0.14.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/parley_data-0.14.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/parley_data-0.14.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 698. parley_emoji（Rust crate）— 0.14.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：Copyright 2020 the Parley Authors；Copyright (c) 2026 Christian Hansen <chansen@cpan.org>。版权行不代表穷尽全部权利人。
- 来源：[crates.io parley_emoji 0.14.0](https://crates.io/crates/parley_emoji/0.14.0)（发行包 SHA-256 `5bbf00ee…1f7a1`，与 Cargo.lock 一致）；[上游固定提交 030e8f77](https://github.com/linebender/parley/tree/030e8f77d21a23591412c9b77d22d2c48cf65e40/parley_emoji)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#parley_emoji@0.14.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-MIT](materials/rust/parley_emoji-0.14.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 699. parley_engine（Rust crate）— 0.14.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright 2025 the Parley Authors。版权行不代表穷尽全部权利人。
- 来源：[crates.io parley_engine 0.14.0](https://crates.io/crates/parley_engine/0.14.0)（发行包 SHA-256 `69dd62a7…d06b9`，与 Cargo.lock 一致）；[上游固定提交 030e8f77](https://github.com/linebender/parley/tree/030e8f77d21a23591412c9b77d22d2c48cf65e40/parley_engine)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#parley_engine@0.14.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/parley_engine-0.14.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/parley_engine-0.14.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 700. pollster（Rust crate）— 1.0.3

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2020-2021 Joshua Barretto。版权行不代表穷尽全部权利人。
- 来源：[crates.io pollster 1.0.3](https://crates.io/crates/pollster/1.0.3)（发行包 SHA-256 `7e9b9cf6…550ab`，与 Cargo.lock 一致）；[上游固定提交 3870c259](https://github.com/zesterer/pollster/tree/3870c2593a34f012868e874ec5e4552487ad0b6a)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#pollster@1.0.3` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/pollster-1.0.3/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/pollster-1.0.3/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 701. polycool（Rust crate）— 0.4.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2018 Raph Levien。版权行不代表穷尽全部权利人。
- 来源：[crates.io polycool 0.4.0](https://crates.io/crates/polycool/0.4.0)（发行包 SHA-256 `50596ddc…2a5a6`，与 Cargo.lock 一致）；[上游固定提交 0ffc830e](https://github.com/linebender/kurbo/tree/0ffc830eca99e68ba6bab54224cfac2c66bde2f9/polycool)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#polycool@0.4.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/polycool-0.4.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/polycool-0.4.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 702. potential_utf（Rust crate）— 0.1.6

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io potential_utf 0.1.6](https://crates.io/crates/potential_utf/0.1.6)（发行包 SHA-256 `d83eb9bc…d7661`，与 Cargo.lock 一致）；[上游固定提交 a14f2dad](https://github.com/unicode-org/icu4x/tree/a14f2dad852be26bad277ae704abf27a15cbfed1/utils/potential_utf)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#potential_utf@0.1.6` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/potential_utf-0.1.6/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 703. presser（Rust crate）— 0.3.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2019 Embark Studios。版权行不代表穷尽全部权利人。
- 来源：[crates.io presser 0.3.1](https://crates.io/crates/presser/0.3.1)（发行包 SHA-256 `e8cf8e6a…77bfa`，与 Cargo.lock 一致）；[上游固定提交 eea26399](https://github.com/EmbarkStudios/presser/tree/eea263995892b761aae6307b0c2952cc7170a6bb)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#presser@0.3.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/presser-0.3.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/presser-0.3.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 704. profiling（Rust crate）— 1.0.18

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Philip Degarmo。版权行不代表穷尽全部权利人。
- 来源：[crates.io profiling 1.0.18](https://crates.io/crates/profiling/1.0.18)（发行包 SHA-256 `3d595e54…6bcf5`，与 Cargo.lock 一致）；[上游固定提交 82715511](https://github.com/aclysma/profiling/tree/8271551172eb6fa4cba47369aedd93790c623df9/profiling)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#profiling@1.0.18` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：crates.io 发行包里没有许可文件；按 Apache-2.0 使用，全文见 [apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验；上游固定提交的许可文件未取回比对。

## 705. pyo3（Rust crate）— 0.30.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2017-present PyO3 Project and Contributors.  https://github.com/PyO3；Copyright (c) 2023-present PyO3 Project and Contributors.  https://github.com/PyO3。版权行不代表穷尽全部权利人。
- 来源：[crates.io pyo3 0.30.1](https://crates.io/crates/pyo3/0.30.1)（发行包 SHA-256 `229ca13b…e0de4`，与 Cargo.lock 一致）；[上游固定提交 f1685386](https://github.com/pyo3/pyo3/tree/f168538672f2c32e32f7c1b702a502ee92de1edf)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#pyo3@0.30.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/pyo3-0.30.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/pyo3-0.30.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 706. pyo3-ffi（Rust crate）— 0.30.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2017-present PyO3 Project and Contributors.  https://github.com/PyO3；Copyright (c) 2023-present PyO3 Project and Contributors.  https://github.com/PyO3。版权行不代表穷尽全部权利人。
- 来源：[crates.io pyo3-ffi 0.30.1](https://crates.io/crates/pyo3-ffi/0.30.1)（发行包 SHA-256 `5e7ff73c…4d1c4`，与 Cargo.lock 一致）；[上游固定提交 f1685386](https://github.com/pyo3/pyo3/tree/f168538672f2c32e32f7c1b702a502ee92de1edf/pyo3-ffi)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#pyo3-ffi@0.30.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/pyo3-ffi-0.30.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/pyo3-ffi-0.30.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 707. range-alloc（Rust crate）— 0.1.5

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2023 The gfx-rs developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io range-alloc 0.1.5](https://crates.io/crates/range-alloc/0.1.5)（发行包 SHA-256 `ca454197…d1d08`，与 Cargo.lock 一致）；[上游固定提交 34a5b93f](https://github.com/gfx-rs/range-alloc/tree/34a5b93f04850e25315f87841d2555f2c0e0ed80)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#range-alloc@0.1.5` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE.APACHE](materials/rust/range-alloc-0.1.5/LICENSE.APACHE)；[LICENSE.MIT](materials/rust/range-alloc-0.1.5/LICENSE.MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 708. raw-window-handle（Rust crate）— 0.6.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0 OR Zlib。组件版权声明：Copyright (c) 2019 Osspial；Copyright (c) 2020 Osspial。版权行不代表穷尽全部权利人。
- 来源：[crates.io raw-window-handle 0.6.2](https://crates.io/crates/raw-window-handle/0.6.2)（发行包 SHA-256 `20675572…1c539`，与 Cargo.lock 一致）；[上游固定提交 5fda8e84](https://github.com/rust-windowing/raw-window-handle/tree/5fda8e8420b069368e9450e70c2869e32dcdffc1)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#raw-window-handle@0.6.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE.md](materials/rust/raw-window-handle-0.6.2/LICENSE-APACHE.md)；[LICENSE-MIT.md](materials/rust/raw-window-handle-0.6.2/LICENSE-MIT.md)；[LICENSE-ZLIB.md](materials/rust/raw-window-handle-0.6.2/LICENSE-ZLIB.md)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT、Zlib 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 709. raw-window-metal（Rust crate）— 1.1.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行，Cargo.toml 也没写作者。版权行不代表穷尽全部权利人。
- 来源：[crates.io raw-window-metal 1.1.0](https://crates.io/crates/raw-window-metal/1.1.0)（发行包 SHA-256 `40d21345…ce135`，与 Cargo.lock 一致）；[上游固定提交 1b92ba84](https://github.com/rust-windowing/raw-window-metal/tree/1b92ba84006b2d924e066d42ed77aaa58c0b4c62)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#raw-window-metal@1.1.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/raw-window-metal-1.1.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/raw-window-metal-1.1.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 710. read-fonts（Rust crate）— 0.47.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright 2019 Fontations Developers；Copyright (c) 2019 Fontations Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io read-fonts 0.47.0](https://crates.io/crates/read-fonts/0.47.0)（发行包 SHA-256 `a39d2f8f…53897`，与 Cargo.lock 一致）；[上游固定提交 73fab693](https://github.com/googlefonts/fontations/tree/73fab6938e44c6bd9f3afe2f4eda1cd66a603eec/read-fonts)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#read-fonts@0.47.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/read-fonts-0.47.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/read-fonts-0.47.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 711. renderdoc-sys（Rust crate）— 1.1.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2022 Eyal Kalderon。版权行不代表穷尽全部权利人。
- 来源：[crates.io renderdoc-sys 1.1.0](https://crates.io/crates/renderdoc-sys/1.1.0)（发行包 SHA-256 `19b30a45…c4832`，与 Cargo.lock 一致）；[上游固定提交 0276afc3](https://github.com/ebkalderon/renderdoc-rs/tree/0276afc3686dd3ee9475798ed8ab89026d74143d/renderdoc-sys)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#renderdoc-sys@1.1.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/renderdoc-sys-1.1.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/renderdoc-sys-1.1.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 712. rustc-hash（Rust crate）— 1.1.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0/MIT。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io rustc-hash 1.1.0](https://crates.io/crates/rustc-hash/1.1.0)（发行包 SHA-256 `08d43f7a…c6ce2`，与 Cargo.lock 一致）；[上游固定提交 6fc9a706](https://github.com/rust-lang-nursery/rustc-hash/tree/6fc9a706a9312ee801c7e77ca06c0782fa9eadef)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#rustc-hash@1.1.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/rustc-hash-1.1.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/rustc-hash-1.1.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 713. scopeguard（Rust crate）— 1.2.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2016-2019 Ulrik Sverdrup "bluss" and scopeguard developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io scopeguard 1.2.0](https://crates.io/crates/scopeguard/1.2.0)（发行包 SHA-256 `94143f37…e9f49`，与 Cargo.lock 一致）；[上游固定提交 bb988222](https://github.com/bluss/scopeguard/tree/bb988222848d39b0b9037b29da3a3a1eb05ebf4b)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#scopeguard@1.2.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/scopeguard-1.2.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/scopeguard-1.2.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 714. serde（Rust crate）— 1.0.230

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Erick Tryzelaar、David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io serde 1.0.230](https://crates.io/crates/serde/1.0.230)（发行包 SHA-256 `8437a8b4…4f7a9`，与 Cargo.lock 一致）；[上游固定提交 0233d417](https://github.com/serde-rs/serde/tree/0233d417233589e5429d6235cacdb93d738d543a/serde)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#serde@1.0.230` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/serde-1.0.230/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/serde-1.0.230/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 715. serde_core（Rust crate）— 1.0.230

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Erick Tryzelaar、David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io serde_core 1.0.230](https://crates.io/crates/serde_core/1.0.230)（发行包 SHA-256 `10d1b8f4…d9d28`，与 Cargo.lock 一致）；[上游固定提交 0233d417](https://github.com/serde-rs/serde/tree/0233d417233589e5429d6235cacdb93d738d543a/serde_core)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#serde_core@1.0.230` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/serde_core-1.0.230/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/serde_core-1.0.230/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 716. serde_json（Rust crate）— 1.0.157

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行，Cargo.toml 也没写作者。版权行不代表穷尽全部权利人。
- 来源：[crates.io serde_json 1.0.157](https://crates.io/crates/serde_json/1.0.157)（发行包 SHA-256 `debc07d7…eb9cc`，与 Cargo.lock 一致）；[上游固定提交 fb0e0849](https://github.com/serde-rs/json/tree/fb0e0849a5f39efdf2847519d762fd130ec9f290)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#serde_json@1.0.157` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/serde_json-1.0.157/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/serde_json-1.0.157/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 717. skrifa（Rust crate）— 0.50.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright 2019 Fontations Developers；Copyright (c) 2019 Fontations Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io skrifa 0.50.0](https://crates.io/crates/skrifa/0.50.0)（发行包 SHA-256 `e85ba678…79dfe`，与 Cargo.lock 一致）；[上游固定提交 73fab693](https://github.com/googlefonts/fontations/tree/73fab6938e44c6bd9f3afe2f4eda1cd66a603eec/skrifa)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#skrifa@0.50.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/skrifa-0.50.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/skrifa-0.50.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 718. smallvec（Rust crate）— 1.16.6

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2018 The Servo Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io smallvec 1.16.6](https://crates.io/crates/smallvec/1.16.6)（发行包 SHA-256 `32445425…f7b59`，与 Cargo.lock 一致）；[上游固定提交 347b5c34](https://github.com/smallvec/smallvec/tree/347b5c346168f9648bf4298d6ed49deda7e18aeb)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#smallvec@1.16.6` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/smallvec-1.16.6/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/smallvec-1.16.6/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 719. spirv（Rust crate）— 0.4.0+sdk-1.4.341.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Lei Zhang。版权行不代表穷尽全部权利人。
- 来源：[crates.io spirv 0.4.0+sdk-1.4.341.0](https://crates.io/crates/spirv/0.4.0+sdk-1.4.341.0)（发行包 SHA-256 `d9571ea9…6744f`，与 Cargo.lock 一致）；[上游固定提交 8afc3d0a](https://github.com/gfx-rs/rspirv/tree/8afc3d0ac8e158128cd1410bb2e4b4c26ab11bb4/spirv)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#spirv@0.4.0+sdk-1.4.341.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：crates.io 发行包里没有许可文件；按 Apache-2.0 使用，全文见 [apache-2.0.txt](materials/common/apache-2.0.txt)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验；上游固定提交的许可文件未取回比对。

## 720. stable_deref_trait（Rust crate）— 1.2.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2017 Robert Grosse。版权行不代表穷尽全部权利人。
- 来源：[crates.io stable_deref_trait 1.2.1](https://crates.io/crates/stable_deref_trait/1.2.1)（发行包 SHA-256 `6ce2be8d…10596`，与 Cargo.lock 一致）；[上游固定提交 30002b42](https://github.com/storyyeller/stable_deref_trait/tree/30002b4228f7cdee309217b6bf6eee099dda0b00)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#stable_deref_trait@1.2.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/stable_deref_trait-1.2.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/stable_deref_trait-1.2.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 721. static_assertions（Rust crate）— 1.1.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2017 Nikolai Vazquez。版权行不代表穷尽全部权利人。
- 来源：[crates.io static_assertions 1.1.0](https://crates.io/crates/static_assertions/1.1.0)（发行包 SHA-256 `a2eb9349…7543f`，与 Cargo.lock 一致）；[上游固定提交 18bc65a0](https://github.com/nvzqz/static-assertions-rs/tree/18bc65a094d890fe1faa5d3ccb70f12b89eabf56)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#static_assertions@1.1.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/static_assertions-1.1.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/static_assertions-1.1.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 722. strict-num（Rust crate）— 0.1.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：Copyright (c) 2022 Yevhenii Reizner。版权行不代表穷尽全部权利人。
- 来源：[crates.io strict-num 0.1.1](https://crates.io/crates/strict-num/0.1.1)（发行包 SHA-256 `6637bab7…06731`，与 Cargo.lock 一致）；[上游固定提交 edf5020c](https://github.com/RazrFalcon/strict-num/tree/edf5020c215063c3a9eb8fcac463c82eaceba6df)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#strict-num@0.1.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/strict-num-0.1.1/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 723. thiserror（Rust crate）— 2.0.21

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io thiserror 2.0.21](https://crates.io/crates/thiserror/2.0.21)（发行包 SHA-256 `09e52cb8…d189e`，与 Cargo.lock 一致）；[上游固定提交 b1827ee0](https://github.com/dtolnay/thiserror/tree/b1827ee06f81a7d7f954e676771e19a97f9f8e3b)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#thiserror@2.0.21` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/thiserror-2.0.21/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/thiserror-2.0.21/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 724. tiny-skia（Rust crate）— 0.11.4

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2011 Google Inc. All rights reserved.；Copyright (c) 2020 Yevhenii Reizner All rights reserved.。版权行不代表穷尽全部权利人。
- 来源：[crates.io tiny-skia 0.11.4](https://crates.io/crates/tiny-skia/0.11.4)（发行包 SHA-256 `83d13394…b09ab`，与 Cargo.lock 一致）；[上游固定提交 ce3fe9ba](https://github.com/RazrFalcon/tiny-skia/tree/ce3fe9bab0659fb928d6c22c03b74e009a8a2b77)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#tiny-skia@0.11.4` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/tiny-skia-0.11.4/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：BSD-3-Clause 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 725. tiny-skia-path（Rust crate）— 0.11.4

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：BSD-3-Clause。组件版权声明：Copyright (c) 2011 Google Inc. All rights reserved.；Copyright (c) 2020 Yevhenii Reizner All rights reserved.。版权行不代表穷尽全部权利人。
- 来源：[crates.io tiny-skia-path 0.11.4](https://crates.io/crates/tiny-skia-path/0.11.4)（发行包 SHA-256 `9c9e7fc0…bdc93`，与 Cargo.lock 一致）；[上游固定提交 ce3fe9ba](https://github.com/RazrFalcon/tiny-skia/tree/master/path/tree/ce3fe9bab0659fb928d6c22c03b74e009a8a2b77/path)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#tiny-skia-path@0.11.4` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/tiny-skia-path-0.11.4/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：BSD-3-Clause 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 726. tinystr（Rust crate）— 0.8.5

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io tinystr 0.8.5](https://crates.io/crates/tinystr/0.8.5)（发行包 SHA-256 `abc840c2…9801a`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/utils/tinystr)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#tinystr@0.8.5` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/tinystr-0.8.5/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 727. unicode-ident（Rust crate）— 1.0.27

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：(MIT OR Apache-2.0) AND Unicode-3.0。组件版权声明：Copyright © 1991-2023 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io unicode-ident 1.0.27](https://crates.io/crates/unicode-ident/1.0.27)（发行包 SHA-256 `a2c754d6…46563`，与 Cargo.lock 一致）；[上游固定提交 c1ac3afb](https://github.com/dtolnay/unicode-ident/tree/c1ac3afb721f3cea6527bc2255340a04d0de3ca0)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#unicode-ident@1.0.27` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/unicode-ident-1.0.27/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/unicode-ident-1.0.27/LICENSE-MIT)；[LICENSE-UNICODE](materials/rust/unicode-ident-1.0.27/LICENSE-UNICODE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：(MIT OR Apache-2.0) AND Unicode-3.0 里的许可都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 728. unicode-width（Rust crate）— 0.2.3

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2015 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io unicode-width 0.2.3](https://crates.io/crates/unicode-width/0.2.3)（发行包 SHA-256 `ca718471…ed557`，与 Cargo.lock 一致）；[上游固定提交 f8c8b20d](https://github.com/unicode-rs/unicode-width/tree/f8c8b20d0ef0102dc4c136bcd5a1b39d2aef8a69)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#unicode-width@0.2.3` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[COPYRIGHT](materials/rust/unicode-width-0.2.3/COPYRIGHT)；[LICENSE-APACHE](materials/rust/unicode-width-0.2.3/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/unicode-width-0.2.3/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 729. utf8_iter（Rust crate）— 1.1.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Henri Sivonen。版权行不代表穷尽全部权利人。
- 来源：[crates.io utf8_iter 1.1.0](https://crates.io/crates/utf8_iter/1.1.0)（发行包 SHA-256 `af3bd9d3…3edf0`，与 Cargo.lock 一致）；[上游固定提交 17ac91ec](https://github.com/hsivonen/utf8_iter/tree/17ac91ec5c6e18cf31a38dc1c0a704aebd35bb1f)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#utf8_iter@1.1.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[COPYRIGHT](materials/rust/utf8_iter-1.1.0/COPYRIGHT)；[LICENSE-APACHE](materials/rust/utf8_iter-1.1.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/utf8_iter-1.1.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 730. utf_types（Rust crate）— 1.0.0

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Apache-2.0 OR MIT。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Henri Sivonen。版权行不代表穷尽全部权利人。
- 来源：[crates.io utf_types 1.0.0](https://crates.io/crates/utf_types/1.0.0)（发行包 SHA-256 `3a3b4252…50bb6`，与 Cargo.lock 一致）；[上游固定提交 3e8dc643](https://github.com/hsivonen/utf_types/tree/3e8dc643be477f9f0be8cfa21e519b742649fa80)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#utf_types@1.0.0` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[COPYRIGHT](materials/rust/utf_types-1.0.0/COPYRIGHT)；[LICENSE-APACHE](materials/rust/utf_types-1.0.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust/utf_types-1.0.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 731. wgpu（Rust crate）— 31.0.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2026 The gfx-rs developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io wgpu 31.0.1](https://crates.io/crates/wgpu/31.0.1)（发行包 SHA-256 `317ad732…9b4cf`，与 Cargo.lock 一致）；[上游固定提交 c1581b33](https://github.com/gfx-rs/wgpu/tree/c1581b33f57e9fa48a2fa9dcaa2f7d367abd4951/wgpu)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#wgpu@31.0.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE.APACHE](materials/rust/wgpu-31.0.1/LICENSE.APACHE)；[LICENSE.MIT](materials/rust/wgpu-31.0.1/LICENSE.MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 732. wgpu-core（Rust crate）— 31.0.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2026 The gfx-rs developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io wgpu-core 31.0.1](https://crates.io/crates/wgpu-core/31.0.1)（发行包 SHA-256 `6db6d9be…72827`，与 Cargo.lock 一致）；[上游固定提交 c1581b33](https://github.com/gfx-rs/wgpu/tree/c1581b33f57e9fa48a2fa9dcaa2f7d367abd4951/wgpu-core)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#wgpu-core@31.0.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE.APACHE](materials/rust/wgpu-core-31.0.1/LICENSE.APACHE)；[LICENSE.MIT](materials/rust/wgpu-core-31.0.1/LICENSE.MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 733. wgpu-core-deps-apple（Rust crate）— 31.0.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2026 The gfx-rs developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io wgpu-core-deps-apple 31.0.1](https://crates.io/crates/wgpu-core-deps-apple/31.0.1)（发行包 SHA-256 `a7e39e02…f5b58`，与 Cargo.lock 一致）；[上游固定提交 c1581b33](https://github.com/gfx-rs/wgpu/tree/c1581b33f57e9fa48a2fa9dcaa2f7d367abd4951/wgpu-core/platform-deps/apple)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#wgpu-core-deps-apple@31.0.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE.APACHE](materials/rust/wgpu-core-deps-apple-31.0.1/LICENSE.APACHE)；[LICENSE.MIT](materials/rust/wgpu-core-deps-apple-31.0.1/LICENSE.MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 734. wgpu-core-deps-windows（Rust crate）— 31.0.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2026 The gfx-rs developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io wgpu-core-deps-windows 31.0.1](https://crates.io/crates/wgpu-core-deps-windows/31.0.1)（发行包 SHA-256 `e74fbf15…7a0c9`，与 Cargo.lock 一致）；[上游固定提交 c1581b33](https://github.com/gfx-rs/wgpu/tree/c1581b33f57e9fa48a2fa9dcaa2f7d367abd4951/wgpu-core/platform-deps/windows)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#wgpu-core-deps-windows@31.0.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE.APACHE](materials/rust/wgpu-core-deps-windows-31.0.1/LICENSE.APACHE)；[LICENSE.MIT](materials/rust/wgpu-core-deps-windows-31.0.1/LICENSE.MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 735. wgpu-hal（Rust crate）— 31.0.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2026 The gfx-rs developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io wgpu-hal 31.0.1](https://crates.io/crates/wgpu-hal/31.0.1)（发行包 SHA-256 `97ba5a34…5e2db`，与 Cargo.lock 一致）；[上游固定提交 c1581b33](https://github.com/gfx-rs/wgpu/tree/c1581b33f57e9fa48a2fa9dcaa2f7d367abd4951/wgpu-hal)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#wgpu-hal@31.0.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE.APACHE](materials/rust/wgpu-hal-31.0.1/LICENSE.APACHE)；[LICENSE.MIT](materials/rust/wgpu-hal-31.0.1/LICENSE.MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 736. wgpu-naga-bridge（Rust crate）— 31.0.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2026 The gfx-rs developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io wgpu-naga-bridge 31.0.1](https://crates.io/crates/wgpu-naga-bridge/31.0.1)（发行包 SHA-256 `c4f06350…01229`，与 Cargo.lock 一致）；[上游固定提交 c1581b33](https://github.com/gfx-rs/wgpu/tree/c1581b33f57e9fa48a2fa9dcaa2f7d367abd4951/wgpu-naga-bridge)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#wgpu-naga-bridge@31.0.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE.APACHE](materials/rust/wgpu-naga-bridge-31.0.1/LICENSE.APACHE)；[LICENSE.MIT](materials/rust/wgpu-naga-bridge-31.0.1/LICENSE.MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 737. wgpu-sync（Rust crate）— 31.0.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2026 The gfx-rs developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io wgpu-sync 31.0.1](https://crates.io/crates/wgpu-sync/31.0.1)（发行包 SHA-256 `3d69b34b…20ba8`，与 Cargo.lock 一致）；[上游固定提交 c1581b33](https://github.com/gfx-rs/wgpu/tree/c1581b33f57e9fa48a2fa9dcaa2f7d367abd4951/wgpu-sync)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#wgpu-sync@31.0.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE.APACHE](materials/rust/wgpu-sync-31.0.1/LICENSE.APACHE)；[LICENSE.MIT](materials/rust/wgpu-sync-31.0.1/LICENSE.MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 738. wgpu-types（Rust crate）— 31.0.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2026 The gfx-rs developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io wgpu-types 31.0.1](https://crates.io/crates/wgpu-types/31.0.1)（发行包 SHA-256 `0862eb60…55878`，与 Cargo.lock 一致）；[上游固定提交 c1581b33](https://github.com/gfx-rs/wgpu/tree/c1581b33f57e9fa48a2fa9dcaa2f7d367abd4951/wgpu-types)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#wgpu-types@31.0.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE.APACHE](materials/rust/wgpu-types-31.0.1/LICENSE.APACHE)；[LICENSE.MIT](materials/rust/wgpu-types-31.0.1/LICENSE.MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 739. windows（Rust crate）— 0.62.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows 0.62.2](https://crates.io/crates/windows/0.62.2)（发行包 SHA-256 `527fadee…d8580`，与 Cargo.lock 一致）；[上游固定提交 32c31444](https://github.com/microsoft/windows-rs/tree/32c3144490c016fe496a0aed769bce60987a2e9d/crates/libs/windows)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#windows@0.62.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust/windows-0.62.2/license-apache-2.0)；[license-mit](materials/rust/windows-0.62.2/license-mit)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 740. windows-collections（Rust crate）— 0.3.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows-collections 0.3.2](https://crates.io/crates/windows-collections/0.3.2)（发行包 SHA-256 `23b2d95a…c6610`，与 Cargo.lock 一致）；[上游固定提交 32c31444](https://github.com/microsoft/windows-rs/tree/32c3144490c016fe496a0aed769bce60987a2e9d/crates/libs/collections)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#windows-collections@0.3.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust/windows-collections-0.3.2/license-apache-2.0)；[license-mit](materials/rust/windows-collections-0.3.2/license-mit)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 741. windows-core（Rust crate）— 0.62.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows-core 0.62.2](https://crates.io/crates/windows-core/0.62.2)（发行包 SHA-256 `b8e83a14…e9deb`，与 Cargo.lock 一致）；[上游固定提交 32c31444](https://github.com/microsoft/windows-rs/tree/32c3144490c016fe496a0aed769bce60987a2e9d/crates/libs/core)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#windows-core@0.62.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust/windows-core-0.62.2/license-apache-2.0)；[license-mit](materials/rust/windows-core-0.62.2/license-mit)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 742. windows-future（Rust crate）— 0.3.2

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows-future 0.3.2](https://crates.io/crates/windows-future/0.3.2)（发行包 SHA-256 `e1d6f902…605cb`，与 Cargo.lock 一致）；[上游固定提交 32c31444](https://github.com/microsoft/windows-rs/tree/32c3144490c016fe496a0aed769bce60987a2e9d/crates/libs/future)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#windows-future@0.3.2` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust/windows-future-0.3.2/license-apache-2.0)；[license-mit](materials/rust/windows-future-0.3.2/license-mit)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 743. windows-link（Rust crate）— 0.2.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows-link 0.2.1](https://crates.io/crates/windows-link/0.2.1)（发行包 SHA-256 `f0805222…a4fe5`，与 Cargo.lock 一致）；[上游固定提交 d468916a](https://github.com/microsoft/windows-rs/tree/d468916ac27a36fb8a12bafc1bf5c0ec2fe92238/crates/libs/link)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#windows-link@0.2.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust/windows-link-0.2.1/license-apache-2.0)；[license-mit](materials/rust/windows-link-0.2.1/license-mit)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 744. windows-numerics（Rust crate）— 0.3.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows-numerics 0.3.1](https://crates.io/crates/windows-numerics/0.3.1)（发行包 SHA-256 `6e2e4084…b0f26`，与 Cargo.lock 一致）；[上游固定提交 32c31444](https://github.com/microsoft/windows-rs/tree/32c3144490c016fe496a0aed769bce60987a2e9d/crates/libs/numerics)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#windows-numerics@0.3.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust/windows-numerics-0.3.1/license-apache-2.0)；[license-mit](materials/rust/windows-numerics-0.3.1/license-mit)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 745. windows-result（Rust crate）— 0.4.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows-result 0.4.1](https://crates.io/crates/windows-result/0.4.1)（发行包 SHA-256 `7781fa89…53eb5`，与 Cargo.lock 一致）；[上游固定提交 32c31444](https://github.com/microsoft/windows-rs/tree/32c3144490c016fe496a0aed769bce60987a2e9d/crates/libs/result)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#windows-result@0.4.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust/windows-result-0.4.1/license-apache-2.0)；[license-mit](materials/rust/windows-result-0.4.1/license-mit)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 746. windows-strings（Rust crate）— 0.5.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows-strings 0.5.1](https://crates.io/crates/windows-strings/0.5.1)（发行包 SHA-256 `7837d08f…37091`，与 Cargo.lock 一致）；[上游固定提交 32c31444](https://github.com/microsoft/windows-rs/tree/32c3144490c016fe496a0aed769bce60987a2e9d/crates/libs/strings)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#windows-strings@0.5.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust/windows-strings-0.5.1/license-apache-2.0)；[license-mit](materials/rust/windows-strings-0.5.1/license-mit)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 747. windows-threading（Rust crate）— 0.2.1

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows-threading 0.2.1](https://crates.io/crates/windows-threading/0.2.1)（发行包 SHA-256 `3949bd5b…75b37`，与 Cargo.lock 一致）；[上游固定提交 d468916a](https://github.com/microsoft/windows-rs/tree/d468916ac27a36fb8a12bafc1bf5c0ec2fe92238/crates/libs/threading)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#windows-threading@0.2.1` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust/windows-threading-0.2.1/license-apache-2.0)；[license-mit](materials/rust/windows-threading-0.2.1/license-mit)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 748. writeable（Rust crate）— 0.6.4

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io writeable 0.6.4](https://crates.io/crates/writeable/0.6.4)（发行包 SHA-256 `3ad82d2a…679dc`，与 Cargo.lock 一致）；[上游固定提交 a14f2dad](https://github.com/unicode-org/icu4x/tree/a14f2dad852be26bad277ae704abf27a15cbfed1/utils/writeable)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#writeable@0.6.4` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/writeable-0.6.4/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 749. yoke（Rust crate）— 0.8.4

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io yoke 0.8.4](https://crates.io/crates/yoke/0.8.4)（发行包 SHA-256 `417ef3fc…340b3`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/utils/yoke)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#yoke@0.8.4` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/yoke-0.8.4/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 750. zerocopy（Rust crate）— 0.8.66

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：BSD-2-Clause OR Apache-2.0 OR MIT。组件版权声明：Copyright 2023 The Fuchsia Authors；Copyright 2019 The Fuchsia Authors.。版权行不代表穷尽全部权利人。
- 来源：[crates.io zerocopy 0.8.66](https://crates.io/crates/zerocopy/0.8.66)（发行包 SHA-256 `cba8a86a…ff42a`，与 Cargo.lock 一致）；[上游固定提交 6ad9091b](https://github.com/google/zerocopy/tree/6ad9091bae1e9e2d7007c3c77ee85a3386e688e2/zerocopy)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#zerocopy@0.8.66` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust/zerocopy-0.8.66/LICENSE-APACHE)；[LICENSE-BSD](materials/rust/zerocopy-0.8.66/LICENSE-BSD)；[LICENSE-MIT](materials/rust/zerocopy-0.8.66/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、BSD-2-Clause、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 751. zerofrom（Rust crate）— 0.1.8

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io zerofrom 0.1.8](https://crates.io/crates/zerofrom/0.1.8)（发行包 SHA-256 `0ec05a11…c5272`，与 Cargo.lock 一致）；[上游固定提交 e9575f7e](https://github.com/unicode-org/icu4x/tree/e9575f7e4b5aeddfeeb87ada5d3e715950e8233e/utils/zerofrom)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#zerofrom@0.1.8` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/zerofrom-0.1.8/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 752. zerotrie（Rust crate）— 0.2.5

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io zerotrie 0.2.5](https://crates.io/crates/zerotrie/0.2.5)（发行包 SHA-256 `4ea269c3…95a3f`，与 Cargo.lock 一致）；[上游固定提交 a14f2dad](https://github.com/unicode-org/icu4x/tree/a14f2dad852be26bad277ae704abf27a15cbfed1/utils/zerotrie)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#zerotrie@0.2.5` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/zerotrie-0.2.5/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 753. zerovec（Rust crate）— 0.11.9

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：Unicode-3.0。组件版权声明：Copyright © 2020-2024 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io zerovec 0.11.9](https://crates.io/crates/zerovec/0.11.9)（发行包 SHA-256 `f58a2799…e6a40`，与 Cargo.lock 一致）；[上游固定提交 031d9e89](https://github.com/unicode-org/icu4x/tree/031d9e89f6a3fd26a14491e090729d46094328fd/utils/zerovec)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#zerovec@0.11.9` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust/zerovec-0.11.9/LICENSE)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Unicode-3.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 754. zmij（Rust crate）— 1.0.23

- 范围/位置：B；静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`（合成内核 `twobyte_gpu`，源码 `native/twobyte_engine/`）。2026-12-11 列入；12-10 00:19 起的 Windows 本机日常带这个模块，已发布的安装包都没有，Mac 的包还没做过。
- 许可：MIT。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io zmij 1.0.23](https://crates.io/crates/zmij/1.0.23)（发行包 SHA-256 `29666d0a…cfc1b`，与 Cargo.lock 一致）；[上游固定提交 7b7cc48b](https://github.com/dtolnay/zmij/tree/7b7cc48b58028e8af7be87e94c0c1c8936f1a57c)。版本依据及 SHA 见机器索引 `cargo:native/twobyte_engine/Cargo.lock#zmij@1.0.23` 和 [native-engine-crates.json](native-engine-crates.json)。
- 完整原文及现有材料：[LICENSE-MIT](materials/rust/zmij-1.0.23/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进 Python 扩展模块 `twobyte_gpu`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 755. Rust 标准库（core、alloc、std、panic_unwind 及其依赖）— 1.100.0

- 范围/位置：B；rustc 静态链接进 `native/twobyte_gpu.cp310-win_amd64.pyd`、`native/twobyte_gpu.cpython-310-darwin.so`。2026-12-11 列入。
- 许可：Apache-2.0 OR MIT；个别文件与构建标准库用到的第三方 crate 另有许可，逐项列在 COPYRIGHT-library.html。组件版权声明：The Rust Project Developers（见 https://thanks.rust-lang.org）。
- 来源：工具链 rustc 1.100.0（提交 `0ef1bc386`）随附的 `share/doc/rust/COPYRIGHT-library.html`；已构建模块里记录的 rustc 提交：0ef1bc386。[上游固定提交](https://github.com/rust-lang/rust/tree/0ef1bc386059596dada8fb65b50425aab2ea637a/library)。
- 完整原文及现有材料：[COPYRIGHT-library.html](materials/rust/rust-std-1.100.0/COPYRIGHT-library.html)（含各许可全文）
- 用途/集成：rustc 把标准库静态链接进模块。修改/补丁：无。
- 源码与配套义务：Apache-2.0 / MIT 可任选其一，都不要求提供源码；随附这份版权与许可声明即可。
- 证据/兼容性：有初步证据；自有GPL已采用；Apache-2.0 / MIT 与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：这份声明覆盖整个标准库的构建依赖，没有按目标平台再筛。

<!-- native-engine-crates:end -->

<!-- subtitle-search-crates:start -->

以下第 756–798 条由 `scripts/collect_subtitle_search_licenses.py` 生成，不要手改：字幕查找引擎 `subsearch`（「智能查找」用）静态链接的 43 个 Rust crate（Windows 版 43 个、Mac 版 39 个）。它也静态链接 Rust 标准库 1.100.0，和合成内核用同一个工具链，许可声明见 [COPYRIGHT-library.html](materials/rust/rust-std-1.100.0/COPYRIGHT-library.html)；Windows 版还静态链接 Visual C++ 运行库（系统库）。程序里的拼音、繁简和常见词数据的来源见 THIRD_PARTY_NOTICES.md。

## 756. aho-corasick（字幕查找引擎的 Rust crate）— 1.1.5

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：Unlicense OR MIT。组件版权声明：Copyright (c) 2015 Andrew Gallant。版权行不代表穷尽全部权利人。
- 来源：[crates.io aho-corasick 1.1.5](https://crates.io/crates/aho-corasick/1.1.5)（发行包 SHA-256 `c982642f…d12ba`，与 Cargo.lock 一致）；[上游固定提交 5178060c](https://github.com/BurntSushi/aho-corasick/tree/5178060ce73d91938f8582d0360e3be031380440)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#aho-corasick@1.1.5` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[COPYING](materials/rust-subtitle-search/aho-corasick-1.1.5/COPYING)；[LICENSE-MIT](materials/rust-subtitle-search/aho-corasick-1.1.5/LICENSE-MIT)；[UNLICENSE](materials/rust-subtitle-search/aho-corasick-1.1.5/UNLICENSE)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT、Unlicense 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 757. allocator-api2（字幕查找引擎的 Rust crate）— 0.2.22

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Zakarum。版权行不代表穷尽全部权利人。
- 来源：[crates.io allocator-api2 0.2.22](https://crates.io/crates/allocator-api2/0.2.22)（发行包 SHA-256 `57b212da…5a014`，与 Cargo.lock 一致）；[上游固定提交 e5f95eb0](https://github.com/zakarumych/allocator-api2/tree/e5f95eb0f8ec7569c816d01bd9a4bb1415fb995e)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#allocator-api2@0.2.22` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/allocator-api2-0.2.22/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/allocator-api2-0.2.22/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 758. anstream（字幕查找引擎的 Rust crate）— 1.0.1

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Individual contributors。版权行不代表穷尽全部权利人。
- 来源：[crates.io anstream 1.0.1](https://crates.io/crates/anstream/1.0.1)（发行包 SHA-256 `85c097ce…188eb`，与 Cargo.lock 一致）；[上游固定提交 88429fc3](https://github.com/rust-cli/anstyle/tree/88429fc3375ea2fa02eefbb4951dd3d6eb92c319/crates/anstream)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#anstream@1.0.1` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/anstream-1.0.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/anstream-1.0.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 759. anstyle（字幕查找引擎的 Rust crate）— 1.0.15

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Individual contributors。版权行不代表穷尽全部权利人。
- 来源：[crates.io anstyle 1.0.15](https://crates.io/crates/anstyle/1.0.15)（发行包 SHA-256 `6c7a9e34…eb3d7`，与 Cargo.lock 一致）；[上游固定提交 88429fc3](https://github.com/rust-cli/anstyle/tree/88429fc3375ea2fa02eefbb4951dd3d6eb92c319/crates/anstyle)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#anstyle@1.0.15` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/anstyle-1.0.15/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/anstyle-1.0.15/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 760. anstyle-parse（字幕查找引擎的 Rust crate）— 1.0.1

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Individual contributors。版权行不代表穷尽全部权利人。
- 来源：[crates.io anstyle-parse 1.0.1](https://crates.io/crates/anstyle-parse/1.0.1)（发行包 SHA-256 `a0571a23…d0dc1`，与 Cargo.lock 一致）；[上游固定提交 88429fc3](https://github.com/rust-cli/anstyle/tree/88429fc3375ea2fa02eefbb4951dd3d6eb92c319/crates/anstyle-parse)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#anstyle-parse@1.0.1` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/anstyle-parse-1.0.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/anstyle-parse-1.0.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 761. anstyle-query（字幕查找引擎的 Rust crate）— 1.1.6

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Individual contributors。版权行不代表穷尽全部权利人。
- 来源：[crates.io anstyle-query 1.1.6](https://crates.io/crates/anstyle-query/1.1.6)（发行包 SHA-256 `76a5cf9d…caa7f`，与 Cargo.lock 一致）；[上游固定提交 88429fc3](https://github.com/rust-cli/anstyle/tree/88429fc3375ea2fa02eefbb4951dd3d6eb92c319/crates/anstyle-query)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#anstyle-query@1.1.6` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/anstyle-query-1.1.6/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/anstyle-query-1.1.6/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 762. anstyle-wincon（字幕查找引擎的 Rust crate）— 3.0.12

- 范围/位置：B；静态链接进 `native/subsearch.exe`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Individual contributors。版权行不代表穷尽全部权利人。
- 来源：[crates.io anstyle-wincon 3.0.12](https://crates.io/crates/anstyle-wincon/3.0.12)（发行包 SHA-256 `2c2d00c1…34221`，与 Cargo.lock 一致）；[上游固定提交 88429fc3](https://github.com/rust-cli/anstyle/tree/88429fc3375ea2fa02eefbb4951dd3d6eb92c319/crates/anstyle-wincon)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#anstyle-wincon@3.0.12` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/anstyle-wincon-3.0.12/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/anstyle-wincon-3.0.12/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 763. bit-set（字幕查找引擎的 Rust crate）— 0.8.0

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2023 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io bit-set 0.8.0](https://crates.io/crates/bit-set/0.8.0)（发行包 SHA-256 `08807e08…231a3`，与 Cargo.lock 一致）；[上游固定提交 2b8861d2](https://github.com/contain-rs/bit-set/tree/2b8861d23b53d63d326d2694ddabde6e7b19fbd0)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#bit-set@0.8.0` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/bit-set-0.8.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/bit-set-0.8.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 764. bit-vec（字幕查找引擎的 Rust crate）— 0.8.0

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2023 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io bit-vec 0.8.0](https://crates.io/crates/bit-vec/0.8.0)（发行包 SHA-256 `5e764a1d…eaaf7`，与 Cargo.lock 一致）；[上游固定提交 16d8d5ed](https://github.com/contain-rs/bit-vec/tree/16d8d5ed27e9d379ae5d531ffcf7535cd02ef8f3)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#bit-vec@0.8.0` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/bit-vec-0.8.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/bit-vec-0.8.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 765. clap（字幕查找引擎的 Rust crate）— 4.6.10

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Individual contributors。版权行不代表穷尽全部权利人。
- 来源：[crates.io clap 4.6.10](https://crates.io/crates/clap/4.6.10)（发行包 SHA-256 `50066ca9…b04b3`，与 Cargo.lock 一致）；[上游固定提交 54fac10c](https://github.com/clap-rs/clap/tree/54fac10c7b2287eed9eff478105f86dc69aaf0a4)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#clap@4.6.10` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/clap-4.6.10/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/clap-4.6.10/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 766. clap_builder（字幕查找引擎的 Rust crate）— 4.6.10

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Individual contributors。版权行不代表穷尽全部权利人。
- 来源：[crates.io clap_builder 4.6.10](https://crates.io/crates/clap_builder/4.6.10)（发行包 SHA-256 `a0ed97c9…33590`，与 Cargo.lock 一致）；[上游固定提交 54fac10c](https://github.com/clap-rs/clap/tree/54fac10c7b2287eed9eff478105f86dc69aaf0a4/clap_builder)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#clap_builder@4.6.10` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/clap_builder-4.6.10/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/clap_builder-4.6.10/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 767. clap_lex（字幕查找引擎的 Rust crate）— 1.1.2

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Individual contributors。版权行不代表穷尽全部权利人。
- 来源：[crates.io clap_lex 1.1.2](https://crates.io/crates/clap_lex/1.1.2)（发行包 SHA-256 `e0921b38…62a79`，与 Cargo.lock 一致）；[上游固定提交 db86ef6e](https://github.com/clap-rs/clap/tree/db86ef6eccb2ed5ae16d3035982907692ecb10ef/clap_lex)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#clap_lex@1.1.2` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/clap_lex-1.1.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/clap_lex-1.1.2/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 768. colorchoice（字幕查找引擎的 Rust crate）— 1.0.6

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Individual contributors。版权行不代表穷尽全部权利人。
- 来源：[crates.io colorchoice 1.0.6](https://crates.io/crates/colorchoice/1.0.6)（发行包 SHA-256 `8f7f1195…4368e`，与 Cargo.lock 一致）；[上游固定提交 88429fc3](https://github.com/rust-cli/anstyle/tree/88429fc3375ea2fa02eefbb4951dd3d6eb92c319/crates/colorchoice)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#colorchoice@1.0.6` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/colorchoice-1.0.6/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/colorchoice-1.0.6/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 769. crossbeam-deque（字幕查找引擎的 Rust crate）— 0.8.8

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2019 The Crossbeam Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io crossbeam-deque 0.8.8](https://crates.io/crates/crossbeam-deque/0.8.8)（发行包 SHA-256 `622f3fc7…9711a`，与 Cargo.lock 一致）；[上游固定提交 2920c984](https://github.com/crossbeam-rs/crossbeam/tree/2920c984290229ab4e0ca0452ef09e48a82063f3/crossbeam-deque)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#crossbeam-deque@0.8.8` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/crossbeam-deque-0.8.8/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/crossbeam-deque-0.8.8/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 770. crossbeam-epoch（字幕查找引擎的 Rust crate）— 0.9.21

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2019 The Crossbeam Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io crossbeam-epoch 0.9.21](https://crates.io/crates/crossbeam-epoch/0.9.21)（发行包 SHA-256 `dc749806…86d9d`，与 Cargo.lock 一致）；[上游固定提交 2920c984](https://github.com/crossbeam-rs/crossbeam/tree/2920c984290229ab4e0ca0452ef09e48a82063f3/crossbeam-epoch)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#crossbeam-epoch@0.9.21` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/crossbeam-epoch-0.9.21/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/crossbeam-epoch-0.9.21/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 771. crossbeam-utils（字幕查找引擎的 Rust crate）— 0.8.23

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2019 The Crossbeam Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io crossbeam-utils 0.8.23](https://crates.io/crates/crossbeam-utils/0.8.23)（发行包 SHA-256 `a31eee39…08ac6`，与 Cargo.lock 一致）；[上游固定提交 2920c984](https://github.com/crossbeam-rs/crossbeam/tree/2920c984290229ab4e0ca0452ef09e48a82063f3/crossbeam-utils)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#crossbeam-utils@0.8.23` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/crossbeam-utils-0.8.23/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/crossbeam-utils-0.8.23/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 772. either（字幕查找引擎的 Rust crate）— 1.19.0

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2015。版权行不代表穷尽全部权利人。
- 来源：[crates.io either 1.19.0](https://crates.io/crates/either/1.19.0)（发行包 SHA-256 `0e9c71c2…058be`，与 Cargo.lock 一致）；[上游固定提交 1e4326df](https://github.com/rayon-rs/either/tree/1e4326df5972eb4a0ced66cb3b67fa0c5aca8493)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#either@1.19.0` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/either-1.19.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/either-1.19.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 773. equivalent（字幕查找引擎的 Rust crate）— 1.0.3

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2016--2023。版权行不代表穷尽全部权利人。
- 来源：[crates.io equivalent 1.0.3](https://crates.io/crates/equivalent/1.0.3)（发行包 SHA-256 `00d174d5…bd826`，与 Cargo.lock 一致）；[上游固定提交 4ee88130](https://github.com/indexmap-rs/equivalent/tree/4ee88130bd4ab3229e785533da2af641be22deac)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#equivalent@1.0.3` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/equivalent-1.0.3/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/equivalent-1.0.3/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 774. fancy-regex（字幕查找引擎的 Rust crate）— 0.16.2

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT。组件版权声明：Copyright 2015 The Fancy Regex Authors.。版权行不代表穷尽全部权利人。
- 来源：[crates.io fancy-regex 0.16.2](https://crates.io/crates/fancy-regex/0.16.2)（发行包 SHA-256 `998b0565…0c46f`，与 Cargo.lock 一致）；[上游固定提交 68d300b2](https://github.com/fancy-regex/fancy-regex/tree/68d300b2853cfb390a99020719114c22254878e5)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#fancy-regex@0.16.2` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust-subtitle-search/fancy-regex-0.16.2/LICENSE)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 775. foldhash（字幕查找引擎的 Rust crate）— 0.2.0

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：Zlib。组件版权声明：Copyright (c) 2024 Orson Peters。版权行不代表穷尽全部权利人。
- 来源：[crates.io foldhash 0.2.0](https://crates.io/crates/foldhash/0.2.0)（发行包 SHA-256 `77ce24cb…56fdb`，与 Cargo.lock 一致）；[上游固定提交 8f878c63](https://github.com/orlp/foldhash/tree/8f878c636fda9c9e93384824ea45e06d03f009f5)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#foldhash@0.2.0` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust-subtitle-search/foldhash-0.2.0/LICENSE)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Zlib 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 776. hashbrown（字幕查找引擎的 Rust crate）— 0.16.1

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2016 Amanieu d'Antras。版权行不代表穷尽全部权利人。
- 来源：[crates.io hashbrown 0.16.1](https://crates.io/crates/hashbrown/0.16.1)（发行包 SHA-256 `841d1cc9…d9100`，与 Cargo.lock 一致）；[上游固定提交 1876e4f0](https://github.com/rust-lang/hashbrown/tree/1876e4f02708b93903d55ef598f68e82a826518f)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#hashbrown@0.16.1` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/hashbrown-0.16.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/hashbrown-0.16.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 777. hashbrown（字幕查找引擎的 Rust crate）— 0.17.2

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2016 Amanieu d'Antras。版权行不代表穷尽全部权利人。
- 来源：[crates.io hashbrown 0.17.2](https://crates.io/crates/hashbrown/0.17.2)（发行包 SHA-256 `735eaa21…921bc`，与 Cargo.lock 一致）；[上游固定提交 83846431](https://github.com/rust-lang/hashbrown/tree/838464314d0fac9e797c9dc1da99e5a4c07c54ae)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#hashbrown@0.17.2` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/hashbrown-0.17.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/hashbrown-0.17.2/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 778. indexmap（字幕查找引擎的 Rust crate）— 2.15.0

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2016--2017。版权行不代表穷尽全部权利人。
- 来源：[crates.io indexmap 2.15.0](https://crates.io/crates/indexmap/2.15.0)（发行包 SHA-256 `79f7d9f3…14b78`，与 Cargo.lock 一致）；[上游固定提交 ddc93906](https://github.com/indexmap-rs/indexmap/tree/ddc939061a3edc33f5e4d55645b0385631e81dcd)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#indexmap@2.15.0` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/indexmap-2.15.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/indexmap-2.15.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 779. is_terminal_polyfill（字幕查找引擎的 Rust crate）— 1.70.2

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Individual contributors。版权行不代表穷尽全部权利人。
- 来源：[crates.io is_terminal_polyfill 1.70.2](https://crates.io/crates/is_terminal_polyfill/1.70.2)（发行包 SHA-256 `a6cb138b…35695`，与 Cargo.lock 一致）；[上游固定提交 9ed4c24e](https://github.com/polyfill-rs/is_terminal_polyfill/tree/9ed4c24ea4e9202cb38a6564368252ed35197a08)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#is_terminal_polyfill@1.70.2` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/is_terminal_polyfill-1.70.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/is_terminal_polyfill-1.70.2/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 780. itoa（字幕查找引擎的 Rust crate）— 1.0.19

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io itoa 1.0.19](https://crates.io/crates/itoa/1.0.19)（发行包 SHA-256 `3bd1574e…284d4`，与 Cargo.lock 一致）；[上游固定提交 9339ca99](https://github.com/dtolnay/itoa/tree/9339ca99a43c550b5ee36e2afe524d1c90413461)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#itoa@1.0.19` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/itoa-1.0.19/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/itoa-1.0.19/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 781. memchr（字幕查找引擎的 Rust crate）— 2.8.4

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：Unlicense OR MIT。组件版权声明：Copyright (c) 2015 Andrew Gallant。版权行不代表穷尽全部权利人。
- 来源：[crates.io memchr 2.8.4](https://crates.io/crates/memchr/2.8.4)（发行包 SHA-256 `4566d79b…6eb36`，与 Cargo.lock 一致）；[上游固定提交 9a179612](https://github.com/BurntSushi/memchr/tree/9a179612d1a534ccd33546b9b21b44cc4ab3dfa6)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#memchr@2.8.4` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[COPYING](materials/rust-subtitle-search/memchr-2.8.4/COPYING)；[LICENSE-MIT](materials/rust-subtitle-search/memchr-2.8.4/LICENSE-MIT)；[UNLICENSE](materials/rust-subtitle-search/memchr-2.8.4/UNLICENSE)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT、Unlicense 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 782. once_cell_polyfill（字幕查找引擎的 Rust crate）— 1.70.2

- 范围/位置：B；静态链接进 `native/subsearch.exe`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Individual contributors。版权行不代表穷尽全部权利人。
- 来源：[crates.io once_cell_polyfill 1.70.2](https://crates.io/crates/once_cell_polyfill/1.70.2)（发行包 SHA-256 `384b8ab6…1b4fe`，与 Cargo.lock 一致）；[上游固定提交 a97fc91d](https://github.com/polyfill-rs/once_cell_polyfill/tree/a97fc91d318cd1142d158e7a7ea251b989280aaf)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#once_cell_polyfill@1.70.2` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/once_cell_polyfill-1.70.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/once_cell_polyfill-1.70.2/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 783. rayon（字幕查找引擎的 Rust crate）— 1.12.0

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2010 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io rayon 1.12.0](https://crates.io/crates/rayon/1.12.0)（发行包 SHA-256 `fb39b166…0926d`，与 Cargo.lock 一致）；[上游固定提交 c9ced185](https://github.com/rayon-rs/rayon/tree/c9ced185ae3508246a9eb70c8407a1199bb1b77f)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#rayon@1.12.0` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/rayon-1.12.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/rayon-1.12.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 784. rayon-core（字幕查找引擎的 Rust crate）— 1.13.0

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2010 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io rayon-core 1.13.0](https://crates.io/crates/rayon-core/1.13.0)（发行包 SHA-256 `22e18b0f…8ab91`，与 Cargo.lock 一致）；[上游固定提交 7af20d76](https://github.com/rayon-rs/rayon/tree/7af20d7692d5decbcb4adcaa079cd607e3e50814/rayon-core)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#rayon-core@1.13.0` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/rayon-core-1.13.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/rayon-core-1.13.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 785. regex（字幕查找引擎的 Rust crate）— 1.13.2

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2014 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io regex 1.13.2](https://crates.io/crates/regex/1.13.2)（发行包 SHA-256 `9807af0e…50857`，与 Cargo.lock 一致）；[上游固定提交 4226f214](https://github.com/rust-lang/regex/tree/4226f214c56e584304520adb9080bcc4c792390e)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#regex@1.13.2` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/regex-1.13.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/regex-1.13.2/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 786. regex-automata（字幕查找引擎的 Rust crate）— 0.4.19

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2014 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io regex-automata 0.4.19](https://crates.io/crates/regex-automata/0.4.19)（发行包 SHA-256 `41d60ef0…41158`，与 Cargo.lock 一致）；[上游固定提交 4226f214](https://github.com/rust-lang/regex/tree/4226f214c56e584304520adb9080bcc4c792390e/regex-automata)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#regex-automata@0.4.19` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/regex-automata-0.4.19/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/regex-automata-0.4.19/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 787. regex-syntax（字幕查找引擎的 Rust crate）— 0.8.12

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2014 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io regex-syntax 0.8.12](https://crates.io/crates/regex-syntax/0.8.12)（发行包 SHA-256 `d902046e…5f4f6`，与 Cargo.lock 一致）；[上游固定提交 4226f214](https://github.com/rust-lang/regex/tree/4226f214c56e584304520adb9080bcc4c792390e/regex-syntax)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#regex-syntax@0.8.12` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/regex-syntax-0.8.12/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/regex-syntax-0.8.12/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 788. serde（字幕查找引擎的 Rust crate）— 1.0.230

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Erick Tryzelaar、David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io serde 1.0.230](https://crates.io/crates/serde/1.0.230)（发行包 SHA-256 `8437a8b4…4f7a9`，与 Cargo.lock 一致）；[上游固定提交 0233d417](https://github.com/serde-rs/serde/tree/0233d417233589e5429d6235cacdb93d738d543a/serde)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#serde@1.0.230` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/serde-1.0.230/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/serde-1.0.230/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 789. serde_core（字幕查找引擎的 Rust crate）— 1.0.230

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Erick Tryzelaar、David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io serde_core 1.0.230](https://crates.io/crates/serde_core/1.0.230)（发行包 SHA-256 `10d1b8f4…d9d28`，与 Cargo.lock 一致）；[上游固定提交 0233d417](https://github.com/serde-rs/serde/tree/0233d417233589e5429d6235cacdb93d738d543a/serde_core)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#serde_core@1.0.230` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/serde_core-1.0.230/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/serde_core-1.0.230/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 790. serde_json（字幕查找引擎的 Rust crate）— 1.0.157

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行，Cargo.toml 也没写作者。版权行不代表穷尽全部权利人。
- 来源：[crates.io serde_json 1.0.157](https://crates.io/crates/serde_json/1.0.157)（发行包 SHA-256 `debc07d7…eb9cc`，与 Cargo.lock 一致）；[上游固定提交 fb0e0849](https://github.com/serde-rs/json/tree/fb0e0849a5f39efdf2847519d762fd130ec9f290)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#serde_json@1.0.157` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/serde_json-1.0.157/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/serde_json-1.0.157/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 791. strsim（字幕查找引擎的 Rust crate）— 0.11.1

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT。组件版权声明：Copyright (c) 2015 Danny Guo；Copyright (c) 2016 Titus Wormer <tituswormer@gmail.com>；Copyright (c) 2018 Akash Kurdekar。版权行不代表穷尽全部权利人。
- 来源：[crates.io strsim 0.11.1](https://crates.io/crates/strsim/0.11.1)（发行包 SHA-256 `7da8b573…5fb4f`，与 Cargo.lock 一致）；[上游固定提交 76c5a900](https://github.com/rapidfuzz/strsim-rs/tree/76c5a900e6e12cfc605eee5ab6e36300384c8682)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#strsim@0.11.1` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust-subtitle-search/strsim-0.11.1/LICENSE)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 792. tinyvec（字幕查找引擎的 Rust crate）— 1.13.3

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：Zlib OR Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2019 Daniel "Lokathor" Gee.。版权行不代表穷尽全部权利人。
- 来源：[crates.io tinyvec 1.13.3](https://crates.io/crates/tinyvec/1.13.3)（发行包 SHA-256 `fd3ca314…9f0ee`，与 Cargo.lock 一致）；[上游固定提交 e343bbbb](https://github.com/Lokathor/tinyvec/tree/e343bbbb5a6594c9d57de718e6f232e6c0115dcb)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#tinyvec@1.13.3` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE.md](materials/rust-subtitle-search/tinyvec-1.13.3/LICENSE-APACHE.md)；[LICENSE-MIT.md](materials/rust-subtitle-search/tinyvec-1.13.3/LICENSE-MIT.md)；[LICENSE-ZLIB.md](materials/rust-subtitle-search/tinyvec-1.13.3/LICENSE-ZLIB.md)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT、Zlib 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 793. unicode-normalization（字幕查找引擎的 Rust crate）— 0.1.26

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：(MIT OR Apache-2.0) AND Unicode-3.0。组件版权声明：Copyright (c) 2015 The Rust Project Developers；Copyright © 1991-2023 Unicode, Inc.。版权行不代表穷尽全部权利人。
- 来源：[crates.io unicode-normalization 0.1.26](https://crates.io/crates/unicode-normalization/0.1.26)（发行包 SHA-256 `75cd3fb0…8a85d`，与 Cargo.lock 一致）；[上游固定提交 16c9597b](https://github.com/unicode-rs/unicode-normalization/tree/16c9597b73ec5b6b8ed55f4249a5ac854892544c)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#unicode-normalization@0.1.26` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[COPYRIGHT](materials/rust-subtitle-search/unicode-normalization-0.1.26/COPYRIGHT)；[LICENSE-APACHE](materials/rust-subtitle-search/unicode-normalization-0.1.26/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/unicode-normalization-0.1.26/LICENSE-MIT)；[LICENSE-UNICODE](materials/rust-subtitle-search/unicode-normalization-0.1.26/LICENSE-UNICODE)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：(MIT OR Apache-2.0) AND Unicode-3.0 里的许可都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 794. utf8parse（字幕查找引擎的 Rust crate）— 0.2.2

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2016 Joe Wilm。版权行不代表穷尽全部权利人。
- 来源：[crates.io utf8parse 0.2.2](https://crates.io/crates/utf8parse/0.2.2)（发行包 SHA-256 `06abde36…10821`，与 Cargo.lock 一致）；[上游固定提交 ebc4a4d7](https://github.com/alacritty/vte/tree/ebc4a4d7259678a8626f5c269ea9348dfc3e79b2/utf8parse)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#utf8parse@0.2.2` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-subtitle-search/utf8parse-0.2.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-subtitle-search/utf8parse-0.2.2/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 795. windows-link（字幕查找引擎的 Rust crate）— 0.101.0

- 范围/位置：B；静态链接进 `native/subsearch.exe`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows-link 0.101.0](https://crates.io/crates/windows-link/0.101.0)（发行包 SHA-256 `f4e57b2a…7bce4`，与 Cargo.lock 一致）；[上游固定提交 ac9f713f](https://github.com/microsoft/windows-rs/tree/ac9f713f12ba61f08ad93636c7b5d602988b8320/crates/libs/link)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#windows-link@0.101.0` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust-subtitle-search/windows-link-0.101.0/license-apache-2.0)；[license-mit](materials/rust-subtitle-search/windows-link-0.101.0/license-mit)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 796. windows-sys（字幕查找引擎的 Rust crate）— 0.101.0

- 范围/位置：B；静态链接进 `native/subsearch.exe`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows-sys 0.101.0](https://crates.io/crates/windows-sys/0.101.0)（发行包 SHA-256 `eed2df9f…2012c`，与 Cargo.lock 一致）；[上游固定提交 ac9f713f](https://github.com/microsoft/windows-rs/tree/ac9f713f12ba61f08ad93636c7b5d602988b8320/crates/libs/sys)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#windows-sys@0.101.0` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust-subtitle-search/windows-sys-0.101.0/license-apache-2.0)；[license-mit](materials/rust-subtitle-search/windows-sys-0.101.0/license-mit)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 797. xxhash-rust（字幕查找引擎的 Rust crate）— 0.8.21

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：BSL-1.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Douman。版权行不代表穷尽全部权利人。
- 来源：[crates.io xxhash-rust 0.8.21](https://crates.io/crates/xxhash-rust/0.8.21)（发行包 SHA-256 `40de123d…8fad5`，与 Cargo.lock 一致）；[上游固定提交 950096ce](https://github.com/DoumanAsh/xxhash-rust/tree/950096ce3743fee395c81190df71e2af758b2ec5)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#xxhash-rust@0.8.21` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust-subtitle-search/xxhash-rust-0.8.21/LICENSE)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：BSL-1.0 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 798. zmij（字幕查找引擎的 Rust crate）— 1.0.23

- 范围/位置：B；静态链接进 `native/subsearch.exe`、`native/subsearch`（字幕查找引擎 `subsearch`，源码 `native/subtitle_search/`）。2026-12-27 列入。
- 许可：MIT。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io zmij 1.0.23](https://crates.io/crates/zmij/1.0.23)（发行包 SHA-256 `29666d0a…cfc1b`，与 Cargo.lock 一致）；[上游固定提交 7b7cc48b](https://github.com/dtolnay/zmij/tree/7b7cc48b58028e8af7be87e94c0c1c8936f1a57c)。版本依据及 SHA 见机器索引 `cargo:native/subtitle_search/Cargo.lock#zmij@1.0.23` 和 [subtitle-search-crates.json](subtitle-search-crates.json)。
- 完整原文及现有材料：[LICENSE-MIT](materials/rust-subtitle-search/zmij-1.0.23/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序 `subsearch`。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

<!-- subtitle-search-crates:end -->

<!-- studio-core-crates:start -->

以下第 799–828 条由 `scripts/collect_studio_core_licenses.py` 生成，不要手改：2.0 的工程核心和导出程序静态链接的 30 个 Rust crate（`twobyte-document.exe` 30 个、`twobyte-render-worker.exe` 14 个）。它们也静态链接 Rust 标准库 1.100.0，和合成内核用同一个工具链，许可声明见 [COPYRIGHT-library.html](materials/rust/rust-std-1.100.0/COPYRIGHT-library.html)；同时静态链接 Visual C++ 运行库（系统库）。

## 799. anyhow（工程核心和导出程序的 Rust crate）— 1.0.105

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io anyhow 1.0.105](https://crates.io/crates/anyhow/1.0.105)（发行包 SHA-256 `2cb931c1…fd902`，与 Cargo.lock 一致）；[上游固定提交 c89c9b82](https://github.com/dtolnay/anyhow/tree/c89c9b82b155f701a20eb4a9d3609ad09df5a62f)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#anyhow@1.0.105` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/anyhow-1.0.105/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/anyhow-1.0.105/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 800. blake2（工程核心和导出程序的 Rust crate）— 0.11.0

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2017-2026 The RustCrypto Project Developers；Copyright (c) 2017 Artyom Pavlov；Copyright (c) 2015-2016 The blake2-rfc Developers, Cesar Barros。版权行不代表穷尽全部权利人。
- 来源：[crates.io blake2 0.11.0](https://crates.io/crates/blake2/0.11.0)（发行包 SHA-256 `5b5d4d88…79f6f`，与 Cargo.lock 一致）；[上游固定提交 fa308408](https://github.com/RustCrypto/hashes/tree/fa3084083d946ac12436567d5a59c0935d5db1fa/blake2)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#blake2@0.11.0` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/blake2-0.11.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/blake2-0.11.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 801. block-buffer（工程核心和导出程序的 Rust crate）— 0.10.4

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2018-2019 The RustCrypto Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io block-buffer 0.10.4](https://crates.io/crates/block-buffer/0.10.4)（发行包 SHA-256 `3078c762…03a71`，与 Cargo.lock 一致）；[上游固定提交 6d35952d](https://github.com/RustCrypto/utils/tree/6d35952d3d3b124bc1049ad6fb406b42b1ce4bfe/block-buffer)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#block-buffer@0.10.4` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/block-buffer-0.10.4/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/block-buffer-0.10.4/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 802. block-buffer（工程核心和导出程序的 Rust crate）— 0.12.1

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2018-2025 The RustCrypto Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io block-buffer 0.12.1](https://crates.io/crates/block-buffer/0.12.1)（发行包 SHA-256 `d2f6c7db…660aa`，与 Cargo.lock 一致）；[上游固定提交 cbd0963c](https://github.com/RustCrypto/utils/tree/cbd0963c685df025c42bed31f78c50d1bada3805/block-buffer)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#block-buffer@0.12.1` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/block-buffer-0.12.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/block-buffer-0.12.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 803. cfg-if（工程核心和导出程序的 Rust crate）— 1.0.5

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2014 Alex Crichton。版权行不代表穷尽全部权利人。
- 来源：[crates.io cfg-if 1.0.5](https://crates.io/crates/cfg-if/1.0.5)（发行包 SHA-256 `4e764817…14600`，与 Cargo.lock 一致）；[上游固定提交 8b0a2b0f](https://github.com/rust-lang/cfg-if/tree/8b0a2b0fc1fa3b3741b9e72895f390cf499fe36f)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#cfg-if@1.0.5` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/cfg-if-1.0.5/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/cfg-if-1.0.5/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 804. cmov（工程核心和导出程序的 Rust crate）— 0.5.4

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2022-2026 The RustCrypto Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io cmov 0.5.4](https://crates.io/crates/cmov/0.5.4)（发行包 SHA-256 `0c9ea0ac…6027a`，与 Cargo.lock 一致）；[上游固定提交 5c7e4f9b](https://github.com/RustCrypto/utils/tree/5c7e4f9bb31af81bf766360e836b6d633b84dbff/cmov)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#cmov@0.5.4` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/cmov-0.5.4/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/cmov-0.5.4/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 805. cpufeatures（工程核心和导出程序的 Rust crate）— 0.2.17

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2020-2025 The RustCrypto Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io cpufeatures 0.2.17](https://crates.io/crates/cpufeatures/0.2.17)（发行包 SHA-256 `59ed5838…b0280`，与 Cargo.lock 一致）；[上游固定提交 9d92d5e9](https://github.com/RustCrypto/utils/tree/9d92d5e95ab4c07c5d8bfd024bf2a17e96d20feb/cpufeatures)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#cpufeatures@0.2.17` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/cpufeatures-0.2.17/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/cpufeatures-0.2.17/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 806. crypto-common（工程核心和导出程序的 Rust crate）— 0.1.7

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2021 RustCrypto Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io crypto-common 0.1.7](https://crates.io/crates/crypto-common/0.1.7)（发行包 SHA-256 `78c82920…6d60a`，与 Cargo.lock 一致）；[上游固定提交 66a997cc](https://github.com/RustCrypto/traits/tree/66a997ccf5776ce873da5a48e2885a9908e940f6/crypto-common)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#crypto-common@0.1.7` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/crypto-common-0.1.7/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/crypto-common-0.1.7/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 807. crypto-common（工程核心和导出程序的 Rust crate）— 0.2.2

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2021-2026 RustCrypto Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io crypto-common 0.2.2](https://crates.io/crates/crypto-common/0.2.2)（发行包 SHA-256 `ce6e4c96…f1453`，与 Cargo.lock 一致）；[上游固定提交 93dee26c](https://github.com/RustCrypto/traits/tree/93dee26c6bde3741a197f1c5f6b7baac277705f3/crypto-common)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#crypto-common@0.2.2` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/crypto-common-0.2.2/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/crypto-common-0.2.2/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 808. ctutils（工程核心和导出程序的 Rust crate）— 0.4.8

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：Apache-2.0 OR MIT。组件版权声明：Copyright (c) 2025-2026 The RustCrypto Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io ctutils 0.4.8](https://crates.io/crates/ctutils/0.4.8)（发行包 SHA-256 `261af4dc…e474f`，与 Cargo.lock 一致）；[上游固定提交 ddefdcac](https://github.com/RustCrypto/utils/tree/ddefdcacb3414980b5105a967a1413eaaf385541/ctutils)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#ctutils@0.4.8` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/ctutils-0.4.8/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/ctutils-0.4.8/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 809. digest（工程核心和导出程序的 Rust crate）— 0.10.7

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2017 Artyom Pavlov。版权行不代表穷尽全部权利人。
- 来源：[crates.io digest 0.10.7](https://crates.io/crates/digest/0.10.7)（发行包 SHA-256 `9ed9a281…1e292`，与 Cargo.lock 一致）；[上游固定提交 34438941](https://github.com/RustCrypto/traits/tree/344389411fd9718a0742435152e933a9e71461ee/digest)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#digest@0.10.7` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/digest-0.10.7/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/digest-0.10.7/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 810. digest（工程核心和导出程序的 Rust crate）— 0.11.3

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2017-2025 RustCrypto Developers；Copyright (c) 2017 Artyom Pavlov。版权行不代表穷尽全部权利人。
- 来源：[crates.io digest 0.11.3](https://crates.io/crates/digest/0.11.3)（发行包 SHA-256 `f1dd6dbb…3d5c2`，与 Cargo.lock 一致）；[上游固定提交 2fb9ed89](https://github.com/RustCrypto/traits/tree/2fb9ed8922e244117040bb037a7d141a6a2b8228/digest)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#digest@0.11.3` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/digest-0.11.3/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/digest-0.11.3/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 811. fastrand（工程核心和导出程序的 Rust crate）— 2.5.0

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：Apache-2.0 OR MIT。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Stjepan Glavina。版权行不代表穷尽全部权利人。
- 来源：[crates.io fastrand 2.5.0](https://crates.io/crates/fastrand/2.5.0)（发行包 SHA-256 `da7c62ce…80223`，与 Cargo.lock 一致）；[上游固定提交 7a1cc2c6](https://github.com/smol-rs/fastrand/tree/7a1cc2c69ebde6cb3442809213db3fe19a2cb0ba)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#fastrand@2.5.0` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/fastrand-2.5.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/fastrand-2.5.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 812. flate2（工程核心和导出程序的 Rust crate）— 1.1.11

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2014-2026 Alex Crichton。版权行不代表穷尽全部权利人。
- 来源：[crates.io flate2 1.1.11](https://crates.io/crates/flate2/1.1.11)（发行包 SHA-256 `626d4928…084c4`，与 Cargo.lock 一致）；[上游固定提交 cd065291](https://github.com/rust-lang/flate2-rs/tree/cd06529164c5447958f309e649ffe6c9d6329865)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#flate2@1.1.11` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/flate2-1.1.11/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/flate2-1.1.11/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 813. generic-array（工程核心和导出程序的 Rust crate）— 0.14.7

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT。组件版权声明：Copyright (c) 2015 Bartłomiej Kamiński。版权行不代表穷尽全部权利人。
- 来源：[crates.io generic-array 0.14.7](https://crates.io/crates/generic-array/0.14.7)（发行包 SHA-256 `85649ca5…69e9a`，与 Cargo.lock 一致）；[上游固定提交 1397d2bb](https://github.com/fizyk20/generic-array/tree/1397d2bb40c406901b7827161b73b34b056cbe3a)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#generic-array@0.14.7` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust-studio-core/generic-array-0.14.7/LICENSE)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 814. getrandom（工程核心和导出程序的 Rust crate）— 0.4.4

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2018-2026 The rust-random Project Developers；Copyright (c) 2014 The Rust Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io getrandom 0.4.4](https://crates.io/crates/getrandom/0.4.4)（发行包 SHA-256 `5f75376c…88f3f`，与 Cargo.lock 一致）；[上游固定提交 c825e843](https://github.com/rust-random/getrandom/tree/c825e843b9fc1dd4b9b678241faeb4114efc0bf3)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#getrandom@0.4.4` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/getrandom-0.4.4/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/getrandom-0.4.4/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 815. hybrid-array（工程核心和导出程序的 Rust crate）— 0.4.15

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2022-2026 The RustCrypto Project Developers。版权行不代表穷尽全部权利人。
- 来源：[crates.io hybrid-array 0.4.15](https://crates.io/crates/hybrid-array/0.4.15)（发行包 SHA-256 `27f864f1…59a17`，与 Cargo.lock 一致）；[上游固定提交 09310c55](https://github.com/RustCrypto/hybrid-array/tree/09310c55b75e2cd408951c7e2e86dba16c63fc68)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#hybrid-array@0.4.15` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/hybrid-array-0.4.15/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/hybrid-array-0.4.15/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 816. itoa（工程核心和导出程序的 Rust crate）— 1.0.19

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io itoa 1.0.19](https://crates.io/crates/itoa/1.0.19)（发行包 SHA-256 `3bd1574e…284d4`，与 Cargo.lock 一致）；[上游固定提交 9339ca99](https://github.com/dtolnay/itoa/tree/9339ca99a43c550b5ee36e2afe524d1c90413461)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#itoa@1.0.19` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/itoa-1.0.19/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/itoa-1.0.19/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 817. memchr（工程核心和导出程序的 Rust crate）— 2.8.4

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：Unlicense OR MIT。组件版权声明：Copyright (c) 2015 Andrew Gallant。版权行不代表穷尽全部权利人。
- 来源：[crates.io memchr 2.8.4](https://crates.io/crates/memchr/2.8.4)（发行包 SHA-256 `4566d79b…6eb36`，与 Cargo.lock 一致）；[上游固定提交 9a179612](https://github.com/BurntSushi/memchr/tree/9a179612d1a534ccd33546b9b21b44cc4ab3dfa6)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#memchr@2.8.4` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[COPYING](materials/rust-studio-core/memchr-2.8.4/COPYING)；[LICENSE-MIT](materials/rust-studio-core/memchr-2.8.4/LICENSE-MIT)；[UNLICENSE](materials/rust-studio-core/memchr-2.8.4/UNLICENSE)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT、Unlicense 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 818. once_cell（工程核心和导出程序的 Rust crate）— 1.21.4

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Aleksey Kladov。版权行不代表穷尽全部权利人。
- 来源：[crates.io once_cell 1.21.4](https://crates.io/crates/once_cell/1.21.4)（发行包 SHA-256 `9f7c3e4b…13b50`，与 Cargo.lock 一致）；[上游固定提交 80fe900b](https://github.com/matklad/once_cell/tree/80fe900b21f6d76c1a2ed74d3343e8a3a88c46d0)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#once_cell@1.21.4` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/once_cell-1.21.4/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/once_cell-1.21.4/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 819. serde（工程核心和导出程序的 Rust crate）— 1.0.230

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Erick Tryzelaar、David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io serde 1.0.230](https://crates.io/crates/serde/1.0.230)（发行包 SHA-256 `8437a8b4…4f7a9`，与 Cargo.lock 一致）；[上游固定提交 0233d417](https://github.com/serde-rs/serde/tree/0233d417233589e5429d6235cacdb93d738d543a/serde)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#serde@1.0.230` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/serde-1.0.230/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/serde-1.0.230/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 820. serde_core（工程核心和导出程序的 Rust crate）— 1.0.230

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：Erick Tryzelaar、David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io serde_core 1.0.230](https://crates.io/crates/serde_core/1.0.230)（发行包 SHA-256 `10d1b8f4…d9d28`，与 Cargo.lock 一致）；[上游固定提交 0233d417](https://github.com/serde-rs/serde/tree/0233d417233589e5429d6235cacdb93d738d543a/serde_core)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#serde_core@1.0.230` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/serde_core-1.0.230/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/serde_core-1.0.230/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 821. serde_json（工程核心和导出程序的 Rust crate）— 1.0.157

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：许可文件里没有版权行，Cargo.toml 也没写作者。版权行不代表穷尽全部权利人。
- 来源：[crates.io serde_json 1.0.157](https://crates.io/crates/serde_json/1.0.157)（发行包 SHA-256 `debc07d7…eb9cc`，与 Cargo.lock 一致）；[上游固定提交 fb0e0849](https://github.com/serde-rs/json/tree/fb0e0849a5f39efdf2847519d762fd130ec9f290)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#serde_json@1.0.157` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/serde_json-1.0.157/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/serde_json-1.0.157/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 822. sha2（工程核心和导出程序的 Rust crate）— 0.10.9

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2006-2009 Graydon Hoare；Copyright (c) 2009-2013 Mozilla Foundation；Copyright (c) 2016 Artyom Pavlov。版权行不代表穷尽全部权利人。
- 来源：[crates.io sha2 0.10.9](https://crates.io/crates/sha2/0.10.9)（发行包 SHA-256 `a7507d81…2b283`，与 Cargo.lock 一致）；[上游固定提交 82c36a42](https://github.com/RustCrypto/hashes/tree/82c36a428f8d6f05f3bfccdedb243e9d1f85359d/sha2)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#sha2@0.10.9` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/sha2-0.10.9/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/sha2-0.10.9/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 823. tempfile（工程核心和导出程序的 Rust crate）— 3.27.0

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) 2015 Steven Allen。版权行不代表穷尽全部权利人。
- 来源：[crates.io tempfile 3.27.0](https://crates.io/crates/tempfile/3.27.0)（发行包 SHA-256 `32497e9a…574bd`，与 Cargo.lock 一致）；[上游固定提交 5c8fa12e](https://github.com/Stebalien/tempfile/tree/5c8fa12eb584931b4f1bccfde87eb72fbfa7dc61)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#tempfile@3.27.0` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-APACHE](materials/rust-studio-core/tempfile-3.27.0/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/tempfile-3.27.0/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 824. typenum（工程核心和导出程序的 Rust crate）— 1.20.1

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright 2014 Paho Lurie-Gregg；Copyright (c) 2014 Paho Lurie-Gregg。版权行不代表穷尽全部权利人。
- 来源：[crates.io typenum 1.20.1](https://crates.io/crates/typenum/1.20.1)（发行包 SHA-256 `b6f5e870…dda20`，与 Cargo.lock 一致）；[上游固定提交 0db9a0f7](https://github.com/paholg/typenum/tree/0db9a0f731981f29266b63586c29fa07e4477b1a)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#typenum@1.20.1` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust-studio-core/typenum-1.20.1/LICENSE)；[LICENSE-APACHE](materials/rust-studio-core/typenum-1.20.1/LICENSE-APACHE)；[LICENSE-MIT](materials/rust-studio-core/typenum-1.20.1/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 825. windows-link（工程核心和导出程序的 Rust crate）— 0.2.1

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows-link 0.2.1](https://crates.io/crates/windows-link/0.2.1)（发行包 SHA-256 `f0805222…a4fe5`，与 Cargo.lock 一致）；[上游固定提交 d468916a](https://github.com/microsoft/windows-rs/tree/d468916ac27a36fb8a12bafc1bf5c0ec2fe92238/crates/libs/link)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#windows-link@0.2.1` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust-studio-core/windows-link-0.2.1/license-apache-2.0)；[license-mit](materials/rust-studio-core/windows-link-0.2.1/license-mit)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 826. windows-sys（工程核心和导出程序的 Rust crate）— 0.61.2

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：MIT OR Apache-2.0。组件版权声明：Copyright (c) Microsoft Corporation.。版权行不代表穷尽全部权利人。
- 来源：[crates.io windows-sys 0.61.2](https://crates.io/crates/windows-sys/0.61.2)（发行包 SHA-256 `ae137229…ff3fc`，与 Cargo.lock 一致）；[上游固定提交 32c31444](https://github.com/microsoft/windows-rs/tree/32c3144490c016fe496a0aed769bce60987a2e9d/crates/libs/sys)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#windows-sys@0.61.2` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[license-apache-2.0](materials/rust-studio-core/windows-sys-0.61.2/license-apache-2.0)；[license-mit](materials/rust-studio-core/windows-sys-0.61.2/license-mit)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Apache-2.0、MIT 可任选其一，都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。发行包里没有 NOTICE 文件，Apache-2.0 第 4(d) 条不适用。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 827. zlib-rs（工程核心和导出程序的 Rust crate）— 0.6.8

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`（源码 `rust-document`）。2027-01-01 列入。
- 许可：Zlib。组件版权声明：(C) 2024 Trifecta Tech Foundation。版权行不代表穷尽全部权利人。
- 来源：[crates.io zlib-rs 0.6.8](https://crates.io/crates/zlib-rs/0.6.8)（发行包 SHA-256 `b268e58e…a4112`，与 Cargo.lock 一致）；[上游固定提交 0254e072](https://github.com/trifectatechfoundation/zlib-rs/tree/0254e07204884bfc902d6ebb68c8b703d0ea49cf/zlib-rs)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#zlib-rs@0.6.8` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE](materials/rust-studio-core/zlib-rs-0.6.8/LICENSE)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：Zlib 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

## 828. zmij（工程核心和导出程序的 Rust crate）— 1.0.23

- 范围/位置：B；静态链接进 `native/twobyte-document.exe`、`native/twobyte-render-worker.exe`（源码 `rust-document`、`rust-render`）。2027-01-01 列入。
- 许可：MIT。组件版权声明：许可文件里没有版权行；作者（Cargo.toml）：David Tolnay。版权行不代表穷尽全部权利人。
- 来源：[crates.io zmij 1.0.23](https://crates.io/crates/zmij/1.0.23)（发行包 SHA-256 `29666d0a…cfc1b`，与 Cargo.lock 一致）；[上游固定提交 7b7cc48b](https://github.com/dtolnay/zmij/tree/7b7cc48b58028e8af7be87e94c0c1c8936f1a57c)。版本依据及 SHA 见机器索引 `cargo:studio-core/Cargo.lock#zmij@1.0.23` 和 [studio-core-crates.json](studio-core-crates.json)。
- 完整原文及现有材料：[LICENSE-MIT](materials/rust-studio-core/zmij-1.0.23/LICENSE-MIT)
- 用途/集成：Rust 静态链接，编进单独运行的程序。修改/补丁：无，按 Cargo.lock 锁定的版本从 crates.io 取得。
- 源码与配套义务：MIT 都不要求提供源码；随附许可全文与版权声明、写明来源与版本即可。
- 证据/兼容性：有初步证据；自有GPL已采用；所列许可都与 GPLv3 兼容；当前组合与源码问题见GPL3_ROUTE.md。待查：版本与发行包 SHA-256 已对上 Cargo.lock；上游各源文件头部的另行声明未逐一核验。

<!-- studio-core-crates:end -->

## Windows 2.0.1 原生媒体与时间轴依赖

下列条目按 Windows x64 的 Cargo 普通依赖树列出，排除过程宏、测试和构建依赖。同一库在多个程序里使用时共用一份许可。对应的版本、文件位置、版权、Cargo.lock 校验值和原文摘要见 [studio-media-crates.json](studio-media-crates.json)。

## 829. adler2（Windows 原生媒体与时间轴）— 2.0.1

- 来源为 [crates.io adler2 2.0.1](https://crates.io/crates/adler2/2.0.1)，SHA-256 为 `320119579fcad9c21884f5c4861d16174d0e06250625266f50fe6898340abefa`。
- 许可为 0BSD OR MIT OR Apache-2.0。[LICENSE-0BSD](materials/rust/adler2-2.0.1/LICENSE-0BSD) · [LICENSE-APACHE](materials/rust/adler2-2.0.1/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/adler2-2.0.1/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 830. allocator-api2（Windows 原生媒体与时间轴）— 0.2.22

- 来源为 [crates.io allocator-api2 0.2.22](https://crates.io/crates/allocator-api2/0.2.22)，SHA-256 为 `57b212daf2e827b1ccdd778b7eb48ba433e58cb0e4f27b43cd6b7a608425a014`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-subtitle-search/allocator-api2-0.2.22/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-subtitle-search/allocator-api2-0.2.22/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 831. anyhow（Windows 原生媒体与时间轴）— 1.0.105

- 来源为 [crates.io anyhow 1.0.105](https://crates.io/crates/anyhow/1.0.105)，SHA-256 为 `2cb931c189b85683d69a5cfad41d4d418671e1ac413dd209f3f2fc31e3cfd902`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/anyhow-1.0.105/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/anyhow-1.0.105/LICENSE-MIT)
- 使用位置为 `native/tubai-proxy.exe`。

## 832. arc-swap（Windows 原生媒体与时间轴）— 1.9.5

- 来源为 [crates.io arc-swap 1.9.5](https://crates.io/crates/arc-swap/1.9.5)，SHA-256 为 `84a22b5d51209f6de83d37a0b33d320acb8da88823e42a94c075140708f032a5`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-media/arc-swap-1.9.5/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/arc-swap-1.9.5/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`。

## 833. arrayref（Windows 原生媒体与时间轴）— 0.3.9

- 来源为 [crates.io arrayref 0.3.9](https://crates.io/crates/arrayref/0.3.9)，SHA-256 为 `76a2e8124351fda1ef8aaaa3bbd7ebbcb486bbcd4225aca0aa0d84bb2db8fecb`。
- 许可为 BSD-2-Clause。[LICENSE](materials/rust/arrayref-0.3.9/LICENSE)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 834. arrayvec（Windows 原生媒体与时间轴）— 0.7.9

- 来源为 [crates.io arrayvec 0.7.9](https://crates.io/crates/arrayvec/0.7.9)，SHA-256 为 `47a64a0fd06e123e9e3cf3ad01432af17dcab8185e8023edcf184fe696f9675d`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/arrayvec-0.7.9/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/arrayvec-0.7.9/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 835. ash（Windows 原生媒体与时间轴）— 0.38.0+1.3.281

- 来源为 [crates.io ash 0.38.0+1.3.281](https://crates.io/crates/ash/0.38.0+1.3.281)，SHA-256 为 `0bb44936d800fea8f016d7f2311c6a4f97aebd5dc86f09906139ec848cf3a46f`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/ash-0.38.0+1.3.281/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/ash-0.38.0+1.3.281/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 836. bit-set（Windows 原生媒体与时间轴）— 0.11.1

- 来源为 [crates.io bit-set 0.11.1](https://crates.io/crates/bit-set/0.11.1)，SHA-256 为 `56d87354e4229f54a44f7bf2435906a4656dba36026ab6eaca629a2c436a691c`。
- 许可为 Apache-2.0 OR MIT。[LICENSE-APACHE](materials/rust/bit-set-0.11.1/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/bit-set-0.11.1/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 837. bit-vec（Windows 原生媒体与时间轴）— 0.10.2

- 来源为 [crates.io bit-vec 0.10.2](https://crates.io/crates/bit-vec/0.10.2)，SHA-256 为 `72503af1e72be411d74ca45cd6b309878fcb35354e252fc2a3a8bda3a97082a0`。
- 许可为 Apache-2.0 OR MIT。[LICENSE-APACHE](materials/rust/bit-vec-0.10.2/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/bit-vec-0.10.2/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 838. bitflags（Windows 原生媒体与时间轴）— 1.3.2

- 来源为 [crates.io bitflags 1.3.2](https://crates.io/crates/bitflags/1.3.2)，SHA-256 为 `bef38d45163c2f1dde094a7dfd33ccf595c92905c8f8f4fdc18d06fb1037718a`。
- 许可为 MIT/Apache-2.0。[LICENSE-APACHE](materials/rust-studio-media/bitflags-1.3.2/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/bitflags-1.3.2/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 839. bitflags（Windows 原生媒体与时间轴）— 2.13.2

- 来源为 [crates.io bitflags 2.13.2](https://crates.io/crates/bitflags/2.13.2)，SHA-256 为 `3ded4057c258ba199e2d26386d3af3780957ecaee6c4ef4041c6b4b8b97c0b06`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/bitflags-2.13.2/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/bitflags-2.13.2/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 840. block-buffer（Windows 原生媒体与时间轴）— 0.10.4

- 来源为 [crates.io block-buffer 0.10.4](https://crates.io/crates/block-buffer/0.10.4)，SHA-256 为 `3078c7629b62d3f0439517fa394996acacc5cbc91c5a20d8c658e77abd503a71`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/block-buffer-0.10.4/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/block-buffer-0.10.4/LICENSE-MIT)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tubai-proxy.exe`。

## 841. bytemuck（Windows 原生媒体与时间轴）— 1.25.2

- 来源为 [crates.io bytemuck 1.25.2](https://crates.io/crates/bytemuck/1.25.2)，SHA-256 为 `95832e849adfb21180ccb6826a99da14e5d266ae5c2e668e1602cf234f153797`。
- 许可为 Zlib OR Apache-2.0 OR MIT。[LICENSE-APACHE](materials/rust/bytemuck-1.25.2/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/bytemuck-1.25.2/LICENSE-MIT) · [LICENSE-ZLIB](materials/rust/bytemuck-1.25.2/LICENSE-ZLIB)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 842. cfg-if（Windows 原生媒体与时间轴）— 1.0.5

- 来源为 [crates.io cfg-if 1.0.5](https://crates.io/crates/cfg-if/1.0.5)，SHA-256 为 `4e7648175b45a9a48536d676f68d918270699102aa8dab5496df06904c914600`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/cfg-if-1.0.5/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/cfg-if-1.0.5/LICENSE-MIT)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`native/tubai-proxy.exe`、`tb_caption_fx.pyd`。

## 843. codespan-reporting（Windows 原生媒体与时间轴）— 0.13.1

- 来源为 [crates.io codespan-reporting 0.13.1](https://crates.io/crates/codespan-reporting/0.13.1)，SHA-256 为 `af491d569909a7e4dee0ad7db7f5341fef5c614d5b8ec8cf765732aba3cff681`。
- 许可为 Apache-2.0。[LICENSE](materials/rust/codespan-reporting-0.13.1/LICENSE)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 844. concurrent-queue（Windows 原生媒体与时间轴）— 2.5.0

- 来源为 [crates.io concurrent-queue 2.5.0](https://crates.io/crates/concurrent-queue/2.5.0)，SHA-256 为 `4ca0197aee26d1ae37445ee532fefce43251d24cc7c166799f4d46817f1d3973`。
- 许可为 Apache-2.0 OR MIT。[LICENSE-APACHE](materials/rust/concurrent-queue-2.5.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/concurrent-queue-2.5.0/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 845. cpufeatures（Windows 原生媒体与时间轴）— 0.2.17

- 来源为 [crates.io cpufeatures 0.2.17](https://crates.io/crates/cpufeatures/0.2.17)，SHA-256 为 `59ed5838eebb26a2bb2e58f6d5b5316989ae9d08bab10e0e6d103e656d1b0280`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/cpufeatures-0.2.17/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/cpufeatures-0.2.17/LICENSE-MIT)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tubai-proxy.exe`。

## 846. crc32fast（Windows 原生媒体与时间轴）— 1.5.6

- 来源为 [crates.io crc32fast 1.5.6](https://crates.io/crates/crc32fast/1.5.6)，SHA-256 为 `fd9ae8fcb3ea71b0b26338b4ffb13006bb175de8fd07921089a906ce7e5e6945`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-media/crc32fast-1.5.6/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/crc32fast-1.5.6/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 847. crossbeam-channel（Windows 原生媒体与时间轴）— 0.5.17

- 来源为 [crates.io crossbeam-channel 0.5.17](https://crates.io/crates/crossbeam-channel/0.5.17)，SHA-256 为 `98b0cc327b5bc766e7fda9c9260cc0fa81b43a8e240440422dff70788e3f9ef1`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-media/crossbeam-channel-0.5.17/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/crossbeam-channel-0.5.17/LICENSE-MIT) · [LICENSE-THIRD-PARTY](materials/rust-studio-media/crossbeam-channel-0.5.17/LICENSE-THIRD-PARTY)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`。

## 848. crossbeam-queue（Windows 原生媒体与时间轴）— 0.3.14

- 来源为 [crates.io crossbeam-queue 0.3.14](https://crates.io/crates/crossbeam-queue/0.3.14)，SHA-256 为 `03e8bd762f7479489c70ed6c768ddca99d7296857de437a68dcb2a94365b3fae`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-media/crossbeam-queue-0.3.14/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/crossbeam-queue-0.3.14/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`。

## 849. crossbeam-utils（Windows 原生媒体与时间轴）— 0.8.23

- 来源为 [crates.io crossbeam-utils 0.8.23](https://crates.io/crates/crossbeam-utils/0.8.23)，SHA-256 为 `a31eee39dddec8330830986fcd7625edb5a24ec90ea038215273bbc3adb08ac6`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-subtitle-search/crossbeam-utils-0.8.23/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-subtitle-search/crossbeam-utils-0.8.23/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 850. crypto-common（Windows 原生媒体与时间轴）— 0.1.7

- 来源为 [crates.io crypto-common 0.1.7](https://crates.io/crates/crypto-common/0.1.7)，SHA-256 为 `78c8292055d1c1df0cce5d180393dc8cce0abec0a7102adb6c7b1eef6016d60a`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/crypto-common-0.1.7/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/crypto-common-0.1.7/LICENSE-MIT)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tubai-proxy.exe`。

## 851. digest（Windows 原生媒体与时间轴）— 0.10.7

- 来源为 [crates.io digest 0.10.7](https://crates.io/crates/digest/0.10.7)，SHA-256 为 `9ed9a281f7bc9b7576e61468ba615a66a5c8cfdff42420a70aa82701a3b1e292`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/digest-0.10.7/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/digest-0.10.7/LICENSE-MIT)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tubai-proxy.exe`。

## 852. equivalent（Windows 原生媒体与时间轴）— 1.0.3

- 来源为 [crates.io equivalent 1.0.3](https://crates.io/crates/equivalent/1.0.3)，SHA-256 为 `00d174d5400e5e8fd687ad1049e2f578285fa914201b1af7e8b112a4546bd826`。
- 许可为 Apache-2.0 OR MIT。[LICENSE-APACHE](materials/rust-subtitle-search/equivalent-1.0.3/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-subtitle-search/equivalent-1.0.3/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 853. etagere（Windows 原生媒体与时间轴）— 0.2.15

- 来源为 [crates.io etagere 0.2.15](https://crates.io/crates/etagere/0.2.15)，SHA-256 为 `fc89bf99e5dc15954a60f707c1e09d7540e5cd9af85fa75caa0b510bc08c5342`。
- 许可为 MIT/Apache-2.0。[LICENSE-APACHE](materials/rust-studio-media/etagere-0.2.15/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/etagere-0.2.15/LICENSE-MIT)
- 使用位置为 `native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`。

## 854. euclid（Windows 原生媒体与时间轴）— 0.22.14

- 来源为 [crates.io euclid 0.22.14](https://crates.io/crates/euclid/0.22.14)，SHA-256 为 `f1a05365e3b1c6d1650318537c7460c6923f1abdd272ad6842baa2b509957a06`。
- 许可为 MIT OR Apache-2.0。[COPYRIGHT](materials/rust-studio-media/euclid-0.22.14/COPYRIGHT) · [LICENSE-APACHE](materials/rust-studio-media/euclid-0.22.14/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/euclid-0.22.14/LICENSE-MIT)
- 使用位置为 `native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`。

## 855. fastrand（Windows 原生媒体与时间轴）— 2.5.0

- 来源为 [crates.io fastrand 2.5.0](https://crates.io/crates/fastrand/2.5.0)，SHA-256 为 `da7c62ceae207dd37ea5b845da6a0696c799f85e97da1ab5b7910be3c1c80223`。
- 许可为 Apache-2.0 OR MIT。[LICENSE-APACHE](materials/rust-studio-core/fastrand-2.5.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/fastrand-2.5.0/LICENSE-MIT)
- 使用位置为 `native/tubai-proxy.exe`。

## 856. fdeflate（Windows 原生媒体与时间轴）— 0.3.7

- 来源为 [crates.io fdeflate 0.3.7](https://crates.io/crates/fdeflate/0.3.7)，SHA-256 为 `1e6853b52649d4ac5c0bd02320cddc5ba956bdb407c4b75a2c6b75bf51500f8c`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-media/fdeflate-0.3.7/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/fdeflate-0.3.7/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 857. flate2（Windows 原生媒体与时间轴）— 1.1.11

- 来源为 [crates.io flate2 1.1.11](https://crates.io/crates/flate2/1.1.11)，SHA-256 为 `626d4928326b646e70f65ed36fc7cf9f206bdb68a0019ee7c6b4709da4e084c4`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/flate2-1.1.11/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/flate2-1.1.11/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 858. foldhash（Windows 原生媒体与时间轴）— 0.2.0

- 来源为 [crates.io foldhash 0.2.0](https://crates.io/crates/foldhash/0.2.0)，SHA-256 为 `77ce24cb58228fbb8aa041425bb1050850ac19177686ea6e0f41a70416f56fdb`。
- 许可为 Zlib。[LICENSE](materials/rust-subtitle-search/foldhash-0.2.0/LICENSE)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 859. font-types（Windows 原生媒体与时间轴）— 0.12.7

- 来源为 [crates.io font-types 0.12.7](https://crates.io/crates/font-types/0.12.7)，SHA-256 为 `835ae9d781464a79026cde387f9cbc650c9a4909d7cf7e658b127e3c35d2f35d`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/font-types-0.12.7/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/font-types-0.12.7/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 860. generic-array（Windows 原生媒体与时间轴）— 0.14.7

- 来源为 [crates.io generic-array 0.14.7](https://crates.io/crates/generic-array/0.14.7)，SHA-256 为 `85649ca51fd72272d7821adaf274ad91c288277713d9c18820d8499a7ff69e9a`。
- 许可为 MIT。[LICENSE](materials/rust-studio-core/generic-array-0.14.7/LICENSE)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tubai-proxy.exe`。

## 861. getrandom（Windows 原生媒体与时间轴）— 0.4.4

- 来源为 [crates.io getrandom 0.4.4](https://crates.io/crates/getrandom/0.4.4)，SHA-256 为 `5f75376cdd048a779756122d303fbc591883b726d51683b0d6f681990d188f3f`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/getrandom-0.4.4/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/getrandom-0.4.4/LICENSE-MIT)
- 使用位置为 `native/tubai-proxy.exe`。

## 862. glam（Windows 原生媒体与时间轴）— 0.34.3

- 来源为 [crates.io glam 0.34.3](https://crates.io/crates/glam/0.34.3)，SHA-256 为 `627003914c6057c9c8f0832ee4f870b5a4f599d0cfa83f4072675114860cd0ff`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/glam-0.34.3/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/glam-0.34.3/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`。

## 863. glow（Windows 原生媒体与时间轴）— 0.18.0

- 来源为 [crates.io glow 0.18.0](https://crates.io/crates/glow/0.18.0)，SHA-256 为 `263218b0ba2b0715c3370fb04674f5f8aa331594b521c94ff0a8e4a8472d1386`。
- 许可为 MIT OR Apache-2.0 OR Zlib。[LICENSE-APACHE](materials/rust/glow-0.18.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/glow-0.18.0/LICENSE-MIT) · [LICENSE-ZLIB](materials/rust/glow-0.18.0/LICENSE-ZLIB)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`。

## 864. glutin_wgl_sys（Windows 原生媒体与时间轴）— 0.6.1

- 来源为 [crates.io glutin_wgl_sys 0.6.1](https://crates.io/crates/glutin_wgl_sys/0.6.1)，SHA-256 为 `2c4ee00b289aba7a9e5306d57c2d05499b2e5dc427f84ac708bd2c090212cf3e`。
- 许可为 Apache-2.0。[LICENSE](materials/rust/glutin_wgl_sys-0.6.1/LICENSE)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`。

## 865. gpu-allocator（Windows 原生媒体与时间轴）— 0.28.0

- 来源为 [crates.io gpu-allocator 0.28.0](https://crates.io/crates/gpu-allocator/0.28.0)，SHA-256 为 `51255ea7cfaadb6c5f1528d43e92a82acb2b96c43365989a28b2d44ee38f8795`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/gpu-allocator-0.28.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/gpu-allocator-0.28.0/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 866. half（Windows 原生媒体与时间轴）— 2.7.1

- 来源为 [crates.io half 2.7.1](https://crates.io/crates/half/2.7.1)，SHA-256 为 `6ea2d84b969582b4b1864a92dc5d27cd2b77b622a8d79306834f1be5ba20d84b`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/half-2.7.1/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/half-2.7.1/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 867. harfrust（Windows 原生媒体与时间轴）— 0.16.2

- 来源为 [crates.io harfrust 0.16.2](https://crates.io/crates/harfrust/0.16.2)，SHA-256 为 `d29463af2039b1bd7ccf60cb9f11fafbfe14b18ab6fb1790dab57aba456e155f`。
- 许可为 MIT。[LICENSE](materials/rust/harfrust-0.16.2/LICENSE) · [LICENSE-UNICODE](materials/rust/harfrust-0.16.2/LICENSE-UNICODE)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 868. hashbrown（Windows 原生媒体与时间轴）— 0.16.1

- 来源为 [crates.io hashbrown 0.16.1](https://crates.io/crates/hashbrown/0.16.1)，SHA-256 为 `841d1cc9bed7f9236f321df977030373f4a4163ae1a7dbfe1a51a2c1a51d9100`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-subtitle-search/hashbrown-0.16.1/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-subtitle-search/hashbrown-0.16.1/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 869. hashbrown（Windows 原生媒体与时间轴）— 0.17.2

- 来源为 [crates.io hashbrown 0.17.2](https://crates.io/crates/hashbrown/0.17.2)，SHA-256 为 `735eaa21a6a5ffb2e84362faaeb90c05ba8e19797ca30428478cb6ea3a4921bc`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-subtitle-search/hashbrown-0.17.2/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-subtitle-search/hashbrown-0.17.2/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 870. indexmap（Windows 原生媒体与时间轴）— 2.15.0

- 来源为 [crates.io indexmap 2.15.0](https://crates.io/crates/indexmap/2.15.0)，SHA-256 为 `79f7d9f3c5adb32b20c91a75e49ba642d67cf8a0c3df7432e685f2bfefa14b78`。
- 许可为 Apache-2.0 OR MIT。[LICENSE-APACHE](materials/rust-subtitle-search/indexmap-2.15.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-subtitle-search/indexmap-2.15.0/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 871. itoa（Windows 原生媒体与时间轴）— 1.0.19

- 来源为 [crates.io itoa 1.0.19](https://crates.io/crates/itoa/1.0.19)，SHA-256 为 `3bd1574e617a9a6c1f8f8181bd7e841e1f20e4277607ef28945765188d6284d4`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/itoa-1.0.19/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/itoa-1.0.19/LICENSE-MIT)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tubai-proxy.exe`、`tb_caption_fx.pyd`。

## 872. khronos-egl（Windows 原生媒体与时间轴）— 6.0.0

- 来源为 [crates.io khronos-egl 6.0.0](https://crates.io/crates/khronos-egl/6.0.0)，SHA-256 为 `6aae1df220ece3c0ada96b8153459b67eebe9ae9212258bb0134ae60416fdf76`。
- 许可为 MIT/Apache-2.0。[LICENSE-APACHE](materials/rust/khronos-egl-6.0.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/khronos-egl-6.0.0/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`。

## 873. libc（Windows 原生媒体与时间轴）— 0.2.191

- 来源为 [crates.io libc 0.2.191](https://crates.io/crates/libc/0.2.191)，SHA-256 为 `65cd87c9a6d60536580b316ad985726104730a5151c99845f2490428ef91240a`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/libc-0.2.191/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/libc-0.2.191/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 874. libloading（Windows 原生媒体与时间轴）— 0.8.9

- 来源为 [crates.io libloading 0.8.9](https://crates.io/crates/libloading/0.8.9)，SHA-256 为 `d7c4b02199fee7c5d21a5ae7d8cfa79a6ef5bb2fc834d6e9058e89c825efdc55`。
- 许可为 ISC。[LICENSE](materials/rust/libloading-0.8.9/LICENSE)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 875. libm（Windows 原生媒体与时间轴）— 0.2.16

- 来源为 [crates.io libm 0.2.16](https://crates.io/crates/libm/0.2.16)，SHA-256 为 `b6d2cec3eae94f9f509c767b45932f1ada8350c4bdb85af2fcab4a3c14807981`。
- 许可为 MIT。[LICENSE.txt](materials/rust/libm-0.2.16/LICENSE.txt)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 876. lock_api（Windows 原生媒体与时间轴）— 0.4.14

- 来源为 [crates.io lock_api 0.4.14](https://crates.io/crates/lock_api/0.4.14)，SHA-256 为 `224399e74b87b5f3557511d98dff8b14089b3dadafcab6bb93eab67d3aace965`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/lock_api-0.4.14/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/lock_api-0.4.14/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 877. log（Windows 原生媒体与时间轴）— 0.4.35

- 来源为 [crates.io log 0.4.35](https://crates.io/crates/log/0.4.35)，SHA-256 为 `5d15f86d12da44cd8d4ec3c73984537eb7f4cadcb9776a575a0a8a05ca11005c`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/log-0.4.35/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/log-0.4.35/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 878. macro_rules_attribute（Windows 原生媒体与时间轴）— 0.2.3

- 来源为 [crates.io macro_rules_attribute 0.2.3](https://crates.io/crates/macro_rules_attribute/0.2.3)，SHA-256 为 `b3ae8f6d608c795738406608304d30a2dfbdc8e58e44f7ba43236da5208ded3c`。
- 许可为 Apache-2.0 OR MIT OR Zlib。[LICENSE-APACHE](materials/rust/macro_rules_attribute-0.2.3/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/macro_rules_attribute-0.2.3/LICENSE-MIT) · [LICENSE-ZLIB](materials/rust/macro_rules_attribute-0.2.3/LICENSE-ZLIB)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 879. memchr（Windows 原生媒体与时间轴）— 2.8.4

- 来源为 [crates.io memchr 2.8.4](https://crates.io/crates/memchr/2.8.4)，SHA-256 为 `4566d79b1fa17cb1520b5ec00f8d8865b2121b8e2e27a6ebbac504f45d86eb36`。
- 许可为 Unlicense OR MIT。[COPYING](materials/rust-studio-core/memchr-2.8.4/COPYING) · [LICENSE-MIT](materials/rust-studio-core/memchr-2.8.4/LICENSE-MIT) · [UNLICENSE](materials/rust-studio-core/memchr-2.8.4/UNLICENSE)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tubai-proxy.exe`、`tb_caption_fx.pyd`。

## 880. miniz_oxide（Windows 原生媒体与时间轴）— 0.8.9

- 来源为 [crates.io miniz_oxide 0.8.9](https://crates.io/crates/miniz_oxide/0.8.9)，SHA-256 为 `1fa76a2c86f704bdb222d66965fb3d63269ce38518b83cb0575fca855ebb6316`。
- 许可为 MIT OR Zlib OR Apache-2.0。[LICENSE](materials/rust-studio-media/miniz_oxide-0.8.9/LICENSE) · [LICENSE-APACHE.md](materials/rust-studio-media/miniz_oxide-0.8.9/LICENSE-APACHE.md) · [LICENSE-MIT.md](materials/rust-studio-media/miniz_oxide-0.8.9/LICENSE-MIT.md) · [LICENSE-ZLIB.md](materials/rust-studio-media/miniz_oxide-0.8.9/LICENSE-ZLIB.md)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 881. miniz_oxide（Windows 原生媒体与时间轴）— 0.9.1

- 来源为 [crates.io miniz_oxide 0.9.1](https://crates.io/crates/miniz_oxide/0.9.1)，SHA-256 为 `b63fbc4a50860e98e7b2aa7804ded1db5cbc3aff9193adaff57a6931bf7c4b4c`。
- 许可为 MIT OR Zlib OR Apache-2.0。[LICENSE](materials/rust/miniz_oxide-0.9.1/LICENSE) · [LICENSE-APACHE.md](materials/rust/miniz_oxide-0.9.1/LICENSE-APACHE.md) · [LICENSE-MIT.md](materials/rust/miniz_oxide-0.9.1/LICENSE-MIT.md) · [LICENSE-ZLIB.md](materials/rust/miniz_oxide-0.9.1/LICENSE-ZLIB.md)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 882. naga（Windows 原生媒体与时间轴）— 31.0.1

- 来源为 [crates.io naga 31.0.1](https://crates.io/crates/naga/31.0.1)，SHA-256 为 `17ba9a16a6cd50901d4f029de1ad351bd014bcc23d883c66f1911b0f27b7f508`。
- 许可为 MIT OR Apache-2.0。[LICENSE.APACHE](materials/rust/naga-31.0.1/LICENSE.APACHE) · [LICENSE.MIT](materials/rust/naga-31.0.1/LICENSE.MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 883. naga-types（Windows 原生媒体与时间轴）— 31.0.1

- 来源为 [crates.io naga-types 31.0.1](https://crates.io/crates/naga-types/31.0.1)，SHA-256 为 `2428c828d90a9e4a88a0ad1a1e963136a5ae7e852c3bd9c120d6e0cdafa80cc3`。
- 许可为 MIT OR Apache-2.0。[LICENSE.APACHE](materials/rust/naga-types-31.0.1/LICENSE.APACHE) · [LICENSE.MIT](materials/rust/naga-types-31.0.1/LICENSE.MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 884. num-traits（Windows 原生媒体与时间轴）— 0.2.19

- 来源为 [crates.io num-traits 0.2.19](https://crates.io/crates/num-traits/0.2.19)，SHA-256 为 `071dfc062690e90b734c0b2273ce72ad0ffa95f0c74596bc250dcfd960262841`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/num-traits-0.2.19/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/num-traits-0.2.19/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 885. once_cell（Windows 原生媒体与时间轴）— 1.21.4

- 来源为 [crates.io once_cell 1.21.4](https://crates.io/crates/once_cell/1.21.4)，SHA-256 为 `9f7c3e4beb33f85d45ae3e3a1792185706c8e16d043238c593331cc7cd313b50`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/once_cell-1.21.4/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/once_cell-1.21.4/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`native/tubai-proxy.exe`、`tb_caption_fx.pyd`。

## 886. ordered-float（Windows 原生媒体与时间轴）— 5.4.0

- 来源为 [crates.io ordered-float 5.4.0](https://crates.io/crates/ordered-float/5.4.0)，SHA-256 为 `c860fd3227ca4ac3cc032e2cd20cba3f02ccdf4b610538f8ee6584d56bb62e96`。
- 许可为 MIT。[LICENSE-MIT](materials/rust/ordered-float-5.4.0/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 887. parking_lot（Windows 原生媒体与时间轴）— 0.12.5

- 来源为 [crates.io parking_lot 0.12.5](https://crates.io/crates/parking_lot/0.12.5)，SHA-256 为 `93857453250e3077bd71ff98b6a65ea6621a19bb0f559a85248955ac12c45a1a`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/parking_lot-0.12.5/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/parking_lot-0.12.5/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 888. parking_lot_core（Windows 原生媒体与时间轴）— 0.9.12

- 来源为 [crates.io parking_lot_core 0.9.12](https://crates.io/crates/parking_lot_core/0.9.12)，SHA-256 为 `2621685985a2ebf1c516881c026032ac7deafcda1a2c9b7850dc81e3dfcb64c1`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/parking_lot_core-0.9.12/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/parking_lot_core-0.9.12/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 889. png（Windows 原生媒体与时间轴）— 0.17.16

- 来源为 [crates.io png 0.17.16](https://crates.io/crates/png/0.17.16)，SHA-256 为 `82151a2fc869e011c153adc57cf2789ccb8d9906ce52c0b39a6b5697749d7526`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-media/png-0.17.16/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/png-0.17.16/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 890. pollster（Windows 原生媒体与时间轴）— 1.0.3

- 来源为 [crates.io pollster 1.0.3](https://crates.io/crates/pollster/1.0.3)，SHA-256 为 `7e9b9cf600136f5b976fbc5727d58c26e1ecab8ee23088d44ef1c7af793550ab`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/pollster-1.0.3/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/pollster-1.0.3/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 891. presser（Windows 原生媒体与时间轴）— 0.3.1

- 来源为 [crates.io presser 0.3.1](https://crates.io/crates/presser/0.3.1)，SHA-256 为 `e8cf8e6a8aa66ce33f63993ffc4ea4271eb5b0530a9002db8455ea6050c77bfa`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/presser-0.3.1/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/presser-0.3.1/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 892. profiling（Windows 原生媒体与时间轴）— 1.0.18

- 来源为 [crates.io profiling 1.0.18](https://crates.io/crates/profiling/1.0.18)，SHA-256 为 `3d595e54a326bc53c1c197b32d295e14b169e3cfeaa8dc82b529f947fba6bcf5`。
- 许可为 MIT OR Apache-2.0。[apache-2.0.txt](materials/common/apache-2.0.txt)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 893. pyo3（Windows 原生媒体与时间轴）— 0.30.1

- 来源为 [crates.io pyo3 0.30.1](https://crates.io/crates/pyo3/0.30.1)，SHA-256 为 `229ca13b8a15bb0d1487b81ab975bfcd97513416499a8312011b6036e42e0de4`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/pyo3-0.30.1/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/pyo3-0.30.1/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 894. pyo3-ffi（Windows 原生媒体与时间轴）— 0.30.1

- 来源为 [crates.io pyo3-ffi 0.30.1](https://crates.io/crates/pyo3-ffi/0.30.1)，SHA-256 为 `5e7ff73c555c286d212d4ce7e5fbda845a973c4f61bd5f160f5f2c3c2a04d1c4`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/pyo3-ffi-0.30.1/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/pyo3-ffi-0.30.1/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 895. range-alloc（Windows 原生媒体与时间轴）— 0.1.5

- 来源为 [crates.io range-alloc 0.1.5](https://crates.io/crates/range-alloc/0.1.5)，SHA-256 为 `ca45419789ae5a7899559e9512e58ca889e41f04f1f2445e9f4b290ceccd1d08`。
- 许可为 MIT OR Apache-2.0。[LICENSE.APACHE](materials/rust/range-alloc-0.1.5/LICENSE.APACHE) · [LICENSE.MIT](materials/rust/range-alloc-0.1.5/LICENSE.MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 896. raw-window-handle（Windows 原生媒体与时间轴）— 0.6.2

- 来源为 [crates.io raw-window-handle 0.6.2](https://crates.io/crates/raw-window-handle/0.6.2)，SHA-256 为 `20675572f6f24e9e76ef639bc5552774ed45f1c30e2951e1e99c59888861c539`。
- 许可为 MIT OR Apache-2.0 OR Zlib。[LICENSE-APACHE.md](materials/rust/raw-window-handle-0.6.2/LICENSE-APACHE.md) · [LICENSE-MIT.md](materials/rust/raw-window-handle-0.6.2/LICENSE-MIT.md) · [LICENSE-ZLIB.md](materials/rust/raw-window-handle-0.6.2/LICENSE-ZLIB.md)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 897. read-fonts（Windows 原生媒体与时间轴）— 0.47.0

- 来源为 [crates.io read-fonts 0.47.0](https://crates.io/crates/read-fonts/0.47.0)，SHA-256 为 `a39d2f8f681030a7bcbbcf3e8568775ac2393afd51401a2e2133ee89e3953897`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/read-fonts-0.47.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/read-fonts-0.47.0/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 898. renderdoc-sys（Windows 原生媒体与时间轴）— 1.1.0

- 来源为 [crates.io renderdoc-sys 1.1.0](https://crates.io/crates/renderdoc-sys/1.1.0)，SHA-256 为 `19b30a45b0cd0bcca8037f3d0dc3421eaf95327a17cad11964fb8179b4fc4832`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/renderdoc-sys-1.1.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/renderdoc-sys-1.1.0/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 899. rustc-hash（Windows 原生媒体与时间轴）— 1.1.0

- 来源为 [crates.io rustc-hash 1.1.0](https://crates.io/crates/rustc-hash/1.1.0)，SHA-256 为 `08d43f7aa6b08d49f382cde6a7982047c3426db949b1424bc4b7ec9ae12c6ce2`。
- 许可为 Apache-2.0/MIT。[LICENSE-APACHE](materials/rust/rustc-hash-1.1.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/rustc-hash-1.1.0/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 900. scopeguard（Windows 原生媒体与时间轴）— 1.2.0

- 来源为 [crates.io scopeguard 1.2.0](https://crates.io/crates/scopeguard/1.2.0)，SHA-256 为 `94143f37725109f92c262ed2cf5e59bce7498c01bcc1502d7b9afe439a4e9f49`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/scopeguard-1.2.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/scopeguard-1.2.0/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 901. serde（Windows 原生媒体与时间轴）— 1.0.230

- 来源为 [crates.io serde 1.0.230](https://crates.io/crates/serde/1.0.230)，SHA-256 为 `8437a8b4601ee770ce0c773480d21c760ee62f8fd64acfa662c4ab70a984f7a9`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/serde-1.0.230/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/serde-1.0.230/LICENSE-MIT)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tubai-proxy.exe`、`tb_caption_fx.pyd`。

## 902. serde_core（Windows 原生媒体与时间轴）— 1.0.230

- 来源为 [crates.io serde_core 1.0.230](https://crates.io/crates/serde_core/1.0.230)，SHA-256 为 `10d1b8f4d9b0d838d1d99669695e4f1624eee663c864b8082bf19e9ee97d9d28`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/serde_core-1.0.230/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/serde_core-1.0.230/LICENSE-MIT)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tubai-proxy.exe`、`tb_caption_fx.pyd`。

## 903. serde_json（Windows 原生媒体与时间轴）— 1.0.157

- 来源为 [crates.io serde_json 1.0.157](https://crates.io/crates/serde_json/1.0.157)，SHA-256 为 `debc07d7854b58dfc9e9b75c1ed833dbc8fa7e5a1458fc0c7e33d217567eb9cc`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/serde_json-1.0.157/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/serde_json-1.0.157/LICENSE-MIT)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tubai-proxy.exe`、`tb_caption_fx.pyd`。

## 904. sha2（Windows 原生媒体与时间轴）— 0.10.9

- 来源为 [crates.io sha2 0.10.9](https://crates.io/crates/sha2/0.10.9)，SHA-256 为 `a7507d819769d01a365ab707794a4084392c824f54a7a6a7862f8c3d0892b283`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/sha2-0.10.9/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/sha2-0.10.9/LICENSE-MIT)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tubai-proxy.exe`。

## 905. simd-adler32（Windows 原生媒体与时间轴）— 0.3.10

- 来源为 [crates.io simd-adler32 0.3.10](https://crates.io/crates/simd-adler32/0.3.10)，SHA-256 为 `3a219298ac11a56ea9a6d2120044824d6f01aeb034955e7af7bc16858527deea`。
- 许可为 MIT。[LICENSE.md](materials/rust-studio-media/simd-adler32-0.3.10/LICENSE.md)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 906. skrifa（Windows 原生媒体与时间轴）— 0.50.0

- 来源为 [crates.io skrifa 0.50.0](https://crates.io/crates/skrifa/0.50.0)，SHA-256 为 `e85ba678a6023a063d0a78c8770f1c166674ef46af13523d05eff67430f79dfe`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/skrifa-0.50.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/skrifa-0.50.0/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 907. smallvec（Windows 原生媒体与时间轴）— 1.16.7

- 来源为 [crates.io smallvec 1.16.7](https://crates.io/crates/smallvec/1.16.7)，SHA-256 为 `a45c9b37f353e2af7d6d19bee9af91fb0c46dec0cdf92fa014e882ee916cb56b`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-media/smallvec-1.16.7/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/smallvec-1.16.7/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 908. spirv（Windows 原生媒体与时间轴）— 0.4.0+sdk-1.4.341.0

- 来源为 [crates.io spirv 0.4.0+sdk-1.4.341.0](https://crates.io/crates/spirv/0.4.0+sdk-1.4.341.0)，SHA-256 为 `d9571ea910ebd84c86af4b3ed27f9dbdc6ad06f17c5f96146b2b671e2976744f`。
- 许可为 Apache-2.0。[apache-2.0.txt](materials/common/apache-2.0.txt)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 909. stable_deref_trait（Windows 原生媒体与时间轴）— 1.2.1

- 来源为 [crates.io stable_deref_trait 1.2.1](https://crates.io/crates/stable_deref_trait/1.2.1)，SHA-256 为 `6ce2be8dc25455e1f91df71bfa12ad37d7af1092ae736f3a6cd0e37bc7810596`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/stable_deref_trait-1.2.1/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/stable_deref_trait-1.2.1/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 910. static_assertions（Windows 原生媒体与时间轴）— 1.1.0

- 来源为 [crates.io static_assertions 1.1.0](https://crates.io/crates/static_assertions/1.1.0)，SHA-256 为 `a2eb9349b6444b326872e140eb1cf5e7c522154d69e7a0ffb0fb81c06b37543f`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust/static_assertions-1.1.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/static_assertions-1.1.0/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 911. strict-num（Windows 原生媒体与时间轴）— 0.1.1

- 来源为 [crates.io strict-num 0.1.1](https://crates.io/crates/strict-num/0.1.1)，SHA-256 为 `6637bab7722d379c8b41ba849228d680cc12d0a45ba1fa2b48f2a30577a06731`。
- 许可为 MIT。[LICENSE](materials/rust/strict-num-0.1.1/LICENSE)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 912. svg_fmt（Windows 原生媒体与时间轴）— 0.4.5

- 来源为 [crates.io svg_fmt 0.4.5](https://crates.io/crates/svg_fmt/0.4.5)，SHA-256 为 `0193cc4331cfd2f3d2011ef287590868599a2f33c3e69bc22c1a3d3acf9e02fb`。
- 许可为 MIT/Apache-2.0。[apache-2.0.txt](materials/common/apache-2.0.txt)
- 使用位置为 `native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`。

## 913. tempfile（Windows 原生媒体与时间轴）— 3.27.0

- 来源为 [crates.io tempfile 3.27.0](https://crates.io/crates/tempfile/3.27.0)，SHA-256 为 `32497e9a4c7b38532efcdebeef879707aa9f794296a4f0244f6f69e9bc8574bd`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-core/tempfile-3.27.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/tempfile-3.27.0/LICENSE-MIT)
- 使用位置为 `native/tubai-proxy.exe`。

## 914. thiserror（Windows 原生媒体与时间轴）— 2.0.24

- 来源为 [crates.io thiserror 2.0.24](https://crates.io/crates/thiserror/2.0.24)，SHA-256 为 `c21300cb2a837045128c2d4c73955e9e85128ad08d789c1b41c24ee1b116d8d6`。
- 许可为 MIT OR Apache-2.0。[LICENSE-APACHE](materials/rust-studio-media/thiserror-2.0.24/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/thiserror-2.0.24/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 915. tiny-skia（Windows 原生媒体与时间轴）— 0.11.4

- 来源为 [crates.io tiny-skia 0.11.4](https://crates.io/crates/tiny-skia/0.11.4)，SHA-256 为 `83d13394d44dae3207b52a326c0c85a8bf87f1541f23b0d143811088497b09ab`。
- 许可为 BSD-3-Clause。[LICENSE](materials/rust/tiny-skia-0.11.4/LICENSE)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 916. tiny-skia-path（Windows 原生媒体与时间轴）— 0.11.4

- 来源为 [crates.io tiny-skia-path 0.11.4](https://crates.io/crates/tiny-skia-path/0.11.4)，SHA-256 为 `9c9e7fc0c2e86a30b117d0462aa261b72b7a99b7ebd7deb3a14ceda95c5bdc93`。
- 许可为 BSD-3-Clause。[LICENSE](materials/rust/tiny-skia-path-0.11.4/LICENSE)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 917. typenum（Windows 原生媒体与时间轴）— 1.20.1

- 来源为 [crates.io typenum 1.20.1](https://crates.io/crates/typenum/1.20.1)，SHA-256 为 `b6f5e870be6c3b371b77fe0ee0bafb859fa4964b4404c27de1d380043c4dda20`。
- 许可为 MIT OR Apache-2.0。[LICENSE](materials/rust-studio-core/typenum-1.20.1/LICENSE) · [LICENSE-APACHE](materials/rust-studio-core/typenum-1.20.1/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-core/typenum-1.20.1/LICENSE-MIT)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tubai-proxy.exe`。

## 918. unicode-bidi（Windows 原生媒体与时间轴）— 0.3.18

- 来源为 [crates.io unicode-bidi 0.3.18](https://crates.io/crates/unicode-bidi/0.3.18)，SHA-256 为 `5c1cb5db39152898a79168971543b1cb5020dff7fe43c8dc468b0885f5e29df5`。
- 许可为 MIT OR Apache-2.0。[COPYRIGHT](materials/rust-studio-media/unicode-bidi-0.3.18/COPYRIGHT) · [LICENSE-APACHE](materials/rust-studio-media/unicode-bidi-0.3.18/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/unicode-bidi-0.3.18/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 919. unicode-ident（Windows 原生媒体与时间轴）— 1.0.27

- 来源为 [crates.io unicode-ident 1.0.27](https://crates.io/crates/unicode-ident/1.0.27)，SHA-256 为 `a2c754d6c33795a1c324727428e5a7dedb5b06195f9890bdbcba760d3e246563`。
- 许可为 (MIT OR Apache-2.0) AND Unicode-3.0。[LICENSE-APACHE](materials/rust/unicode-ident-1.0.27/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/unicode-ident-1.0.27/LICENSE-MIT) · [LICENSE-UNICODE](materials/rust/unicode-ident-1.0.27/LICENSE-UNICODE)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 920. unicode-properties（Windows 原生媒体与时间轴）— 0.1.5

- 来源为 [crates.io unicode-properties 0.1.5](https://crates.io/crates/unicode-properties/0.1.5)，SHA-256 为 `993ad287eb20e8ba755312801cfe1413e0f25d604075863acaddca10b04c1833`。
- 许可为 (MIT OR Apache-2.0) AND Unicode-3.0。[COPYRIGHT](materials/rust-studio-media/unicode-properties-0.1.5/COPYRIGHT) · [LICENSE-APACHE](materials/rust-studio-media/unicode-properties-0.1.5/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/unicode-properties-0.1.5/LICENSE-MIT) · [LICENSE-UNICODE](materials/rust-studio-media/unicode-properties-0.1.5/LICENSE-UNICODE)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 921. unicode-segmentation（Windows 原生媒体与时间轴）— 1.14.0

- 来源为 [crates.io unicode-segmentation 1.14.0](https://crates.io/crates/unicode-segmentation/1.14.0)，SHA-256 为 `8d309bcbf7a8c8c9b320728bfe9b8c49c0f177e26fd5bff47528db4cb7df8ddc`。
- 许可为 MIT OR Apache-2.0。[COPYRIGHT](materials/rust-studio-media/unicode-segmentation-1.14.0/COPYRIGHT) · [LICENSE-APACHE](materials/rust-studio-media/unicode-segmentation-1.14.0/LICENSE-APACHE) · [LICENSE-MIT](materials/rust-studio-media/unicode-segmentation-1.14.0/LICENSE-MIT)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 922. unicode-width（Windows 原生媒体与时间轴）— 0.2.3

- 来源为 [crates.io unicode-width 0.2.3](https://crates.io/crates/unicode-width/0.2.3)，SHA-256 为 `ca718471876992059f251e33aafc334346ada08042b7661dd1fe313a9bced557`。
- 许可为 MIT OR Apache-2.0。[COPYRIGHT](materials/rust/unicode-width-0.2.3/COPYRIGHT) · [LICENSE-APACHE](materials/rust/unicode-width-0.2.3/LICENSE-APACHE) · [LICENSE-MIT](materials/rust/unicode-width-0.2.3/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 923. wgpu（Windows 原生媒体与时间轴）— 31.0.1

- 来源为 [crates.io wgpu 31.0.1](https://crates.io/crates/wgpu/31.0.1)，SHA-256 为 `317ad7329421c30fe5a69a906f730dc07af8a20df6341d9289fcff9af7a9b4cf`。
- 许可为 MIT OR Apache-2.0。[LICENSE.APACHE](materials/rust/wgpu-31.0.1/LICENSE.APACHE) · [LICENSE.MIT](materials/rust/wgpu-31.0.1/LICENSE.MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 924. wgpu-core（Windows 原生媒体与时间轴）— 31.0.1

- 来源为 [crates.io wgpu-core 31.0.1](https://crates.io/crates/wgpu-core/31.0.1)，SHA-256 为 `6db6d9be1e22e62742c9471baaa551f6a24accc60ae49deb1c57e43555072827`。
- 许可为 MIT OR Apache-2.0。[LICENSE.APACHE](materials/rust/wgpu-core-31.0.1/LICENSE.APACHE) · [LICENSE.MIT](materials/rust/wgpu-core-31.0.1/LICENSE.MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 925. wgpu-core-deps-windows（Windows 原生媒体与时间轴）— 31.0.1

- 来源为 [crates.io wgpu-core-deps-windows 31.0.1](https://crates.io/crates/wgpu-core-deps-windows/31.0.1)，SHA-256 为 `e74fbf1552b6da5fde02f849a941b88f3758e739f1a4d28eef9a5bce03b7a0c9`。
- 许可为 MIT OR Apache-2.0。[LICENSE.APACHE](materials/rust/wgpu-core-deps-windows-31.0.1/LICENSE.APACHE) · [LICENSE.MIT](materials/rust/wgpu-core-deps-windows-31.0.1/LICENSE.MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 926. wgpu-hal（Windows 原生媒体与时间轴）— 31.0.1

- 来源为 [crates.io wgpu-hal 31.0.1](https://crates.io/crates/wgpu-hal/31.0.1)，SHA-256 为 `97ba5a341557bbb85a670e1f710ea500d069013d4add5b23eea7548a3755e2db`。
- 许可为 MIT OR Apache-2.0。[LICENSE.APACHE](materials/rust/wgpu-hal-31.0.1/LICENSE.APACHE) · [LICENSE.MIT](materials/rust/wgpu-hal-31.0.1/LICENSE.MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 927. wgpu-naga-bridge（Windows 原生媒体与时间轴）— 31.0.1

- 来源为 [crates.io wgpu-naga-bridge 31.0.1](https://crates.io/crates/wgpu-naga-bridge/31.0.1)，SHA-256 为 `c4f06350741a4f03d1e075819766f5424b5fd5dafa7b3d150db2d1bda3901229`。
- 许可为 MIT OR Apache-2.0。[LICENSE.APACHE](materials/rust/wgpu-naga-bridge-31.0.1/LICENSE.APACHE) · [LICENSE.MIT](materials/rust/wgpu-naga-bridge-31.0.1/LICENSE.MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 928. wgpu-sync（Windows 原生媒体与时间轴）— 31.0.1

- 来源为 [crates.io wgpu-sync 31.0.1](https://crates.io/crates/wgpu-sync/31.0.1)，SHA-256 为 `3d69b34b28350a5c6690d7023ebf72be32c9d1abed381045a0b6bdc067f20ba8`。
- 许可为 MIT OR Apache-2.0。[LICENSE.APACHE](materials/rust/wgpu-sync-31.0.1/LICENSE.APACHE) · [LICENSE.MIT](materials/rust/wgpu-sync-31.0.1/LICENSE.MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 929. wgpu-types（Windows 原生媒体与时间轴）— 31.0.1

- 来源为 [crates.io wgpu-types 31.0.1](https://crates.io/crates/wgpu-types/31.0.1)，SHA-256 为 `0862eb6089dfbf04cf0a669346e700bd80299dba6c523c648b0d3fa57b155878`。
- 许可为 MIT OR Apache-2.0。[LICENSE.APACHE](materials/rust/wgpu-types-31.0.1/LICENSE.APACHE) · [LICENSE.MIT](materials/rust/wgpu-types-31.0.1/LICENSE.MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 930. windows（Windows 原生媒体与时间轴）— 0.62.2

- 来源为 [crates.io windows 0.62.2](https://crates.io/crates/windows/0.62.2)，SHA-256 为 `527fadee13e0c05939a6a05d5bd6eec6cd2e3dbd648b9f8e447c6518133d8580`。
- 许可为 MIT OR Apache-2.0。[license-apache-2.0](materials/rust/windows-0.62.2/license-apache-2.0) · [license-mit](materials/rust/windows-0.62.2/license-mit)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 931. windows-collections（Windows 原生媒体与时间轴）— 0.3.2

- 来源为 [crates.io windows-collections 0.3.2](https://crates.io/crates/windows-collections/0.3.2)，SHA-256 为 `23b2d95af1a8a14a3c7367e1ed4fc9c20e0a26e79551b1454d72583c97cc6610`。
- 许可为 MIT OR Apache-2.0。[license-apache-2.0](materials/rust/windows-collections-0.3.2/license-apache-2.0) · [license-mit](materials/rust/windows-collections-0.3.2/license-mit)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 932. windows-core（Windows 原生媒体与时间轴）— 0.62.2

- 来源为 [crates.io windows-core 0.62.2](https://crates.io/crates/windows-core/0.62.2)，SHA-256 为 `b8e83a14d34d0623b51dce9581199302a221863196a1dde71a7663a4c2be9deb`。
- 许可为 MIT OR Apache-2.0。[license-apache-2.0](materials/rust/windows-core-0.62.2/license-apache-2.0) · [license-mit](materials/rust/windows-core-0.62.2/license-mit)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 933. windows-future（Windows 原生媒体与时间轴）— 0.3.2

- 来源为 [crates.io windows-future 0.3.2](https://crates.io/crates/windows-future/0.3.2)，SHA-256 为 `e1d6f90251fe18a279739e78025bd6ddc52a7e22f921070ccdc67dde84c605cb`。
- 许可为 MIT OR Apache-2.0。[license-apache-2.0](materials/rust/windows-future-0.3.2/license-apache-2.0) · [license-mit](materials/rust/windows-future-0.3.2/license-mit)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 934. windows-link（Windows 原生媒体与时间轴）— 0.2.1

- 来源为 [crates.io windows-link 0.2.1](https://crates.io/crates/windows-link/0.2.1)，SHA-256 为 `f0805222e57f7521d6a62e36fa9163bc891acd422f971defe97d64e70d0a4fe5`。
- 许可为 MIT OR Apache-2.0。[license-apache-2.0](materials/rust-studio-core/windows-link-0.2.1/license-apache-2.0) · [license-mit](materials/rust-studio-core/windows-link-0.2.1/license-mit)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`native/tubai-proxy.exe`、`tb_caption_fx.pyd`。

## 935. windows-numerics（Windows 原生媒体与时间轴）— 0.3.1

- 来源为 [crates.io windows-numerics 0.3.1](https://crates.io/crates/windows-numerics/0.3.1)，SHA-256 为 `6e2e40844ac143cdb44aead537bbf727de9b044e107a0f1220392177d15b0f26`。
- 许可为 MIT OR Apache-2.0。[license-apache-2.0](materials/rust/windows-numerics-0.3.1/license-apache-2.0) · [license-mit](materials/rust/windows-numerics-0.3.1/license-mit)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 936. windows-result（Windows 原生媒体与时间轴）— 0.4.1

- 来源为 [crates.io windows-result 0.4.1](https://crates.io/crates/windows-result/0.4.1)，SHA-256 为 `7781fa89eaf60850ac3d2da7af8e5242a5ea78d1a11c49bf2910bb5a73853eb5`。
- 许可为 MIT OR Apache-2.0。[license-apache-2.0](materials/rust/windows-result-0.4.1/license-apache-2.0) · [license-mit](materials/rust/windows-result-0.4.1/license-mit)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 937. windows-strings（Windows 原生媒体与时间轴）— 0.5.1

- 来源为 [crates.io windows-strings 0.5.1](https://crates.io/crates/windows-strings/0.5.1)，SHA-256 为 `7837d08f69c77cf6b07689544538e017c1bfcf57e34b4c0ff58e6c2cd3b37091`。
- 许可为 MIT OR Apache-2.0。[license-apache-2.0](materials/rust/windows-strings-0.5.1/license-apache-2.0) · [license-mit](materials/rust/windows-strings-0.5.1/license-mit)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 938. windows-sys（Windows 原生媒体与时间轴）— 0.61.2

- 来源为 [crates.io windows-sys 0.61.2](https://crates.io/crates/windows-sys/0.61.2)，SHA-256 为 `ae137229bcbd6cdf0f7b80a31df61766145077ddf49416a728b02cb3921ff3fc`。
- 许可为 MIT OR Apache-2.0。[license-apache-2.0](materials/rust-studio-core/windows-sys-0.61.2/license-apache-2.0) · [license-mit](materials/rust-studio-core/windows-sys-0.61.2/license-mit)
- 使用位置为 `native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`native/tubai-proxy.exe`。

## 939. windows-threading（Windows 原生媒体与时间轴）— 0.2.1

- 来源为 [crates.io windows-threading 0.2.1](https://crates.io/crates/windows-threading/0.2.1)，SHA-256 为 `3949bd5b99cafdf1c7ca86b43ca564028dfe27d66958f2470940f73d86d75b37`。
- 许可为 MIT OR Apache-2.0。[license-apache-2.0](materials/rust/windows-threading-0.2.1/license-apache-2.0) · [license-mit](materials/rust/windows-threading-0.2.1/license-mit)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 940. yoke（Windows 原生媒体与时间轴）— 0.8.4

- 来源为 [crates.io yoke 0.8.4](https://crates.io/crates/yoke/0.8.4)，SHA-256 为 `417ef3fcf6c300b7dbd25c85531a746931c02ad536f3cf4786ed1e88223340b3`。
- 许可为 Unicode-3.0。[LICENSE](materials/rust/yoke-0.8.4/LICENSE)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 941. zerocopy（Windows 原生媒体与时间轴）— 0.8.66

- 来源为 [crates.io zerocopy 0.8.66](https://crates.io/crates/zerocopy/0.8.66)，SHA-256 为 `cba8a86aee14fc8cc6c208af60854b3d4ab7185a9a369a12c648faa2716ff42a`。
- 许可为 BSD-2-Clause OR Apache-2.0 OR MIT。[LICENSE-APACHE](materials/rust/zerocopy-0.8.66/LICENSE-APACHE) · [LICENSE-BSD](materials/rust/zerocopy-0.8.66/LICENSE-BSD) · [LICENSE-MIT](materials/rust/zerocopy-0.8.66/LICENSE-MIT)
- 使用位置为 `native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tb_timeline_canvas/artifacts/tb_timeline_canvas.cp310-win_amd64.pyd`、`tb_caption_fx.pyd`。

## 942. zerofrom（Windows 原生媒体与时间轴）— 0.1.8

- 来源为 [crates.io zerofrom 0.1.8](https://crates.io/crates/zerofrom/0.1.8)，SHA-256 为 `0ec05a11813ea801ff6d75110ad09cd0824ddba17dfe17128ea0d5f68e6c5272`。
- 许可为 Unicode-3.0。[LICENSE](materials/rust/zerofrom-0.1.8/LICENSE)
- 使用位置为 `native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`tb_caption_fx.pyd`。

## 943. zmij（Windows 原生媒体与时间轴）— 1.0.23

- 来源为 [crates.io zmij 1.0.23](https://crates.io/crates/zmij/1.0.23)，SHA-256 为 `29666d0abbfad1e3dc4dcf6144730dd3a3ab225bbbdac83319345b1b44ccfc1b`。
- 许可为 MIT。[LICENSE-MIT](materials/rust-studio-core/zmij-1.0.23/LICENSE-MIT)
- 使用位置为 `native/libtwobyte_cut_plan.rlib`、`native/tb_hevc_worker.exe`、`native/tb_media_export.exe`、`native/tb_media_runtime.dll`、`native/tb_playback.pyd`、`native/tubai-proxy.exe`、`tb_caption_fx.pyd`。

## 944. NVIDIA nvEncodeAPI.h — n13.0.19.1

[上游头文件](https://github.com/FFmpeg/nv-codec-headers/blob/n13.0.19.1/include/ffnvcodec/nvEncodeAPI.h)，Copyright (c) 2010-2024 NVIDIA Corporation。[MIT 许可原文](materials/rust-studio-media/nv-codec-headers-n13.0.19.1/LICENSE.txt)。本地仅移除末尾一个换行符。
