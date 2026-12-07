---
name: payment-service
description: 支付服务，负责支付成功事件发布与 Webhook 回调重试；查询支付回调契约先读此页
aliases: ["支付服务", "PayService"]
metadata:
  type: service
---
## 接口与事件
- 支付完成后向消息总线发布 `payment.succeeded` 事件，供 [[order-service]] 消费并推进订单状态至 `PAID`。[source: design-order-v2 | as-of: 2026-03-15]

## 口径冲突
- CONFLICT: prd-order-v2 (2026-03-10) 要求支付回调重试次数不少于 5 次（指数退避）；design-order-v2 (2026-03-15) 中配置 `payment.webhook.max_retries=3`。双方口径不一致，需研发与产品确认。[source: prd-order-v2 | as-of: 2026-03-10] [source: design-order-v2 | as-of: 2026-03-15]
