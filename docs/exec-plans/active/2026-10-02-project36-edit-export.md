# 工程36：E字幕目标与WinError206导出

## Goal
修复剪辑工程按E编辑错误字幕，以及静态字幕过多导致Windows无法启动FFmpeg的问题，交付经过验证的本地程序。

## Non-goals
不改变字幕/工程/settings数据契约，不写用户工程、配置、识别结果或源素材，不处理旧active计划的其他功能，不发布远端版本。

## Acceptance criteria
- E按当前播放画面的工程时间选择字幕；深源剪辑、第二剪辑段、变速/重复段正确，已有输入框保留事务身份。
- 至少179条不同静态字幕的生产导出成功，完整解码及字幕边界检查通过；原超长命令复现WinError206。
- 预览、非零区间、直接视频图、取消与输出发布契约保持。
- 源码Qt回归、headed实际E交互和独立冻结程序同场景通过；用户原数据哈希不变。
- PROJECT_STATE/Studio架构同步，修复增量单独保全，计划结项。

## Current state
工作区已有191个tracked修改及大量untracked。本轮基线和index保存在tmp/project36-repair-20261002/baseline及git-index.patch。只读工程36原文件没有字幕，识别结果另查；其两段分别源631157→1208323、1238998→1283282，对应工程0→577166、577166→621450。

## Tasks
- [x] 读取现状、保护基线和原工程只读副本。
- [x] 修复E的源→工程时间转换，回归深源/重复/倍率。
- [x] 静态字幕filtergraph落文件并缩短临时输入路径，复现旧失败、验证179条成片。
- [ ] headed/冻结验证、本地交付、文档同步及增量提交。

## Verification strategy
每文件offscreen pytest；tmp隔离设置、工程和输出；私有Windows桌面正常入口及真实Qt按键/播放器；冻结Build Truth和进程内审计分列。不以合成测试代替用户工程全片或人工听感。

## Findings
- E直接把presentation_media_ms传给timeline域cue索引；mapped播放中该值仍是素材时间。截图工程439400ms对应源1070557ms，后者超过工程尾621450ms，会错误选中末条字幕。
- static_caption_export把每条PNG绝对路径及overlay表达式塞进命令。Windows进程创建阶段可因完整命令超限报206，与截图的短输出文件名无关。

## Decisions
沿用既有source_to_timeline及活动段身份映射；不引入独立编辑时钟。FFmpeg临时graph在预览追加后才写UTF-8文件，临时PNG使用工作目录相对名，其余输入保持绝对路径。

## Blockers
尚无；实际识别结果副本和冻结交付待定位/验证。

## Progress
- 2026-10-02：根因定位，原工程副本和工作区基线保全。
- 源码19条播放头目标回归通过；179条不同静态字幕的普通/直接图+实时预览两路实际编码均成功，360帧完整回读，每帧字幕像素成立，旧命令均实际复现WinError206。相关梯度/高级渲染/非零区间等30条通过，专项3条通过。
- 本机FFmpeg9已移除filter_complex_script，实际试验拒绝该旧参数；改用文件参数-/filter_complex，两路实际成片通过。网页文档工具不可用，结论来自锁定随包FFmpeg实际执行。
