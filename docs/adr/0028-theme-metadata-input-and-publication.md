# ADR-0028：主题元数据输入边界与发布校验

日期：2026-09-12。状态：已采用，正常入口与冻结验收见当日活动计划。

## 背景

请求 `fbbc674ba397498e8d0d0c91ba017d81` 的 DeepSeek V4 Pro 原始结果是 fenced JSON，三份 `generated_source` 都多包一层 `WebTheme`。每份内层实际有合法 `name`。旧适配器直接把外层包装传给 `WebThemeDocument.from_dict`，在读取视觉字段之前抛出“主题缺少 name”。历史诊断保留五个调用栈帧，未保存完整格式化 traceback，不能将本次重放栈称为历史全文。

此前 `name` 被 `str(value or '')` 强转并静默截断至 80 字，既误拒绝兼容形状，也可接受容器字符串。正式样式库虽然原子替换文件，却没有在写入前检查关联主题的完整结构；重命名只改库显示项，未同步主题显示名。

## 决策

1. `theme_metadata.normalize_theme_input` 是 Provider、导入和旧数据迁移共用的输入边界。仅接受主题对象或独占的 `{WebTheme: object}` 包装，拒绝混合包装；`theme_name`、`display_name`、`title` 只在此处迁移，内部只使用 `name`。
2. 规范主题具备稳定 `id` 与 1–80 字、去首尾空白的单行 `name`。容器、null、数字、控制字符和超长名称明确拒绝，不强转、不截断。旧主题缺 `id` 时，以规范视觉内容确定性派生并保存；重命名及修改现有主题保留身份。沿用 WebTheme v1 和现有工程/settings schema。
3. 生成端向所有 Provider 发送同一个明确要求 `generated_source.name` 的完整交付 JSON Schema 与对象示例。已配置 DeepSeek 的 chat 传输实际使用 `response_format=json_object`，完整 schema 通过提示与本地验证落实，不宣称服务端 strict schema；支持 Responses 的路径才传递其结构化 schema。保留原可用传输。Provider 返回依旧不可信，必须经过本地共同验证。
4. 只有缺失/空字符串的名称可恢复。先迁移合法别名；先验证其余主题结构，再针对全部缺名候选发出一次仅包含路径/身份的 metadata repair。结果只接收路径和名称，重复、未知路径、坏类型或过期/取消结果不应用。失败后生成含请求摘要与唯一后缀的可编辑 `AI主题-…`，记录 `name_fallback_applied`。不改颜色、字体、HTML、CSS、动画或作者效果。
5. 保存不进行名称补救。正式库保存和档案发布前必须有合法 name，并重新执行完整主题/recipe 校验。档案仍采用 staging、JSON/HTML 重读与原子 rename；渲染校验之后、发布之前再重读，防止后置步骤丢失名称或改动内容。失败保留原正式文件并清理本次临时文件。
6. 库中 WebTheme 的重命名同步 style、recipe、webTheme 三处显示名，保留 theme id 和所有视觉数据。错误包含字段路径与恢复建议，既有 request/generation/operation 所有权继续拦截迟到UI结果。

## 影响和验证

新增 id 会使首次规范化的旧主题内容 hash 更新；对已经规范化或已保存 id 的对象，后续验证不会再派生身份，相应缓存键稳定。不重写用户原文件。原始无 id payload 若仍驻留工程，会在不同 cue 的冷准备中重复确定性求出相同 id；这发生在 caption-prepare 后台任务，结果由 PlaybackCaptionCache 重用，不会因同一主题反复求值而产生不同缓存键。当前首次 `validate()` 经 `to_dict()` 存在一次冷路径重复哈希，可独立简化，本轮不作为播放每 tick 负担处理。已有工程 recipe 规范化代码位于 `visible_cues()` 返回之后、当前不可达；本轮记录此既有问题，不扩展修改该工程边界。

正常播放的 `_prepared_caption_snapshot` 在存在 revision store 时只读取 PlaybackCaptionCache；视觉 snapshot、主题校验、页面编译及主题 JSON/hash 在冷准备后台线程完成。无 revision store 的轻量测试控制器仍使用同步兼容路径。作者视觉字节继续由现有适配器及像素链核验。完整历史 raw 与当前重放、安全摘要以及红/绿测试分别记录，不能以解析函数通过代替正常 UI 生成、应用、保存和重开，也不能以源码测试推断最终 EXE。

定向测试覆盖合法/缺失/空白/别名/坏类型名称、包装、JSON/fenced JSON/JSONL、一次修复、重复/迟到/取消、唯一回退、原子发布、保存丢失与重命名。结果、真实入口及冻结验证状态由 `docs/exec-plans/active/2026-09-12-name-playhead-receipt.md` 维护。
