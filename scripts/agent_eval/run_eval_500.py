"""Agent v1.0 500 条评测运行器。

读取 cases_500.jsonl，逐条独立用户/会话执行，输出 results_500.jsonl 与报告。

运行：
  PYTHONPATH="server;." LLM_API_KEY=... python scripts/agent_eval/run_eval_500.py
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
os.environ.setdefault("AUTH_SECRET_KEY", "eval-secret-key-at-least-32-characters-long")
os.environ.setdefault("DATABASE_URL", f"sqlite+aiosqlite:///{(BASE / '.eval500.db').as_posix()}")

from app.services import chat_orchestrator
from run_eval import NOW, evaluate, seed_topics, seed_user
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from shared.db.models import Base


def load_cases() -> list[dict]:
    path = BASE / "cases_500.jsonl"
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


async def main() -> None:
    cases = load_cases()
    db_path = BASE / ".eval500.db"
    if db_path.exists():
        db_path.unlink()
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        await seed_topics(session)

    results: list[dict] = []
    started = datetime.now()
    for index, case_item in enumerate(cases, start=1):
        async with factory() as session:
            user, chat = await seed_user(session, case_item["id"])
            turn_results: list[dict] = []
            try:
                for turn in case_item["turns"]:
                    response = await chat_orchestrator.orchestrate(
                        session,
                        user,
                        turn,
                        session_id=chat.id,
                        client_now=NOW.isoformat(),
                        timezone_offset_minutes=-480,
                    )
                    turn_results.append(
                        {
                            "task": response.task,
                            "intent": response.intent,
                            "message": response.message,
                            "targets": [
                                target.model_dump() for target in response.targets
                            ],
                            "needs_confirmation": response.needs_confirmation,
                            "affected": response.affected,
                        }
                    )
            except Exception as exc:  # noqa: BLE001 - 记录异常继续跑
                turn_results.append(
                    {
                        "task": "error",
                        "intent": "error",
                        "message": f"{type(exc).__name__}: {exc}",
                        "targets": [],
                        "needs_confirmation": False,
                        "affected": 0,
                    }
                )
            passed, reason = evaluate(case_item, turn_results)
            results.append(
                {
                    **case_item,
                    "turn_results": turn_results,
                    "pass": passed,
                    "reason": reason,
                }
            )
        if index % 25 == 0:
            print(f"progress {index}/{len(cases)}", flush=True)

    out = BASE / "results_500.jsonl"
    out.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in results),
        encoding="utf-8",
    )

    groups: dict[str, list[dict]] = {}
    for item in results:
        groups.setdefault(item["group"], []).append(item)
    lines = ["# Agent v1.0 500 条用例评测报告", ""]
    lines.append(f"- 生成时间：{started:%Y-%m-%d %H:%M}")
    lines.append(f"- 用例：{len(cases)} 条")
    lines.append("- 运行：真实模型 + 独立 SQLite，每条用例独立用户/会话")
    lines.append("")
    lines.append("## 分组结果")
    lines.append("")
    lines.append("| 分组 | 通过 | 用例 | 通过率 |")
    lines.append("|---|---:|---:|---:|")
    total_passed = 0
    for group, items in groups.items():
        auto = [item for item in items if item["pass"] is not None]
        passed = sum(1 for item in auto if item["pass"])
        total_passed += passed
        rate = passed / len(auto) if auto else 0
        lines.append(f"| {group} | {passed} | {len(auto)} | {rate:.1%} |")
    auto_all = [item for item in results if item["pass"] is not None]
    total_rate = total_passed / len(auto_all) if auto_all else 0
    lines.append(f"| **合计** | **{total_passed}** | **{len(auto_all)}** | **{total_rate:.1%}** |")
    lines.append("")

    failures = [item for item in results if item["pass"] is False]
    lines.append("## 失败明细")
    lines.append("")
    if failures:
        for item in failures:
            final = item["turn_results"][-1]
            lines.append(
                f"- **{item['id']}**（{item['group']}）{item['reason']}："
                f"`{item['turns'][-1]}` → {final['message'][:120]}"
            )
    else:
        lines.append("无。")
    lines.append("")
    lines.append("## 口径")
    lines.append("")
    lines.append(
        "通过 = 每轮 task 命中允许集合、最终 targets 达标、需要澄清/确认时给出澄清或确认。"
        "该口径验证路由与对象返回，不替代人工评价回复质量。"
    )
    (BASE / "REPORT_500.md").write_text("\n".join(lines), encoding="utf-8")

    print("\n=== SUMMARY ===")
    for group, items in groups.items():
        auto = [item for item in items if item["pass"] is not None]
        passed = sum(1 for item in auto if item["pass"])
        print(f"{group}: {passed}/{len(auto)}")
    print(f"TOTAL: {total_passed}/{len(auto_all)} ({total_rate:.1%})")
    print(f"elapsed: {datetime.now() - started}")
    print(f"failures: {len(failures)}")
    for item in failures[:30]:
        final = item["turn_results"][-1]
        print(
            f"{item['id']} [{item['group']}] {item['reason']} | "
            f"{final['task']} | {final['message'][:100]}"
        )
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
