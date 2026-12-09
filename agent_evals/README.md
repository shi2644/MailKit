# Agent 评测用例库

这个目录把真实聊天中反复出现的场景整理成可重放的 Agent 回归用例。更换模型、调整路由提示词或修改编排逻辑后，先跑一遍这里，再跑 `server/tests`。

## 目录

```
agent_evals/
  cases/
    routing.json      意图路由与易串台表达
    profile.json      画像展示、纠错与删除
    email.json        邮件检索、状态和模糊匹配
    calendar.json     日程查询、创建、删除与时间解析
    plan.json         长计划查询、完整展示、删除
    recommend.json    活动推荐、归档检索与泛化推荐
    chat.json         闲聊、能力边界、产品想法
    multi_turn.json   多轮上下文与跟进表达
  run_evals.py        HTTP 回放 runner
```

## 运行

需要一个**测试账号**的登录 token，不要把真实用户 token 提交到仓库。

```bash
cd server
python ../agent_evals/run_evals.py \
  --base-url http://127.0.0.1:8080/api \
  --token "$AGENT_EVAL_TOKEN"
```

按分类运行：

```bash
python ../agent_evals/run_evals.py --token "$AGENT_EVAL_TOKEN" --category email
```

只看用例不请求：

```bash
python ../agent_evals/run_evals.py --dry-run
```

## 用例约定

每个用例是一组 `turns`，runner 会沿用同一个 `session_id`：

```json
{
  "name": "新邮件查询",
  "category": "email",
  "turns": [
    {
      "text": "有新邮件吗",
      "expect": {
        "task": "email",
        "contains": ["找到"],
        "not_contains": ["关键词「新」"]
      }
    }
  ]
}
```

支持的断言：

- `task` / `action`
- `contains` / `not_contains`：检查回复文本
- `min_targets`：返回对象数量下限
- `needs_confirmation`
- `target_task`：检查 targets 里是否存在指定类型

## 数据前提

- `email` / `recommend` 用例需要测试账号里有邮件数据；没有数据时用例会失败，不代表逻辑错误。
- `calendar` / `plan` 用例需要测试账号里有对应日程或计划。
- 删除类用例会修改测试账号数据，建议使用独立评测账号。
- 建议先用 `profile`、`routing`、`chat` 这类不依赖数据的分类验证模型路由，再跑全量。

## 更换模型后的推荐流程

1. 保持用例不变，先跑 `routing`、`chat`、`profile`。
2. 再跑 `email`、`calendar`、`recommend`，确认检索与执行没有退化。
3. 跑 `plan` 和 `multi_turn`，检查长流程打断、恢复和删除确认。
4. 对照失败项，优先修提示词和路由；不要为了单个用例硬编码真实数据。
