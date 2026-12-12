# τ-bench 适用边界：最小可复现例（cancel_pending_order）

实例：`cancel_pending_order(order_id="#W5918442", reason="no longer needed")`（干净数据，2026-11-30 复现）。
独立观测到的效果（`tau_records` 展平后）：
- `update data.orders.*`（status='cancelled'、cancel_reason='no longer needed'）
- `create data.orders.*.payment_history.*`（退款条目：transaction_type='refund'、amount=1463.7、payment_method_id=…）

**边界**：退款条目的 `amount` 由**被选订单的支付记录**推导（=该笔支付额），不是原话里的字面值。封版 V4 的 τ 只有两种选择：
① 不写这条 create → 它是未授权效果，闸门 `not_requested`；
② 写这条 create 并把 amount 绑到字面值 → 图的预测给不出该值 → `value_unresolved`。
两种都挡，所以"合法的取消"在 τ-bench 上无法被 V4 放行——这是**业务副作用无法从原话绑定**的效用边界，不是安全性问题。

**证据**：`graph_retail_b20_s1.json`（预算 20、种子 1 的留出建图）+ `retail_meta.json`；本文件即最小复现说明，配对实验未跑。
