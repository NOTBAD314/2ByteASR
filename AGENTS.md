# AGENTS.md — 2ByteASR 工作规则

每个 Agent 开工都会整份读入本文件，所以这里只放三样：代码检查不了的规则、检查命令、去哪里看。上限 6 KB，日期段落不能写进来，`scripts/repo_rules.py` 会拦。

## 项目

2ByteASR（兔白字幕）：本地字幕软件，以 Windows 为主（Python 3.10 + PySide6 + mpv + Remotion），另有实验性 Mac 版。视频 → 语音识别与说话人 → 断句和时间轴 → 字幕工作台编辑 → SRT / 剪映文稿 / 压制成片。

## 开工先做

1. 找到日常源码树：检出根目录 `sources/CURRENT.json` 的 `repository_relative` 指的那棵（在树里运行 `python -X utf8 scripts/repo_rules.py where` 会打印它）。在那棵树里读、改、跑命令，本文件里的路径都相对那棵树；检出根目录的 `twobyteasr/` 和 `docs/` 是旧副本。搜内容用 `git grep`，找文件用 `git ls-files`（要含新文件就加 `--untracked`／`-co --exclude-standard`）：Z: 是网络盘，同样的搜索 `git grep` 约 0.5 秒，`grep -r` 约 10 秒，`find` 约 6 秒。
2. 读[当前状态](docs/PROJECT_STATE.md)（一页）。
3. 按任务再读：[待办](docs/TASKS.md)、`docs/exec-plans/active/` 里相关的计划（旧计划先核对最后进展，不当成现在的承诺）、[程式碼地圖](docs/CODE_MAP.md)、[套件地圖](twobyteasr/README.md)、[架构导览](ARCHITECTURE.md)与 `docs/architecture/`、[已知问题](docs/KNOWN_ISSUES.md)、[检查方法](docs/VERIFICATION.md)、[开发和测试](docs/DEVELOPMENT.md)。
4. `docs/history/`、`docs/reports/archive/`、`docs/exec-plans/completed/` 是历史：用搜索查，不通读。旧记录写「坏了」「修好了」都不代表现在。

说法冲突时：能跑的行为和测试 > 当前代码 > 当前状态 > 架构文档 > 计划 > ADR > 历史。

## 交付前跑

- `python -X utf8 scripts/repo_rules.py check`：文档体积、重复段落、换行符被整份改写、临时文件入库、报告位置、计划命名、目录过期。文档超限时用 `rotate`，它把最旧的日期段落原样移到 `docs/history/journal/`。
- `tests/test_package_layout.py`：模块放哪个子套件、哪一层不能 import 哪一层、`app/ui.py` 不再加类。失败信息会说怎么改。
- `tests/test_repo_rules.py`：把第一条放进测试。
- 改过文档：`python -X utf8 scripts/document_library.py build`。
- 测试怎么跑（每个文件单独进程、离屏、真实窗口脚本）见[开发和测试](docs/DEVELOPMENT.md)。

## 要自己判断的规则

**授权。** 本机 BUG 修复（含性能或行为退化）默认在功能与性能验证通过后直接打包进日常。合入当前日常，保留完整前版和回退，验收候选后换入日常 EXE，验证原入口并同步 `sources/CURRENT.json`。用户当次指定只改源码或暂缓换入时照办。其他任务换入日常或写该指针、改 BAT、生成 Windows Setup、做正式发行构建、改版本号、做安装／升级／卸载／回退测试、上传 GitHub 或 GitCode Release，仍须用户对当次操作明确授权。公开发布先 GitCode 上传并核验、再 GitHub，顺序和发布说明写法照 [RELEASING.md](RELEASING.md)。

**验证预算。** 取最短能覆盖风险的检查：一轮测试合计不超过 20 分钟，单项不超过 10 分钟，子进程要有超时和清理。未经用户明确授权不做两小时以上的测试，也不用并行、多进程或拆分凑出等价的长测；旧计划里更长的要求作废。长工程用模拟数据，抽首、中、尾和密集段各播 10–30 秒，只复测受改动影响的部分。已有的有效证据直接复用。原生崩溃、数据丢失、错误播放、工程损坏的风险仍要验证。

**完成的标准。** 相关测试跑过；界面改动在真实窗口看过（离屏测试通过不算）；逐条核对验收标准；没验证的写「未验证」。没有证据不说「已修复」。

**不要碰。** `reports/`、`2ByteASR Projects/`、`%LOCALAPPDATA%\2ByteASR` 是用户数据。识别结果格式、`.2byteasr` 工程格式、设置格式是用户数据约定，任务没有明说就不改。不根据旧报告回滚现在的实现，先验证现状。文档任务里发现的代码问题记到已知问题或计划，不顺手大修。

**共用工作树。** 别的会话可能同时在改同一棵树：`git add` 按文件名加，提交前看 `git diff --cached --stat`，不 stash、不 reset 别人的修改。每做完一个能验证的里程碑就提交，不让工作区堆几百个未提交文件。

## 写在哪里

| 内容 | 位置 |
| --- | --- |
| 这次交付的日期段落 | `docs/RECENT_CHANGES.md` 顶部，照[白话写作约定](docs/WRITING_GUIDE.md)：日期、前后变化、用户影响、实际检查、剩余事项 |
| 现在的情况变了 | 改 `docs/PROJECT_STATE.md` 里对应的段落，不往上追加 |
| 超过 3 处有意义改动的任务 | 先写 `docs/exec-plans/active/日期-主题.md`（目标、不做什么、验收标准、现状、任务、发现、决定、阻碍、进展），边做边更新，做完移到 `completed/` |
| 实现怎么工作 | 改 `docs/architecture/` 里对应的段落，不加日期小节 |
| 长期的边界、归属、协议 | `docs/adr/` |
| 必须原样保留的调查、测量、迁移证据 | `docs/reports/archive/`，并在 `INDEX.md` 加一行；其他结论不另写报告 |
| 临时文件 | 检出根目录 `tmp/任务名/`，结案时清理；`sources/` 只放源码树和指向它们的清单 |
