# 雪坡探看

2026-09-10 的 Grok 4.6 字幕生成流程样例。主字体为得意黑，正文构成斜雪坡，熊在末字上方探身；[DESIGN.md](DESIGN.md) 记录生成前约束与三轮定向修订。它不是用户已经认可的成品，也不是旧“雪绒刹停”的改色。

`theme.json` 是可导入的主题数据。静态 HTML/CSS 与有限 MotionSpec 分开；HTML、Studio LIVE、Remotion 共用 `renderer/src/webThemeMotion.js`，只有一条 paused GSAP 时间线。入场 320 ms、出场 180 ms，短 cue 压缩动作并保留至少 65% 阅读时间。动画后的透明 MOV 不带游戏声音。

从仓库根目录验证：

```powershell
.venv-main/Scripts/python.exe scripts/verify_motion_spec.py --theme examples/web-themes/snow-slope-look/theme.json --output tmp/theme-review
.venv-main/Scripts/python.exe scripts/verify_motion_video.py tmp/theme-review
.venv-main/Scripts/python.exe scripts/verify_theme_hyperframes.py examples/web-themes/snow-slope-look/theme.json tmp/theme-hyperframes
hyperframes check tmp/theme-hyperframes --at '0.02,0.1,0.2,0.5,1.5,2.9,3' --snapshots --json
```

完整验证口径、实际截图、原片播放瓶颈和打包门禁在 `docs/exec-plans/active/2026-09-10-progressive-filmstrip-v2-theme-runtime.md`。仅源码示例通过验证不代表新 EXE 已交付。

字体由应用的可信资产层加载，主题不能选择外部 URL。得意黑来自 atelier-anchor/smiley-sans v2.0.1；思源黑体 Medium 为缺字回退。字体和 OFL 许可证在 `assets/fonts` 与 `renderer/public/fonts`，两处字节一致。HTML 内嵌字库，Remotion 读取同一离线文件。
