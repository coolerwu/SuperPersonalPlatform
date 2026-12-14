# 05: 自助注册：CIMD 与 DCR

**What to build:** 平台之外的客户端可以自助登记：CIMD 客户端以 HTTPS 元数据文档作为 client_id，平台抓取后用于同意页与 redirect 校验；DCR 客户端通过注册端点拿到随机 client_id。两条路与预注册客户端走同一个同意流程、受同一套 scope 约束；CIMD 抓取有 SSRF 防护与缓存，DCR 有频率上限。

**Blocked by:** 03.

**Status:** done

- [x] CIMD：仅接受 https client_id；DNS 解析后拒绝内网、环回、链路本地地址；不跟随重定向；64 KiB 上限、5 秒超时；结果缓存 1 小时；失败按 invalid_client 拒绝
- [x] DCR：接受 redirect_uris 与 client_name，校验后发放随机 client_id 并持久化；每 IP 每分钟 10 次上限
- [x] 两种注册都能完成一次完整授权；同意页正确显示其名称与 redirect 主机
- [x] 测试覆盖 CIMD 抓取成功/缓存/失败/SSRF 拒绝（mock 网络）与 DCR 注册/限流
