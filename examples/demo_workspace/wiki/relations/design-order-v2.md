---
name: design-order-v2
description: design-order-v2 中记录的服务调用与团队归属关系
---
- [[trade-team]] | 负责维护 | [[order-service]] | valid_from=2026-03-15 | valid_to=open | [source: design-order-v2]
- [[order-service]] | 同步调用预占库存 | [[inventory-service]] | valid_from=2026-03-15 | valid_to=open | [source: design-order-v2]
- [[order-service]] | 异步消费 payment.succeeded | [[payment-service]] | valid_from=2026-03-15 | valid_to=open | [source: design-order-v2]
