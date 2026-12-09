# Outlook 绑定邮箱自动配置转发规则

> 目标：用户在 MailKit 绑定 Outlook / Microsoft 365 邮箱时，不再手动进邮箱设置转发，
> 而是通过 Microsoft 官方 OAuth 授权，由服务端自动在收件箱创建转发规则。
>
> 没有 Azure 应用、或学校限制用户同意时，见
> [alternative-forwarding-setup.md](alternative-forwarding-setup.md) 中的手动 /
> Graph Explorer / PowerShell 等替代方案。

## 与「Graph 委派权限方案」的关系

本实现就是委派权限方案：

- 只申请 **委托权限（Delegated Permission）**：
  `offline_access`、`User.Read`、`MailboxSettings.ReadWrite`；
- 不申请任何应用程序权限，不使用 client secret；
- 调用 Graph `POST /me/mailFolders/inbox/messageRules`，
  `actions.forwardTo` 转发到中心邮箱；
- `MICROSOFT_CLIENT_ID` 是 Azure 应用的**公开标识**，任何 OAuth 流程
  （包括委派授权码和设备码）都必须携带，**不是客户端密钥**。

唯一差异是授权入口：本实现使用 OAuth 2.0 设备码流程，而不是浏览器回调的
授权码流程；令牌仍然是用户本人同意的委派令牌，权限与规则效果一致。

## 为什么使用设备码而不是授权码回调

微信小程序无法直接打开任意外部网页：

- `web-view` 需要 HTTPS 域名并加入小程序业务域名，Microsoft 登录页无法加入；
- 当前服务器为 HTTP 公网 IP，Azure 授权码回调也要求 HTTPS（localhost 除外）。

因此采用 OAuth 2.0 **设备码流程（Device Code Flow，RFC 8628）**：

1. 小程序请求服务端发起授权；
2. 服务端向 Microsoft 申请设备码，返回用户码；
3. 小程序展示用户码，用户复制链接到浏览器打开并同意；
4. 小程序轮询服务端；服务端用设备码换取令牌并创建规则。

令牌只在服务端流转，小程序拿不到 access token / refresh token。
如果后续具备 HTTPS 域名，可以再补授权码回调流程，复用同一套规则创建代码。

## 授权与规则创建流程

```text
小程序                 MailKit API                         Microsoft
  │  POST /auto-forward/start │                              │
  │──────────────────────────>│  POST /devicecode            │
  │                           │─────────────────────────────>│
  │                           │<── device_code + user_code ──│
  │<── flow_id + user_code ───│                              │
  │（用户浏览器打开链接并同意）│                              │
  │  GET /auto-forward/{flow} │  POST /token (device_code)   │
  │──────────────────────────>│─────────────────────────────>│
  │                           │<── access + refresh token ───│
  │                           │  GET /me（校验邮箱地址）      │
  │                           │  POST /messageRules          │
  │                           │─────────────────────────────>│
  │<── succeeded + rule_id ───│                              │
```

关键点：

- **校验授权账号**：读取 Graph `/me` 的 `mail`、`userPrincipalName`、
  `proxyAddresses`，必须包含用户绑定的邮箱地址。CUHK 的学号/姓名别名通常
  都在 `proxyAddresses` 中，可避免授权错账号。
- **规则动作使用 `forwardTo`**：转发邮件的发件人保持为用户绑定邮箱，
  符合平台按外层发件人（QQ 抬头显示的发件人）归属用户的规则。
  `redirectTo` 会保留原始发件人，导致归属失配，因此不使用。
- **规则幂等**：按规则名 `MailKit 自动转发` 查找，已存在则 PATCH，不存在才 POST，
  重复授权不会产生多条规则。
- **令牌加密**：设备码与 refresh token 使用 Fernet 加密后入库；
  access token 不落库，日志不记录任何令牌。
- **流程隔离**：设备码保存在服务端 `oauth_flows`，小程序只拿到随机 flow id，
  且只有邮箱所属用户能轮询。

## Azure 应用注册（个人开发者也可完成）

1. 打开 [Entra 管理中心](https://entra.microsoft.com) → 应用注册 → 新注册；
   - 名称：`MailKit Mail Assistant`
   - 账户类型：选择「**任何组织目录中的账户（多租户）**」，
     否则 CUHK 的组织账号无法登录这个应用；
   - 个人开发者可以用自己的 Microsoft 账号创建一个免费的 Entra 租户
     （或 Microsoft 365 Developer 租户），在该租户注册应用即可，
     **应用注册本身不需要 CUHK 管理员参与**。
2. 认证 → 高级设置 → **允许公共客户端流（Allow public client flows）= 是**；
   设备码流程依赖此项，无需配置重定向 URI。
3. API 权限 → Microsoft Graph → 委托的权限，添加：
   - `User.Read`
   - `MailboxSettings.ReadWrite`
   - `offline_access`
   如组织要求管理员同意，请点击「授予管理员同意」。
4. 记录 **应用程序(客户端) ID** 与租户 ID。

## 个人开发者的权限边界

| 事项 | 谁能决定 | 说明 |
|---|---|---|
| 注册 Azure 应用 | **你自己** | 免费；用自己的 Microsoft 账号建租户即可，不需要公司或学校 |
| 你的 CUHK 账号授权应用 | **学校租户策略** | 学校可关闭“用户自行同意应用”；`MailboxSettings.ReadWrite` 可能要求管理员批准 |
| 创建“转发到外部地址”的规则 | **学校 Exchange 策略** | 即使授权成功，学校仍可能禁止自动外转，Graph 返回 403 |
| 转发学校邮件到外部服务 | **学校数据政策** | 学校邮箱可能含受保护数据；需遵守学校邮件/隐私政策，不能绕过管控 |

需要管理员批准时：

- 授权会返回 `AADSTS65001` / 管理员批准提示；
- 产品的处理方式：小程序展示「管理员授权链接」，学生复制后发给学校 IT；
- 管理员用该链接批准一次，**该学校所有用户即可直接使用**，无需逐个申请；
- 给 IT 的材料见 [school-onboarding.md](school-onboarding.md)。

现实建议：

- 先用**手动转发**验证整条链路（产品已支持），自动配置作为可选增强；
- 用自己的 CUHK 账号测试授权：如果 Microsoft 页面提示
  “需要管理员批准 / Need admin approval”，说明学校不允许用户自行同意，
  需要联系学校 IT 申请，个人开发者无法绕过；
- 如果只是自己使用，手动转发完全可以工作；
- 如果以后面向其他同学，需评估学校是否允许第三方应用访问邮箱，
  多租户应用通常需要每个租户的管理员同意。

## 服务器配置

在 `/opt/cove/.env` 增加（不要提交真实值到 Git）：

```bash
MICROSOFT_CLIENT_ID=<Azure 应用客户端 ID>
MICROSOFT_TENANT=common            # 或 organizations / 具体租户 ID
MICROSOFT_SCOPES=offline_access User.Read MailboxSettings.ReadWrite
CENTRAL_FORWARD_ADDRESS=           # 留空则使用 SMTP_USERNAME（中心 QQ 邮箱）
AUTO_FORWARD_RULE_NAME=MailKit 自动转发
OAUTH_TOKEN_ENCRYPTION_KEY=<Fernet 密钥>
```

生成 Fernet 密钥：

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

应用配置并重启：

```bash
cd /opt/cove
docker compose up -d api
```

`GET /mailboxes/forward-target` 会返回 `auto_forward_available`：
未配置客户端 ID 或加密密钥时为 `false`，小程序自动隐藏「自动配置」入口，
只展示手动转发步骤。

## 接口

| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/mailboxes/{id}/auto-forward/start` | 发起设备码授权 |
| GET | `/mailboxes/{id}/auto-forward/{flow_id}` | 轮询；成功后创建规则 |
| GET | `/mailboxes/{id}/auto-forward` | 查询是否已配置 |
| GET | `/mailboxes/forward-target` | 手动配置地址与自动配置可用性 |

## 小程序入口

- 绑定 Outlook 邮箱时：步骤 ② 显示「自动配置（推荐）」；若邮箱尚未绑定，
  会先用验证码完成绑定，再发起授权。授权失败时邮箱仍已绑定，可按页面手动步骤继续。
- 已绑定邮箱：管理邮箱 → 点击 Outlook 邮箱 → 「自动配置转发」。
- 用户码可一键复制，链接复制后在浏览器打开（微信内不能直接打开 Microsoft 登录页）。

## 已知限制

- 仅支持 Outlook / Microsoft 365；Gmail、QQ、163 仍走手动转发。
- 学校/组织可能禁止「自动转发到外部域」；此时 Graph 返回 403，
  页面会提示联系邮箱管理员开通，无法由 MailKit 绕过。
- 首次配置后 refresh token 用于后续维护规则；若学校要求重新同意，
  refresh token 会失效，需要重新走一次授权。
- 当前未实现解绑时自动删除 Graph 规则；后续可在解绑流程中调用删除接口。
- 授权码回调流程待具备 HTTPS 域名后再实现。
