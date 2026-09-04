# 2026-09-04 CLI 登录态管线全覆盖 + 模型发现预设错位修复

## Goal

用户实测三项反馈（新 EXE，识别管线侧）：

1. **缺密钥提示只在识别快结束时出现**（截图弹窗：`字幕校对模型缺少 API 密钥。请展开 AI 模型与密钥后填写。`），
   t=0 云端预检（2026-09-03 轮）没有拦住。
2. **Grok / Gemini（Antigravity）登录态确认可用、可调用，但识别管线仍无法走完 AI 断句**；
   目前只有 API Key（HTTP）配置能正常断句。
3. **选 DeepSeek 预设点"刷新模型"，拉到的不是 deepseek-v4-flash/pro 而是 grok4.6 系列模型**。

## 根因（Findings）

- **RC1（反馈 1+2，致命）**：`twobyteasr/domain_terms.py::discover_global_domain_term_mappings`
  （联网全局术语表决，`polish_subtitles` 开头、识别收尾阶段执行，需勾选"术语增强"）**无条件走 HTTP**：
  `validate_endpoint(endpoint, "字幕校对模型")` + `post_chat_completion(...)`。
  CLI 传输（grok_account / antigravity）下 HTTP 端点没有 API 密钥 → 直接 RuntimeError →
  整轮转写在收尾作废。t=0 预检校验的是 CLI 会话（通过），所以"开头不报、结尾炸"。
  2026-09-03 轮只把 polish 主体与 grouping 接到了 provider broker，**漏掉了 domain_terms**。
- **RC2（同族，质量降级）**：`subtitle_core.py::validate_grouping_boundaries_with_llm`
  （断句第二轮"只移竖线"校验）同样纯 HTTP。有 try/except 兜底不会炸，但 CLI 登录用户下
  该轮**每次静默跳过**（`grouping_validate_skip`），断句质量降级。
- **RC3（反馈 3）**：`twobyteasr/ui.py::EndpointEditor._provider_settings()` 给
  `ProviderModelDiscoveryWorker` 构造的是**裸平铺 dict**（只有 `{stage}_transport/provider/...`，
  无 `ai_service`、无 `polish_provider`）。`transport_for_stage` → `get_active_service` 的
  迁移路径读 `polish_provider`；**group 编辑器（全文断句模型，stage="group"）下该键缺失 →
  回落默认 `grok_account`** → 模型发现打到 Grok CLI，返回 grok 系列模型并整体替换下拉框。
  同文件的 `_cli_settings()`（连接测试/登录）早已用"live settings + activate_ai_service 覆盖层"
  的正确姿势，`_provider_settings()` 没跟上。

## Non-goals

- 不改 CLI 传输的搜索能力（domain_terms 的 enable_search extra_body 仍仅 HTTP/bailian 有效；
  CLI 输出仍受既有本地安全门：confidence=high + 真实可回访 URL 核验 + 读音距离）。
- 不动 Provider Profile / 密钥存储 / settings schema。
- 不动 Studio AI 面板的探测链路（studio_ai_flow 走 bind(runtime_settings)+commit 后探测，无此 bug）。

## Acceptance criteria

1. CLI 传输（grok_cli/antigravity_cli）下 `discover_global_domain_term_mappings` 走
   provider broker（`provider.complete(stage="domain_terms")`），**不再触发**
   `validate_endpoint`（不再出现"缺少 API 密钥"弹窗路径）；HTTP 路径行为不变。
2. CLI 传输下 `validate_grouping_boundaries_with_llm` 走 provider broker；HTTP 路径行为不变。
3. 全文断句模型编辑器选 DeepSeek 预设点"刷新模型"：discovery settings 解析出的 transport
   必须是所选服务的 spec transport（openai_compatible），**不再是 grok_cli**。
4. 新增守护测试全绿；相关回归套件绿；t=0 预检行为不回退。

## Tasks

- [x] T1 根因定位（domain_terms / grouping 二轮 / _provider_settings 三处）
- [x] T2 domain_terms 接 CLI/HTTP 分派（对齐 polishing.py 既有模式）
- [x] T3 validate_grouping_boundaries_with_llm 接 CLI/HTTP 分派
- [x] T4 `_provider_settings()` 改为 `_cli_settings()` 同款覆盖层（activate_ai_service + 平铺键覆写）
- [x] T5 守护测试：CLI 分派×2 + HTTP 行为不变 + 模型发现 overlay 解析
- [x] T6 回归：test_cloud_preflight_and_fusion_speed.py 等相关套件
- [x] T7 PROJECT_STATE 更新 + 提交

## Decisions

- domain_terms 的 CLI 调用沿用 polish 的参数形态（temperature=0.0、json_object、
  structured retry 由 complete 内部处理），`stage="domain_terms"` 便于 trace 区分；
  max_tokens=4096 / timeout 与 HTTP 分支同值。
- `_provider_settings()` 与 `_cli_settings()` 保持同构（activate 后再覆写平铺键），
  未来两处合一的风险记录在此，不在本轮扩大。
- 修 1 完成后 t=0 预检自动覆盖 domain_terms（同 polish 端点+同传输分派），无需改预检本体。

## Progress

- 全部任务完成；守护测试 5 项新增（tests/test_cli_login_pipeline_coverage.py），
  回归 test_cloud_preflight_and_fusion_speed.py 全绿。
