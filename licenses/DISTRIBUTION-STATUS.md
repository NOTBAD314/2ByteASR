# 本次第三方资源与再分发状态

本文件记录 0.2.6-test.2 的发布核查，不能作为上游授权书。

- Node.js v24.13.0：`node-LICENSE.txt` 来自该版本官方 GitHub LICENSE，包含内置依赖通知。
- Python、PySide6/Qt、QtAwesome、其他冻结依赖：构建时从实际安装分发的 dist-info 提取原始许可证到 `licenses/python/`，清单记录构建环境版本。该清单是构建环境清单，不表示其中全部运行库已冻结。
- 80 个离线 wheels：原 wheel 的 METADATA/许可保持原样，文件及上游 SHA256 见 `wheels/model_wheels.json`。
- 字体：Source Han Sans、Cubic11、Smiley Sans、ZCOOL 的原始 OFL 在 `assets/fonts/`；renderer 的字体副本沿用这些许可。
- MOSS / FireRed 随包源码：原项目 LICENSE 保留在 `third_party/`，具体提交见 `dependencies.lock.json`。模型权重不在安装包。
- renderer 的 npm 包：保持原包 LICENSE/NOTICE；实际 Remotion 4.0.513 采用其自定义 Free/Company License，个人/小组织适用性与成品软件再分发范围需要发行方确认，不能把它称为 MIT 或无条件免费。
- FFmpeg 9.0 gyan essentials 实际带 `--enable-gpl --enable-version3`；mpv 0.41.0 的实际构建含其 FFmpeg/编码器等依赖。GPL 文本与 mpv 版权说明已附；当前未取得这些具体二进制及全部相关依赖的完整对应源码/构建材料，因此**公开二进制再分发门尚未通过**。不以普通上游首页或只附 GPL 文本替代对应源码义务。
- Qt LGPL 动态 DLL 可以由用户替换；不能删去许可证或禁止为调试修改而进行的逆向工程。具体版本对应源码取得方式及部署材料仍需与最终发行清单核对。
- 未发现可用代码签名证书；不要声称安装包已签名。

公开上传前应关闭上述对应源码和 Remotion 授权范围核查。当前安装包用于本地安装/验收，不能凭本文件声称全部再分发条件已满足。

官方依据：<https://ffmpeg.org/legal.html>、<https://github.com/mpv-player/mpv/blob/master/Copyright>、<https://doc.qt.io/qtforpython-6/licenses.html>、随包 `renderer/node_modules/remotion/LICENSE.md`。
