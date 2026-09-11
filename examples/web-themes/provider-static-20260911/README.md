# 三份静态候选

历史负面样本。用户在2026-09-11明确把三份稿全部评为3/10，全部拒绝，不进入正面偏好库，不再用于当前候选选择。

旧Grok稿做过一次本地改动，原始规格仍保留。本文后面的旧助手评分仅为历史证据，不代表用户认可或Provider排名；统一规格及渲染结构不足以评判Provider审美。当前自由创作路径见ADR-0026。

## 1. 琥珀舷刃

grok_account / grok-4.6 · 仅当前稿件的助手视觉评价，用户未评分。

[静态HTML](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/grok-open-keel/game.html) · [可导入主题](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/grok-open-keel/theme.json) · [DesignSpec](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/grok-open-keel/spec.json)

全图：

![琥珀舷刃全图](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/grok-open-keel/game.png)

1:1细节（1728×216原生截图）：

![琥珀舷刃细节](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/grok-open-keel/detail-1to1.png)

## 2. 潮汐压印舷签

codex_cli / CLI default (runtime name unavailable) · 仅当前稿件的助手视觉评价，用户未评分。

[静态HTML](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/codex-jade-ticket/game.html) · [可导入主题](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/codex-jade-ticket/theme.json) · [DesignSpec](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/codex-jade-ticket/spec.json)

全图：

![潮汐压印舷签全图](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/codex-jade-ticket/game.png)

1:1细节（1728×216原生截图）：

![潮汐压印舷签细节](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/codex-jade-ticket/detail-1to1.png)

## 3. 压印票根-温玉琥珀

antigravity / gemini-3.8-flash-high · 仅当前稿件的助手视觉评价，用户未评分。

[静态HTML](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/agy-warm-amber/game.html) · [可导入主题](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/agy-warm-amber/theme.json) · [DesignSpec](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/agy-warm-amber/spec.json)

全图：

![压印票根-温玉琥珀全图](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/agy-warm-amber/game.png)

1:1细节（1728×216原生截图）：

![压印票根-温玉琥珀细节](C:/Users/12/Desktop/2ByteASR/examples/web-themes/provider-static-20260911/agy-warm-amber/detail-1to1.png)

## 稳定性与审美分开记录

| Provider | 首token | 总耗时 | 返回/JSON/schema | 浏览器 | 字体/层级/主题/融合/缩小/动画潜力 |
|---|---:|---:|---|---|---|
| antigravity | 30.42s | 32.91s | 1/1 | 通过 | 7.9/7.7/7.2/8/8.4/7.6 |
| codex_cli | 19.47s | 20.42s | 1/1 | 通过 | 8.2/8/7.6/8.2/8.2/7.8 |
| deepseek | 未记录 | 41.62s | 1/1 | 未完成 | 未渲染，不评分 |
| grok_account | 73.02s | 80.42s | 1/1 | 通过 | 8.5/8.1/7.8/8/8/8.2 |

只记录本次样本，不据此宣称模型长期最稳定或审美最好。所有候选用户评分为空。

[完整Provider证据](./provider-results.json) · [候选身份和单次改进记录](./manifest.json)。Grok的第一名主题另经过真实Studio保存重开及3秒生产导出；其它两份只有浏览器静态验收，不能称全部通过Studio和成片。

DeepSeek请求数特别说明：1次应用调用内部产生了2次设计HTTP请求（SSE→整段回退，均HTTP200），另有1次readiness探针。不可把应用调用数冒充底层请求数；本轮没有手动重发其试稿。
