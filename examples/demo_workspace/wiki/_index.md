## 阅读指引
- [[order-service]] — 订单核心服务（OMS）接口契约、Redis 架构演进与关单超时冲突
- [[payment-service]] — 支付服务事件流与 Webhook 重试次数冲突
- [[inventory-service]] — 库存预占服务及无降级开关阻塞风险
- escalations.md — 跨文档口径冲突与高优技术风险清单

## 核心服务 (entities)
- [[order-service]] — 订单核心服务（OMS），负责主站下单、状态机流转与履约拆单
- [[payment-service]] — 支付服务，负责支付回调事件发布与重试投递
- [[inventory-service]] — 库存服务，提供下单同步预占库存能力

## 团队 (entities)
- [[trade-team]] — 交易中台团队，负责订单与支付核心链路维护

## 关系、指标与待澄清
- [[design-order-v2]] — 订单服务依赖关系与压测基线（relations/design-order-v2.md、metrics/design-order-v2.md）
- [[meeting-arch-2026-04-10]] — 2026-04-10 架构评审未决问题（open_questions/meeting-arch-2026-04-10.md）
