## 风险与冲突摘要
1. [P0] 订单超时自动关单时间口径冲突（30 分钟 vs 15 分钟）— [[order-service]]
2. [P0] 下游库存预占接口缺少降级开关，异常将阻塞主下单链路 — [[inventory-service]] / [[order-service]]
3. [P1] 支付回调 Webhook 最大重试次数不一致（5 次 vs 3 次）— [[payment-service]]

---

### 1. 订单超时自动关单时间冲突
- **为何重要**：直接影响用户支付转化率与库存锁定释放时长，上线前必须拉齐产品与研发口径。
- CONFLICT: prd-order-v2 (2026-03-10) 要求未支付 30 分钟后自动关单；design-order-v2 (2026-03-15) 配置 `order.close_timeout_sec=900`（15 分钟）。[source: prd-order-v2 | as-of: 2026-03-10] [source: design-order-v2 | as-of: 2026-03-15]

### 2. 库存预占无降级开关风险
- **为何重要**：[[inventory-service]] 抖动会同步拖垮 [[order-service]] 下单主链路，大促存在雪崩风险。[source: meeting-arch-2026-04-10 | as-of: 2026-04-10]

### 3. 支付回调重试次数冲突
- **为何重要**：弱网场景下重试不足可能导致订单状态延迟或丢单。
- CONFLICT: prd-order-v2 (2026-03-10) 要求支付回调重试不少于 5 次；design-order-v2 (2026-03-15) 配置 `payment.webhook.max_retries=3`。[source: prd-order-v2 | as-of: 2026-03-10] [source: design-order-v2 | as-of: 2026-03-15]
