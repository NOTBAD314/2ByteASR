# 開發與測試：在本機跑起來、測試、打包

2026-11-29。默认走源码开发、定向验证和必要的增量构建。Windows Setup、正式发行构建、改版本、换入日常 EXE／BAT、改 CURRENT、安装／升级／卸载／回退测试及 GitHub／GitCode Release 上传，均须有用户对本次操作的明确授权。已安装版本由用户决定何时更换或回退。功能与性能验收以源码运行结果为准。

2026-11-29 起，依 [AGENTS.md](../AGENTS.md) 採最小充分驗證。六小時與兩小時實際耐久及等價大量重複已取消為任何交付門檻，歷史數據繼續保存。先驗明源碼、配置及依賴範圍，再重用已有證據。長工程採首、中、尾和密集段抽查。隔離安裝、換入日常及公開發布各自判斷。

最後整理：2026-10-15。這份文件只放開發者需要的指令與注意事項；架構見 [架構導覽](../ARCHITECTURE.md)，找程式碼見 [程式碼地圖](CODE_MAP.md)，各種驗收的完整做法見 [檢查方法](VERIFICATION.md)。

## 必要環境

- Windows 10/11 x64；圖形介面用 Python 3.10 + PySide6（版本鎖在 `requirements-main.txt` 與 `dependencies.lock.json`）。
- 主要開發環境是倉庫裡的 `.venv-main`。第一次準備：

  ```powershell
  .\setup_environment.bat
  ```

  也可以手動建立：`uv venv .venv-main --python 3.10`，再 `uv pip install --python .venv-main\Scripts\python.exe -r requirements-main.txt`。
- `requirements-main.txt` 刻意不含 PyTorch 與各辨識引擎。本機模型在各自的 Python 環境執行（MOSS 用 `.venv-moss`，其他角色由程式登記在 `%LOCALAPPDATA%\2ByteASR\runtimes\registry.json`），需要時從程式裡的模型工坊準備，或執行 `download_models.bat`。
- 隨附工具放在不入庫的 `tools/`（ffmpeg、mpv、node）；Remotion 渲染需要 `renderer/node_modules`。

## 從原始碼啟動

```powershell
.\.venv-main\Scripts\python.exe quick_start.py
```

或雙擊 `2ByteASR.bat`（有打包好的 `dist\2ByteASR` 時它會優先啟動打包版）。

**不要碰你自己的日常資料**：開發時想用乾淨的設定與工程，先把使用者資料指到別處再啟動：

```powershell
$env:LOCALAPPDATA = "$PWD\tmp\dev-data\local"
$env:2BYTEASR_USER_DATA_ROOT = "$PWD\tmp\dev-data\local"
.\.venv-main\Scripts\python.exe quick_start.py
```

（在 Git Bash 裡 `export 2BYTEASR_...` 會失敗，因為變數名以數字開頭；改用 `env 2BYTEASR_USER_DATA_ROOT=... <指令>`。）

常用的特殊啟動方式（都在 `quick_start.py` 的 `main()` 處理）：

| 參數 | 用途 |
| --- | --- |
| `--mcp-stdio` | 以本機 MCP 伺服器模式執行，不開視窗 |
| `--data-roots-inspect` | 印出資料目錄判斷結果，不開視窗 |
| `--playback-audit`、`--runtime-fixes-audit` 等 | 驗收腳本，見 [acceptance/README.md](../twobyteasr/acceptance/README.md) |

## 測試

遵守 [AGENTS.md](../AGENTS.md) 的 2026-11-29 驗證預算。優先重用同源且相關的證據，只跑本次改動涉及的最小回歸。單項最多 10 分鐘、常規單輪累計原則上最多 20 分鐘。長工程只抽測開頭、中段、尾端和密集剪點。超時要終止本次測試擁有的子程序。

測試全部離線、不需要模型與 GPU。`tests/conftest.py` 會自動把使用者資料、設定、金鑰與 `grok`／`codex` 等帳號工具指到 `tmp/pytest-user-data/`，不會讀寫你真正的 `%LOCALAPPDATA%\2ByteASR`。

- 跑單一測試檔（建議，離線防護最完整）：

  ```powershell
  .\.venv-main\Scripts\python.exe scripts\isolated_pytest.py tests\test_studio_timing.py
  ```

- 跑全部（每個檔案獨立一個程序，結果與每檔 JUnit 寫進新的 `tmp/tests-*` 資料夾）：

  ```powershell
  .\run_tests.bat
  ```

  約 700 個測試檔，請不要用單一 pytest 程序一次跑完：大量 Qt 測試在同一程序裡會耗盡 Windows GDI 資源而閃退（見 [檢查方法](VERIFICATION.md)）。

- Qt 測試一律 `QT_QPA_PLATFORM=offscreen`。offscreen 通過不代表畫面正確；畫面相關改動要用 `scripts/verify_*_headed.py` 在真實視窗檢查。
- `tests/test_package_layout.py` 檢查套件結構規則（根目錄不放新模組、子套件 `__init__.py` 不 import、產品碼不在模組層級 import 驗收腳本等），新增模組時若它失敗，照訊息把模組放到對的資料夾。
- 目前共享開發樹本來就有一批失敗的測試（其他工作在進行中、已知問題）。判斷自己有沒有弄壞東西，要在同一環境比較改動前後「失敗的測試名稱」，不要只看通過數。

## 新增模組放哪裡

1. 先看 [套件地圖](../twobyteasr/README.md)，放進功能對應的資料夾；畫面和規則可以在同一個功能資料夾裡。
2. 套件內部用相對 import（`from ..projects.studio_project import ...`），不要改 `sys.path`。
3. 子套件的 `__init__.py` 只寫說明，不要在裡面 import 東西。
4. 只在驗收時用的程式放 `acceptance/`，產品碼只能在函式裡、驗收開關打開時 import 它。
5. 會被模型 worker 或 PowerShell 直接載入的模組才放 `twobyteasr/` 根目錄，而且只能用標準函式庫。

手上有按舊平鋪路徑寫的程式（例如其他分支的修改），用：

```powershell
.\.venv-main\Scripts\python.exe -X utf8 scripts\module_moves.py rewrite <檔案…>
.\.venv-main\Scripts\python.exe -X utf8 scripts\module_moves.py check
```

## 经授权的打包与发行

- **Windows 日常建置**：`scripts\build_desktop_exe.ps1 -Clean`，輸出到 `dist\2ByteASR`。驗證候選版本時請改用獨立輸出目錄（例如直接執行 PyInstaller 並指定 `--distpath`、`--workpath` 到 `build\<名稱>\`），不要覆蓋自己日常使用的 `dist\2ByteASR`。
- **PyInstaller 設定**：`packaging/2byteasr_main.spec`。入口是 `quick_start.py`；模型 worker 會複製到安裝目錄與 `workers/`；`twobyteasr` 原始碼另外按資料夾結構完整複製一份，給外部 Python 環境 import。
- **正式發布**：`scripts/release_pipeline.py`（`freeze`、`finish`、`feed`、`sources`、`upload`、`verify-public`、`gitcode` 等子命令）與 `installer/2ByteASR-frozen.iss`；流程見 [發布說明](../RELEASING.md)。
- **macOS（實驗）**：`packaging/macos/2byteasr_macos.spec`，入口 `scripts/macos_launch.py`，由 GitHub Actions `.github/workflows/macos-experimental.yml` 在 Mac 上建置；見 [macOS 部署](deployment/macos-experimental.zh-CN.md)。
- 打包後的驗收要在打包程式內執行（Build Truth），只在原始碼通過不算數；見 [檢查方法](VERIFICATION.md)。

## 文件

改了現況或近期變化後，依 [寫作約定](WRITING_GUIDE.md) 更新文件，並重建目錄：

```powershell
python -X utf8 scripts/document_library.py build
python -X utf8 scripts/document_library.py check
```
