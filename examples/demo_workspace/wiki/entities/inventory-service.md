---
name: inventory-service
description: 库存服务，负责下单时的库存同步预占；存在无降级开关的高优风险
aliases: ["库存服务"]
metadata:
  type: service
---
## 接口与依赖
- 提供内部接口 `POST /internal/inventory/reserve`，由 [[order-service]] 在下单链路同步调用预占库存。[source: design-order-v2 | as-of: 2026-03-15]

## 风险与技术债
- 当前无熔断/降级开关，接口抖动或超时将直接阻塞 [[order-service]] 主下单链路，需在 Q2 压测前补齐降级方案（负责人：张伟）。[source: meeting-arch-2026-04-10 | as-of: 2026-04-10]
