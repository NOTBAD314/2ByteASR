# 0129 运行环境跟随程序文件夹；模型和运行环境可在应用里移到其他磁盘

日期：2026-10-17　状态：采用（源码，未打包）　补充：2026-10-14 模型跟随程序文件夹（`runtime_paths._program_model_root`）、[0125](0125-runtime-storage-automatic-cleanup.md)

## 背景

- 用户反馈 C 盘被占满。运行环境（uv、私有 Python、`main`／`moss` 等 venv 各约 5 GB、下载缓存）固定在 `%LOCALAPPDATA%\2ByteASR\runtimes`；Setup 默认也装在 C 盘，模型跟着程序一起在 C 盘。
- 唯一的改法是环境变量 `2BYTEASR_USER_DATA_ROOT`，会连设置和词库一起改，用户不会用。
- 用 junction 把 `runtimes` 指到别的盘不行：存储清理与运行环境维护要求路径的每一层都不是链接，会拒绝维护。
- venv 不是“复制就能用”的：`pyvenv.cfg` 的 `home`、uv 的版本目录 junction、`registry.json` 都记绝对路径。

## 决定

1. **运行环境根只有一个来源** `runtime_paths.managed_runtime_root()`。`registry.json`、`download-cache`、`bootstrap.lock`、`tools`、`python` 与各角色 venv 都在这个根下。决定顺序：
   1. 环境变量 `2BYTEASR_RUNTIME_ROOT`（应用把它传给下载脚本；测试与验收可用）；
   2. `runtime_paths.json` 已登记的 `runtime_root`（即使磁盘暂时不在也不改，不会悄悄回到 C 盘重新下载）；
   3. 旧位置 `%LOCALAPPDATA%\2ByteASR\runtimes` 已有运行环境（`registry.json`、`tools`、`python` 或角色目录）——升级用户原地继续用；
   4. 程序文件夹 `<程序>\runtimes`：仅 Windows 打包版、不在隔离测试根、不是 `<checkout>\dist` 开发版、程序文件夹实际可写；
   5. 其余情况 `%LOCALAPPDATA%\2ByteASR\runtimes`。
   启动时连同模型位置写进 `runtime_paths.json`，以后不再自动变化。
2. **应用内移动**（应用设置 → 存储，「移到其他位置…」，只在 Windows）：用户选一个文件夹，运行环境放进它的 `runtimes`、模型放进它的 `models`。
   - 开始前拒绝：识别／下载／安装／导出进行中、有进程正从运行环境运行、目标在旧位置里面（或反过来）、目标子文件夹已有内容、目标路径经过链接、目标不是本机 NTFS 磁盘、空间不够（不同磁盘时按实际占用、硬链接只算一次，另留 1 GiB）。
   - 同一磁盘直接改名；不同磁盘逐文件复制，保留硬链接与内部 junction，可随时取消。
   - 只改新位置的文件：`pyvenv.cfg`、`Scripts` 里的文本脚本、uv 启动器（`Scripts\*.exe`，包括 `python.exe`／`pythonw.exe`）PE 资源 `UV_PYTHON_PATH` 里的解释器路径、`registry.json`、junction 目标；然后 `runtime_paths.json` 的 `runtime_root`／`model_root`、`model-readiness` 回执里的路径、模型分离记录。改名模式记下原内容以便写回；启动器在副本上改资源后整体替换，不就地改写（硬链接不受影响）。
   - 切换后先确认每个搬过的解释器能启动，`sys.prefix` 在新位置，**实际运行的程序文件与 Python DLL（`GetModuleFileNameW`）也在新位置**——`sys.prefix`／`base_prefix` 按 `pyvenv.cfg` 算，旧副本还在时，没改好的启动器会悄悄启动旧的 python.exe（2026-10-17 打包检查发现）。有部署契约的角色再跑现有环境探测，移动前通过的移动后也必须通过。全部通过才删旧位置；否则还原配置、删掉新位置的副本，旧的不动。
   - 模型只搬依赖清单里的模型文件夹、`.twobyteasr-models.json` 与 `.downloads`；模型位置里别的文件不动（模型位置可能被设成整个磁盘）。
   - 运行环境与模型分别提交：一边失败只还原那一边，并如实说明。
3. **Setup 目录页**说明模型和运行环境放在程序旁、需要几 GB 到几十 GB，C 盘剩余少于 40 GB 时提醒换磁盘。仍是 `PrivilegesRequired=lowest`。

## 影响

- 新装用户（打包版、程序文件夹可写）的运行环境不再进 `%LOCALAPPDATA%`；老用户不变，除非自己点「移到其他位置…」。
- `runtime_paths.json` 新增 `runtime_root`；旧版本程序读到会忽略。回退到旧版本时，它仍找 `%LOCALAPPDATA%\2ByteASR\runtimes`：已移走或新装在程序旁的运行环境对旧版本不可见，需要重新准备（模型同理，旧版本仍会按已登记位置找到）。
- Setup 与应用内更新只增删自己清单上的文件，不碰 `<程序>\runtimes`、`<程序>\models`；卸载也保留它们。
- uv 0.11 的 venv 里，`Scripts\python.exe`／`pythonw.exe` 和控制台启动器（如 `accelerate.exe`）都是 uv 启动器，解释器的绝对路径写在 PE 资源 `RT_RCDATA`／`UV_PYTHON_PATH`（UTF-8）里，不看 `pyvenv.cfg`。程序每次启动运行环境都经过 `python.exe`，所以移动必须改写它们（2026-10-17 晚更正：最初版本以为“程序从不调用、不改写”，打包检查发现移动后启动不了）。以后 uv 若改变启动器格式，移动后的程序文件检查会让移动失败并还原，而不是留下坏掉的运行环境。
- 代码：`runtime_paths`（`managed_runtime_root`、`RuntimePaths.runtime_root`）、`system/runtime_registry`、`system/runtime_download_cache`、`local_models/model_runtime_cleanup`、`storage/storage_service`、`storage/storage_ui`、新 `storage/storage_relocation`、`scripts/install_managed_backend.py`、`scripts/setup_managed_backend.ps1`、`local_models/model_workshop`（下载进程环境变量）、`installer/2ByteASR-frozen.iss`、`test_isolation`。
- 计划与证据：[2026-10-17-runtime-and-model-location](../exec-plans/active/2026-10-17-runtime-and-model-location.md)。
