# 没有 Azure 应用时，如何把学校 Outlook 邮件转到 MailKit

> 适用场景：只有个人 QQ 邮箱 + 学校 Microsoft 365 学生账号，
> 不想/不能注册 Azure 应用，但希望学校邮件进入 MailKit。

## 重要：管理员同意无法绕过

如果学校在 Entra / Microsoft 365 中禁止「用户自行同意第三方应用」
（授权时提示 `AADSTS65001` / Need admin approval），这是**租户级安全边界**：

- 没有任何合规的技术手段（插件、脚本、第三方工具）能绕开它；
- 声称能绕开的方案要么是越权访问，要么违反 Microsoft 条款和学校政策；
- 本地 Outlook 插件（如 dsh-outlook）只适用于电脑上的经典 Outlook，
  不能创建服务器端规则，也无法用在手机小程序里。

**正规做法是管理员一次性同意**：每个学校由 IT 批准一次，
之后该学校所有用户都能直接使用，不会每次重新申请。
详见 [school-onboarding.md](school-onboarding.md)。

## 先说结论

1. **最稳、最简单：在 Outlook 网页里手动设置转发/规则。** 一次性配置，不需要任何应用。
2. **想要自动化、又不想注册 Azure 应用：用 Microsoft 官方的 Graph Explorer 或
   Microsoft Graph PowerShell 调一次 Graph API，创建收件箱规则。** 这是微软自家应用，
   比第三方工具更可信；仍然受学校“用户同意/外部转发”策略限制。
3. **第三方工具不能绕过学校策略**：它们要么仍然需要 Graph 授权，要么只是本地读信后
   自己转发，并不会在学校邮箱里创建服务器端规则。

所有方案的前提都是：**学校允许把邮件自动转发到外部地址**。如果学校在 Exchange
租户级禁用了外部自动转发，任何工具都无法绕过，只能联系学校 IT。

## 方案 A：Outlook 网页手动设置（CUHK 首选）

CUHK ITSC 官方提供了「Forwarding Emails from Office 365 / @Link to Your Personal
Mailbox」指引，说明学校支持把 @Link 邮件转发到个人邮箱，不需要 Graph 授权。

1. 打开 [CUHK Office 365](http://www.cuhk.edu.hk/o365) 或用学校账号登录
   [Outlook 网页版](https://outlook.office.com/mail/)；
2. 设置（齿轮）→ 邮件 → **转发**：
   - 开启转发，填写中心邮箱 `casonskye@foxmail.com`；
   - 勾选“保留邮件副本”；
3. 或者：设置 → 邮件 → **规则** → 新建规则：
   - 条件：应用于所有邮件；
   - 操作：转发到 `casonskye@foxmail.com`；
4. 从另一个邮箱给学校邮箱发一封测试邮件，确认中心邮箱能收到。

官方指引（英文 PDF）：
[Forwarding Emails from Office 365 / @Link to Your Personal Mailbox](https://webarchive.lib.cuhk.edu.hk/20220905102338mp_/https://www.itsc.cuhk.edu.hk/images/content/email-messaging-collaboration/o365-mail/email-forward-eng.pdf)

如果“转发/规则”选项缺失、保存后自动关闭，或提示管理员限制，说明学校禁用了外部
自动转发，请直接看方案 F。

## 方案 B：Microsoft Graph Explorer 一次性创建规则

适合：不想注册 Azure 应用，但学校允许用户同意 Microsoft 官方应用。

1. 打开 [Graph Explorer](https://developer.microsoft.com/graph/graph-explorer)，
   用**学校账号**登录；
2. 在 Permissions / Modify permissions 中添加并同意
   `MailboxSettings.ReadWrite`（委托权限）；
3. 方法选 `POST`，URL：
   `https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messageRules`
4. Request body 填入（不需要 conditions 即应用于全部邮件）：

```json
{
  "displayName": "MailKit 自动转发",
  "sequence": 1,
  "isEnabled": true,
  "actions": {
    "forwardTo": [
      {
        "emailAddress": {
          "address": "casonskye@foxmail.com"
        }
      }
    ]
  }
}
```

5. 点击 Run，返回 `201 Created` 即成功；
6. 发测试邮件验证。

常见结果：

- **提示需要管理员批准 / Need admin approval**：学校关闭了用户自行同意，
  方案 B 不可用；
- **403 / Access denied**：可能是权限未同意，或学校禁止外部自动转发；
- **规则创建成功但收不到信**：检查 Exchange 外部转发策略，或 QQ 邮箱垃圾箱。

### 常见错误：`ErrorAccessDenied`，granted 只有 openid/profile/User.Read

完整报错类似：

```text
Access to this API requires the following permissions:
'MailboxSettings.ReadWrite,MailboxSettings.ReadWrite.All,...'
However, the application only has the following permissions granted:
'openid,profile,User.Read,User.ReadBasic.All,email'.
```

这不是学校禁止转发，而是当前访问令牌根本没有申请 `MailboxSettings.ReadWrite`。

处理：

1. 在 Graph Explorer 打开 **Permissions / Modify permissions**；
2. 勾选 `MailboxSettings.ReadWrite`，点击 **Consent**，完成弹出的同意页；
3. 重新登录或刷新令牌（必要时退出再登录 Graph Explorer）；
4. 在 **Access token** 面板确认 `scp` 中包含 `MailboxSettings.ReadWrite`；
5. 再执行 `POST /me/mailFolders/inbox/messageRules`。

如果点击 Consent 后提示 **Need admin approval**，说明学校禁止用户自行同意，
需要管理员批准；如果同意成功但 POST 仍返回 403，才需要检查外部转发策略。

## 方案 C：Microsoft Graph PowerShell

适合：熟悉命令行、希望可重复执行。

```powershell
Install-Module Microsoft.Graph.Authentication -Scope CurrentUser
Connect-MgGraph -Scopes "MailboxSettings.ReadWrite"

$body = @{
  displayName = "MailKit 自动转发"
  sequence    = 1
  isEnabled   = $true
  actions     = @{
    forwardTo = @(
      @{ emailAddress = @{ address = "casonskye@foxmail.com" } }
    )
  }
} | ConvertTo-Json -Depth 6

Invoke-MgGraphRequest `
  -Method POST `
  -Uri "https://graph.microsoft.com/v1.0/me/mailFolders/inbox/messageRules" `
  -Body $body
```

同样使用 Microsoft 第一方应用，不需要你注册 Azure 应用；弹窗会显示“代表你本人”
授权。学校策略仍然生效。

## 方案 D：outlookEmail（自托管读信后代转发）

[assast/outlookEmail](https://github.com/assast/outlookEmail) 是真实存在的开源项目，
支持 Outlook OAuth + Graph、IMAP、Docker 自托管。

它**不会**在 Outlook 里创建服务器端转发规则；它的工作方式是：

1. 用 OAuth 读取你的学校邮箱（`Mail.Read`、`Mail.ReadWrite`、`Mail.Send`、`User.Read`）；
2. 由工具自己把邮件通过 SMTP / Telegram / 企业微信 / 飞书转发出去；
3. 需要 7×24 运行，令牌与可能的邮件数据保存在本地。

评估：

- 优点：自带 OAuth Client ID，可以不注册自己的 Azure 应用；开源、可自托管；
- 缺点：权限比“只改邮箱设置”大得多（能读、能发你的邮件）；
  需要长期运行和维护；邮件内容会经过第三方代码；
- 学校仍可能阻止该应用的用户同意；
- 适合“学校禁止创建转发规则、但允许读信”的极端情况，不建议作为首选。

如果使用：只部署在受控机器/内网，改默认密码、设置强 `SECRET_KEY`、保护数据卷，
不要暴露公网管理界面。

## 方案 E：dsh-outlook（本地桌面 Outlook 自动化）

[dsh-outlook](https://github.com/UnknowCao/dsh-outlook) 通过 Windows COM 驱动
**本机已登录的经典 Outlook 桌面客户端**，不需要 Azure 应用或租户管理员权限。

限制：

- 仅 Windows + 经典 Outlook 桌面版；
- 只是“转发某一封邮件”的交互式工具，需要人工确认，不创建服务器端规则；
- 不能作为服务器上的持续转发方案。

如果你日常用 Windows 桌面 Outlook，可以用它临时转发个别邮件，但不适合 MailKit
的自动收信链路。

## 方案 F：联系学校 IT

如果方案 A/B/C 都提示管理员限制，说明学校禁止：

- 用户自行同意第三方应用；或
- 自动转发到外部域。

这时只能向学校 IT 申请开通，或请管理员为你的应用授予同意。不要尝试绕过学校策略。

## 对比

| 方案 | 需要 Azure 应用 | 创建服务器端规则 | 需要长期运行 | 主要风险 |
|---|---|---|---|---|
| A 手动 Outlook 转发/规则 | 否 | 是 | 否 | 学校可能禁止外部转发 |
| B Graph Explorer | 否（微软官方应用） | 是 | 否 | 学校可能禁止用户同意/外转 |
| C Graph PowerShell | 否（微软官方应用） | 是 | 否 | 同上 |
| D outlookEmail | 否（自带 Client ID） | 否（读信后自己转发） | 是 | 权限大、需信任第三方代码 |
| E dsh-outlook | 否 | 否（本地单封转发） | 否（需本机 Outlook） | 仅 Windows 桌面、需人工确认 |

## 对 MailKit 的建议

- 默认引导用户走方案 A，并在绑定页保留真实中心地址；
- 为 Outlook 用户提供“使用 Microsoft Graph Explorer 配置”的图文指引，
  复制上面的 JSON 即可，不需要我们的 Azure Client ID；
- 自动配置按钮继续保留，等你有 Azure Client ID 或学校同意后再启用；
- 不把第三方读信工具作为产品依赖，避免把用户邮件交给不受控服务。
