# 验收证据

每个场景包含正常入口结果与启动记录；daily附实际launcher/GUI退出回执。原始失败和诊断仍在tmp/window-proofread-daily-20261009，未把失败样本删除。

- [headed-final-source-r11](./headed-final-source-r11/result.json)：70门，正常退出0，原件SHA保持。
- [compact-source-r1](./compact-source-r1/result.json)：43门，正常退出0，原件SHA保持。
- [window-frozen-r1](./window-frozen-r1/result.json)：70门，正常退出0，原件SHA保持。
- [compact-frozen-r1](./compact-frozen-r1/result.json)：43门，正常退出0，原件SHA保持。
- [cover-frozen-r1](./cover-frozen-r1/result.json)：15门，正常退出0，原件SHA保持。
- [window-daily-r1](./window-daily-r1/result.json)：70门，正常退出0，原件SHA保持。
- [compact-daily-r1](./compact-daily-r1/result.json)：43门，正常退出0，原件SHA保持。
- [cover-daily-r1](./cover-daily-r1/result.json)：15门，正常退出0，原件SHA保持。

固定源码与构建日志在../source-fixed与../build-evidence；BuildTruth实际程序1144原文件/601编译模块无差异。daily-install-verified保存新17,443文件/旧17,426文件及根入口核对结论；完整逐SHA清单保留于仓库tmp/daily-before.json与daily-stage-check.json。tests-r1与tests-final保留相关回归及3条旧夹具基线失败。
