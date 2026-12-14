# 04: 令牌生命周期：refresh 轮换、撤销与失效

**What to build:** 客户端能用 refresh token 续期，且旧 refresh 用后立即作废；设置页的已授权客户端列表显示名称、授予 scope 与时间，可逐个撤销，撤销后调用与续期都失败；关闭功能或修改公网基址会让所有既有令牌失效；token 端点有频率上限。

**Blocked by:** 03.

**Status:** done

- [x] refresh grant 可用，轮换发放新 access + refresh，旧 refresh 立即失效；旧 access 也作废
- [x] 按客户端撤销：删除其授权与全部令牌；撤销后 access 401、refresh 失败
- [x] 关闭开关、修改公网基址：既有令牌全部失效，状态清空
- [x] token 端点按客户端限流，超限返回 429
- [x] 设置页已授权列表变真实：名称、scope、时间、撤销按钮；撤销后列表即时更新
- [x] 测试覆盖轮换、撤销、失效规则与限流
