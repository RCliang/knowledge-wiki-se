---
name: design-order-v2
description: design-order-v2 中记录的订单服务压测基线与超时配置指标
---
- 下单峰值 QPS | 12,000 QPS | 预发 4C8G × 8 实例压测基线 | 2026-03-15 | [source: design-order-v2]
- 下单 P99 延迟 | 85 ms | 预发 4C8G × 8 实例压测基线 | 2026-03-15 | [source: design-order-v2]
- 幂等窗口 | 24 小时 | idempotency_key 去重窗口 | 2026-03-15 | [source: design-order-v2]
