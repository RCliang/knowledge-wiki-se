---
name: order-service
description: 订单核心服务（OMS）的架构职责、核心接口契约、Redis 缓存演进与超时口径冲突；查询下单链路先读此页
aliases: ["订单服务", "OMS", "order-svc"]
metadata:
  type: service
---
## 职责与边界
- 负责主站下单、状态机流转与履约单拆单，由 [[trade-team]] 维护，Owner 为张伟。[source: design-order-v2 | as-of: 2026-03-15]

## 接口与契约
- 核心创建接口 `POST /api/v2/orders`，必传字段 `idempotency_key`（UUID，24h 幂等窗口）、`sku_list`、`buyer_id`；重复提交返回错误码 `ORD_409_DUPLICATE`。[source: design-order-v2 | as-of: 2026-03-15]
- 异步消费 [[payment-service]] 发出的 `payment.succeeded` 事件推进订单至 `PAID` 状态。[source: design-order-v2 | as-of: 2026-03-15]
- 同步调用 [[inventory-service]] 的 `POST /internal/inventory/reserve` 预占库存。[source: design-order-v2 | as-of: 2026-03-15]

## 关键决策与演进
- 订单热点缓存方案 was Redis 单机主从 until 2026-04-10, per design-order-v2；架构评审会决定改为 Redis Cluster（16 分片）以规避大促单节点写瓶颈，并否决了本地缓存方案（原因：多实例状态强一致难保证）。[source: meeting-arch-2026-04-10 | as-of: 2026-04-10]

## 指标与冲突
- 压测基线（预发 4C8G × 8 实例）：下单峰值 12,000 QPS，P99 延迟 85ms。[source: design-order-v2 | as-of: 2026-03-15]
- CONFLICT: prd-order-v2 (2026-03-10) 要求支付回调超时自动关单时间为 30 分钟；design-order-v2 (2026-03-15) 中延迟队列配置 `order.close_timeout_sec=900`（15 分钟）。PRD 与方案设计口径不一致，待确认。[source: prd-order-v2 | as-of: 2026-03-10] [source: design-order-v2 | as-of: 2026-03-15]

## 风险与技术债
- 下游 [[inventory-service]] 扣减库存无降级开关，异常时会阻塞主下单链路，详见 escalations.md。[source: meeting-arch-2026-04-10 | as-of: 2026-04-10]
