# MailKit 小程序（微信原生）

TypeScript + WXML/WXSS，按《产品展示 v2》实现。已覆盖 15 个页面与悬浮胶囊 Tab 栏，
动效遵循苹果式过渡（逐条浮现、弹性按压、底部弹层、输入焦点描边、对话气泡）。

## 页面清单

| 页面 | 展示稿 | 说明 |
|---|---|---|
| [欢迎](pages/welcome/index.ts) | P1 / S01 | 品牌、价值点、开始使用/登录 |
| [登录](pages/login/index.ts) | P3 / S03 | 邮箱验证码登录；微信/Apple 为占位入口 |
| [注册](pages/register/index.ts) | P2 / S02 | 邮箱验证码注册；Apple 为占位入口 |
| [管理邮箱](pages/mailboxes/index.ts) | P4 / S04、P16 / S16 | 邮箱列表、绑定其他邮箱、取消绑定、服务商选择弹层（长按/点按行弹出操作菜单） |
| [配置转发](pages/mailbox-bind/index.ts) | P15 / S15 | 填写信息 → 按页内指引设置转发（Outlook 用浏览器桌面模式建规则）→ 测试收信 |
| [画像引导](pages/onboarding/index.ts) | P10 / S10–S13 | 对话式三步，实时累积画像草稿 |
| [收件箱](pages/inbox/index.ts) | P6 / S06、P17 / S17 | 摘要卡、页签、搜索、多邮箱账号切换、下拉刷新 |
| [邮件详情](pages/email-detail/index.ts) | P7 / S07 | AI 摘要、提醒原因、原文展开、附件、稍后提醒 |
| [加入日程](pages/calendar-confirm/index.ts) | P8 / S08 | 事件卡、日历/提醒事项开关 |
| [日程](pages/schedule/index.ts) | P18 / S18、P20 / S20 | 列表与日历视图切换、完成勾选、月历圆点 |
| [添加日程](pages/add-schedule/index.ts) | P19 / S19 | 一句话生成多条日程（演示版本地拆分） |
| [选择角色](pages/roles/index.ts) | P21 | 角色切换、新增角色占位 |
| [助手](pages/assistant/index.ts) | Tab | 与 MailKit 对话调整画像（演示回复） |
| [我的](pages/me/index.ts) | P9 / S09 | 用户卡、本月统计、设置入口、退出登录 |
| [你的画像](pages/profile/index.ts) | P5 / S05 | 画像概要与关注主题 |

## 数据说明

- **已接真实接口**：登录、注册、令牌刷新/退出、邮箱绑定/解绑/列表（`server/`，部署于你的服务器（本地联调见下））；
- **演示数据**：邮件、日程、画像使用 [`mock/store.ts`](mock/store.ts)，交互结果保存在内存里，重启小程序后重置；接入时只替换 [`services/`](services/) 实现，页面无需改动；
- 中心转发地址由服务端 `/mailboxes/forward-target` 返回（当前为中心 QQ 邮箱）；
- Outlook 学校邮箱的转发在绑定页内直接用图文步骤引导：手机浏览器「桌面模式」
  打开 Outlook 网页版，创建收件箱规则（规则转发，不用邮箱级自动转发）。
  Graph 自动授权方案已从客户端移除。

登录页按展示稿没有额外提交按钮：验证码输满 6 位自动登录；注册使用底部「注册」按钮。

## 导航

除欢迎页与 4 个 Tab 页外，其余页面均为自定义导航（`navigationStyle: custom`）：
顶部为圆形返回按钮 + 右侧说明，内容从胶囊按钮下方开始（`statusBarHeight + 44px`）。

## 打开与预览

1. 微信开发者工具「导入项目」→ 选择本目录（请填入你自己的小程序 AppID）；
2. 详情 → 本地设置 → 勾选「不校验合法域名」；
3. 本地联调：先建 SSH 隧道 `ssh -L 8000:127.0.0.1:8000 <user>@<server>` 并启动 api；
4. 接口地址在 [config.ts](config.ts) 修改。

## 目录

```text
miniprogram/
├── app.ts / app.json / app.wxss   # 入口、页面注册、设计系统与动效
├── config.ts                      # BASE_URL 与请求超时
├── custom-tab-bar/                # 悬浮胶囊 Tab 栏
├── pages/                         # 15 个页面
├── services/                      # request / auth / mailbox / emails / schedules / profile
├── mock/                          # 演示数据仓库
├── utils/                         # storage / validation / format / navigate / system
├── types/                         # 接口类型与前端数据模型
├── styles/                        # 设计变量
└── typings/                       # 极简全局类型声明
```

## 约定

- 页面与组件禁止直接 `wx.request`，统一走 `services/request.ts`；
- 接口类型与 `server/app/schemas` 保持一致；
- 令牌只存 `cove_access_token` / `cove_refresh_token`，不存邮件内容；
- 401 时自动刷新令牌一次，失败则回登录页；
- Tab 页在 `onShow` 中同步 `getTabBar().setData({ selected })`。

## 尚未实现

- 微信 / Apple 登录（服务端未实现，页面为占位入口）；
- 真实邮件、日程、画像接口与 AI 拆分日程；
- 转发地址真实生成、测试邮件真实检测；
- 附件预览；
- 前端单元测试（后续引入 `miniprogram-simulate`）。

## 服务端前提

验证码邮件通过 SMTP 发送；`/opt/cove/.env` 需配置 `SMTP_HOST`、`SMTP_PORT`、
`SMTP_USERNAME`、`SMTP_PASSWORD`、`SMTP_FROM`、`SMTP_USE_SSL` 后
`docker compose up -d api`。未配置时 `/auth/verification-codes` 返回 503。
