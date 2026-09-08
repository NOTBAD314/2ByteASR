# ADR-0010：运行期主题样式由窗口持有

状态：Accepted，2026-09-08。

## 决策
Fusion只安装一次；不能用QStyleSheetStyle代理的空objectName判断底层样式。QApplication只拥有Palette和固定空样式标记，完整主题QSS由独立窗口继承根拥有。Show事件在新窗口首帧前安装当前主题，已有组件局部QSS保持更高优先级。2026-09-08第69次修订由Polish改为Show：临时parentless控件不会真的展示，提前为其安装/撤下整窗QSS形成反复样式遍历；源码首窗测量15.1s→9.6s，菜单/独立窗和收养回归通过。

Studio/工坊等隐藏页延后局部样式刷新到Show事件；可见页立即更新。注册图标与自绘调色板仍跟随主题。主题不触发工程数据重新加载。

2026-09-08复查补充：暂时无父级的控件被布局收养时，ParentChange 必须撤掉由根过滤器安装的完整 QSS，仅恢复其原有局部定制；真正独立窗口继续持有主题。已创建菜单通过 aboutToShow/Show 按主题键刷新，不能依赖 visible-only 遍历。自绘时间轴的 palette 注册项必须与应用 THEMES 完整对应。

## 证据与限制
3642控件真实主窗口的有采样开销测量：原主题切换5.6–5.8秒，修改后布局收敛1.56–1.78秒。QApplication.setStyleSheet的全缓存+后代重复遍历是主要热点。证据tmp/theme-track-playback/theme-final/。此证据不代表冻结包或真人验收；完整本轮验收记录见活计划。
