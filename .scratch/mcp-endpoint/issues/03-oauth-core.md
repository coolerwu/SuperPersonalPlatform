# 03: OAuth 核心：预注册客户端的授权码全流程

**What to build:** 功能启用后，平台对外提供授权服务器元数据与受保护资源元数据；未登录访问同意页先回登录再跳回；同意页显示客户端名称与 redirect 主机，按读、写、删除三档勾选 scope；授权码配合 PKCE S256 与 `resource` 参数换到 1 小时 access token 与 30 天 refresh token。用户视角：预注册客户端从浏览器走完同意，脚本用授权码换到可用的 Bearer。

**Blocked by:** 01.

**Status:** done

- [x] 授权服务器元数据与受保护资源元数据齐全，issuer 与 resource 一致，`code_challenge_methods_supported` 只含 S256；未启用时这些路由 404
- [x] 同意页：未登录 302 到登录页并带 `next` 回跳（只接受站内相对路径）；显示客户端自报名称与 redirect 主机；三档勾选默认读 + 写
- [x] 授权码 60 秒有效、单次使用；PKCE 错误、redirect 不匹配、resource 不匹配、缺参均按 OAuth 错误拒绝
- [x] token 端点支持 authorization_code，返回 access / refresh / scope；拒绝重复使用授权码
- [x] 状态中记录授权与令牌哈希；access token 校验可用于后续网关
- [x] 测试覆盖完整流程与每条拒绝路径
