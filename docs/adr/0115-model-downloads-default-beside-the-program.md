# 0115 新安装的模型默认下载到程序所在文件夹

日期：2026-10-14　状态：采用（2026-10-14 16:19 进日常 r10）

## 背景

- 用户要求：下载模型的位置最好跟随用户放程序的地方，而不是默认 C 盘，否则以后要搬很麻烦。
- 现状：没有登记过模型目录、也找不到已有模型时，`runtime_paths._pick_model_root` 默认 `%LOCALAPPDATA%\2ByteASR\Models`。安装版的默认安装目录虽然也在 C 盘（`{localappdata}\Programs\2ByteASR`），但安装页可以改到别的盘；Lite / Portable 解压到哪里都行。模型（十几 GB）却始终落在 C 盘的隐藏目录。
- 设置 → 存储与缓存早已能改“模型下载目录”，但新用户第一次下载时不知道。

## 决定

1. **Windows 上的新安装默认 `<程序文件夹>\models`。** 只在这几种情况下仍用 `%LOCALAPPDATA%\2ByteASR\Models`：macOS（程序包里不放权重）、隔离测试根（`TWOBYTEASR_TEST_ROOT`）、源码检出里的 `dist\<程序>`（开发用，每次日常替换都会整个换掉），以及程序文件夹写不进去时（真实写入一个临时文件来判断，不猜权限）。
2. **优先级不变**：环境变量 → 已登记且存在的目录 → 已有完整模型的位置 → 新默认。已有模型一律原地继续使用，不复制、不搬动。
3. **唯一的迁移**：已登记的目录正好是旧默认 `%LOCALAPPDATA%\2ByteASR\Models` 且里面没有任何文件（连下载一半的文件都没有）时，重新按新默认选择。里面有任何文件就保持。
4. 这样做是安全的，因为安装器与程序内更新都不会删除程序文件夹里后来生成的文件（`installer/2ByteASR-frozen.iss`：“Models, projects and per-user settings created later are intentionally retained”；更新只替换清单内的程序文件）。

## 影响

- 新用户把程序装在 D 盘，模型也在 D 盘；搬家时整个文件夹一起搬。
- 运行环境（`%LOCALAPPDATA%\2ByteASR\runtimes`，每套几 GB）这次没有跟着改：它们的路径写在虚拟环境内部，搬动会失效，需要单独设计。
- 已经在 C 盘下载过模型的用户不受影响；想换盘仍用设置里的“模型下载目录”（新下载去新目录，旧模型原地可用）。
- 测试：`tests/test_p8a_runtime_paths.py` 新增 4 项（新安装、空旧默认迁移、有文件不迁移、用户选择与开发 dist 不改、隔离根不改）。
