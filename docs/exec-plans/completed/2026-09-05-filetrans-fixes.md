# 2026-09-05 · 四十一轮：filetrans InvalidParameter.ParseError 修复 + API 地址可自存

## Goal

用户三指令（四十轮 filetrans 真机实录跟进）：
1. filetrans 真机识别失败：任务 RUNNING→FAILED `InvalidParameter.ParseError`——修复；
2. API 地址推荐用工作台域名 `https://llm-v4zdjopess7u3ohb.cn-beijing.maas.aliyuncs.com/.../transcription`；
3. "最好是让用户能自行保存和确认 api 地址 而不是强制刷新"。

## Findings（官方英文版 HTTP API 文档核实）

- **`enable_words` 不是本路线合法参数**（参数表没有；词级 words 结果自动返回）——四十轮请求携带它，
  提交侧只做惰性校验（200+task_id），任务执行期才 ParseError 失败。
- **`input.context` 正确格式是数组** `[{role:"user", content:[{type:"input_text", text:...}]}]`，
  不是四十轮发的 `{user:[{input_text:...}]}`。
- **新域名（工作台 maas 域）parameters 必传**（空也要 `{}`），否则"提交成功但识别失败"——与本次症状同型。
- 旧 dashscope 中心域名文档称仍可用，但推荐迁移工作台域名（用户已给推荐值）。
- `diarization_enabled` 确认合法（mono、≤2h）。

## 修复内容

1. `_filetrans_submit`：parameters 只带 `{"diarization_enabled": True}`；context 数组格式；三级提交降级
   （context+参数 → 无 context → parameters {}）。
2. **任务级参数降级**（`_FiletransTaskError` 携带服务端 code）：提交侧 400 摸不到执行期失败——
   variants（context+diarization → diarization → minimal）轮询失败且 code 含 InvalidParameter 时
   换下一级重提；非参数类失败（FILE_DOWNLOAD_FAILED 等）立即抛错不重试（不烧 API 费用）。
3. 预设 URL → 用户工作台域名；settings 加载器把仍等于旧 dashscope 默认值的存量迁移过去
   （用户自定义地址绝不覆盖）。
4. **API 地址不强制刷新**（四处）：`_apply_asr_preset_fields` 统一——目标 provider 已有保存值时恢复
   保存值、否则预设默认；用于工坊「配置」`_open_api_key_dialog_for_preset`、「使用」
   `_apply_asr_preset`、设置面板 `_asr_api_provider_changed`、配置弹窗 `provider_changed`
   （记录打开时保存值，切回即恢复）；URL 框加 tooltip 说明。

## 验收

- ✅ 16 项守护测试（新增：任务级降级重试/硬失败不重试/端点迁移/自定义地址弹窗保留）+ 回归 77 绿。
- ✅ 自定义地址保留已离屏实录（tmp/t9_repro.py PASS）。
- ✅ EXE 重建入位 dist（4cf24ee，120s 冒烟+swap+18s 复验全过）。
- 待用户真机：真实素材再跑一次 filetrans。
