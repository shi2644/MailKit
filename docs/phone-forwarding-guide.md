# 手机上配置 Outlook 转发规则（不依赖管理员授权）

> 前提：学校允许「转发到外部地址」。CUHK 若禁止外转，任何方式都会失败。
> 目标：在手机上创建**收件箱规则（forwardTo）**，而不是打开邮箱级自动转发，
> 以保留外层发件人信息，供 MailKit 匹配用户。

## 为什么不用 Outlook App / 邮箱设置里的「自动转发」

- Outlook 手机 App 和手机版网页**不提供**规则/转发设置；
- 邮箱级「自动转发」的投递语义与规则转发不同，可能导致外层发件人被改写，
  MailKit 无法按绑定邮箱匹配；
- 收件箱规则（Forward to）由服务器执行，效果与 Graph `forwardTo` 一致。

## 方法一：手机浏览器「请求桌面网站」（推荐）

适用于 iPhone Safari、Android Chrome、Edge 等。

**iPhone（Safari）**

1. 打开 Safari，访问 `https://outlook.office.com/mail/`；
2. 若自动跳转到手机版：点击地址栏左侧「大小 / ᴀA」→ **请求桌面网站**；
3. 用学校账号登录（`学号@link.cuhk.edu.hk`）；
4. 右上角齿轮 → **邮件** → **规则** → **添加新规则**；
5. 条件：「应用于所有邮件」；
6. 操作：**转发到** → 填写 `casonskye@foxmail.com`；
7. 保存。再点一次规则确认状态为「启用」。

**Android（Chrome）**

1. 打开 Chrome，访问 `https://outlook.office.com/mail/`；
2. 右上角菜单「⋮」→ 勾选 **桌面版网站**，页面会重新加载；
3. 之后的步骤同上。

**微信内打开链接**

微信内置浏览器可能拦截登录。点右上角「…」→ **在浏览器打开**，
再按上面的步骤操作。

**检查是否成功**

1. 用另一个邮箱给学校邮箱发一封测试邮件；
2. 几秒后检查中心邮箱（`casonskye@foxmail.com`）是否收到；
3. 收到后回到 MailKit 小程序完成绑定。

## 方法二：Power Automate（第一方服务，通常无需管理员同意）

Power Automate 是 Microsoft 365 的一部分，学校若未禁用 Power Platform，
学生一般可以直接创建流程，不需要单独申请第三方应用同意。

思路：收到新邮件时，由流程**以学生本人身份**把邮件发到中心邮箱。
这样外层发件人就是学生绑定邮箱，天然可匹配；原始发件人与正文放进正文头部块。

**创建步骤（手机浏览器，建议桌面模式）**

1. 打开 `https://make.powerautomate.com`，桌面模式下用学校账号登录；
2. 新建「自动化云端流」；
3. 触发器：**Office 365 Outlook — 当新电子邮件到达时 (V3)**，
   文件夹选「收件箱」；
4. 操作：**Office 365 Outlook — 发送电子邮件 (V2)**：
   - 收件人：`casonskye@foxmail.com`
   - 主题：`转发: @{triggerOutputs()?['body/subject']}`
   - 正文（HTML）参考：

```html
<p>来自学校的自动转发</p>
<p>发件人: @{triggerOutputs()?['body/from']}<br>
发送时间: @{triggerOutputs()?['body/receivedDateTime']}<br>
主题: @{triggerOutputs()?['body/subject']}</p>
<hr>
@{triggerOutputs()?['body/body']}
```

5. 保存并启用，发送测试邮件验证。

**注意**

- 流程计费受学校许可证限制，免费额度足以支撑个人邮件量；
- 部分学校禁用了 Power Platform，创建流程时会提示联系管理员；
- 邮件正文为 HTML，若 MailKit 解析不到原始正文，需要在头部块中使用
  纯文本格式或联系开发者适配。

## 方法对比

| 方式 | 手机可完成 | 创建服务器端规则 | 需要管理员同意 | 备注 |
|---|---|---|---|---|
| 手机浏览器桌面模式 + OWA 规则 | 是 | 是 | 否 | 首选，效果与 Graph forwardTo 一致 |
| Outlook 手机 App | 否 | — | — | 不提供规则设置 |
| Power Automate | 是 | 否（由流程代发） | 通常不需要 | 备选；正文格式需适配 |
| Graph 自动配置 | 是 | 是 | **需要**（CUHK 已拦截） | 学校 IT 批准后全校可用 |
| 电脑端 Outlook 网页 | 是 | 是 | 否 | 有电脑时最简单 |

## 已知限制

- 学校若在 Exchange 层面禁止外部自动转发（NDR `550 5.7.520`），
  规则可以保存但邮件会被退回，需要学校 IT 开通；
- 手机浏览器桌面模式在小屏上操作较难，建议引导用户双指缩放；
- 同一邮箱重复创建规则会产生多份转发，建议先检查已有规则。
