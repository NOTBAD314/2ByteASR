# ADR-0004 Qt offscreen 测试与分层验收策略

- 状态：Accepted（多轮事故教训固化）
- 影响范围：全部 PySide6 测试与 UI/视觉验收

## 背景

Qt 测试在 CI/无头环境曾出现：字体枚举触发 GDI abort 导致 pytest 整体 127 闪退；
`test_studio_ui.py` 顺序执行时 GDI 句柄耗尽崩溃（0xC0000409，单文件运行通过）；
offscreen 下模态对话框挂死；合成测试全绿但用户在真实窗口看到的位置/样式错误
（Qt 侧集合 ≠ mpv 渲染集合）。

## 决策

分层验收，各层回答不同问题：

1. **语义/逻辑层（pytest，offscreen）**：所有 PySide6 测试文件统一
   `os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")`；不在测试中枚举系统字体（GDI abort 源）；
   测试 patch 目标必须指向**拥有该属性的模块**（studio 拆分后符号分散在各模块）。
2. **Headed 像素层（scripts/verify_*_headed*.py）**：真实 Windows 窗口 + 像素探针/差分
   （`overlay_diff_probe.py`、`pixel_ab_audio_headed.py` 模式），固定 `QT_SCALE_FACTOR`，
   隔离 `LOCALAPPDATA` 到临时目录。UI 位置/样式/动效的"用户会看到什么"结论只能来自这层。
3. **打包层（EXE 进程内审计）**：frozen 形态问题在 frozen 形态验证——EXE argv 自动开跑 +
  `p9a_r*_packaged_audit` 式内嵌审计模块；开发环境复现不了 DLL/路径/依赖门问题。

## 后果

- "测试全绿"不构成 UI 正确性结论；宣称 UI 修复必须注明验证层。
- 顺序崩溃类问题（GDI）按 KNOWN_ISSUES 处理，不为通过 CI 而删测试。
- 新的 headed 验收脚本放 `scripts/`，命名 `verify_<主题>[_headed].py`，产物写 `tmp/`。

## 证据

- `tests/test_p25_3e.py` 等（offscreen 约定开头两行）
- `scripts/verify_p25_3e_windows.py`（headed 模式样板）
- 归档报告：P8C-R3（GDI abort 根因）、P9A-R1（打包进程内审计）、P24B（像素差分 probe 法）
