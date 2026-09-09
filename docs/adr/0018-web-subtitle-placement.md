# ADR-0018：Web字幕位置由宿主独立拥有

状态：已实现，2026-09-10；Studio真实拖动与成片验收仍在当前活计划。

## 问题
画布拖动写入cue.transform.position_x/y，VisualCueSnapshot正确保留位置，但LIVE worker只接收theme/text/duration，Remotion WebThemeCue也未接收layout。因此播放和导出丢弃位置，并非所有复位都由作者CSS覆盖造成。

## 决策
使用subtitle-placement → theme-motion → wt-scope/wt-cue。宿主placement在归一化视频坐标中保存目标及原始锚点、缩放、旋转；原主题的内部布局和动画在内层保持。宿主inline important固定transform/animation/transition，主题keyframes不能夺取位置。新增cue.transform.web_placement为现有扩展字典中的可选字段；旧像素位置按原PlayRes和原样式锚点只读解析，不重写主题。

VisualCueSnapshot.layout.webPlacement是LIVE与Remotion共同边界。LIVE同主题的换字/位置用live_text更新，placement属于内容身份，不导致整页重载；迟到内容仍由原generation拒收。HTML档案使用同一运行时，并附placement.json；原主题身份JSON保持可导入。一次拖动由原SetCueFieldsCommand同时保存位置和placement，Undo/Redo仍为单条事务。

## 当前证据
test_web_placement 4项通过；scripts/verify_web_placement_frames.py的真实Chromium三位置×五时点、重启动画及Remotion静帧15门通过，产物tmp/visible-playback-v2/placement/20260910-003352。此证据不替代Studio真实鼠标、保存重开与实际MOV帧验证，也不代表新主题审美验收。
