#!/usr/bin/env python3
"""Replay categorized Agent cases against a running MailKitt API."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent


def load_cases(categories: set[str] | None, names: set[str] | None) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for path in sorted((ROOT / "cases").glob("*.json")):
        if categories and path.stem not in categories:
            continue
        for item in json.loads(path.read_text(encoding="utf-8")):
            item.setdefault("category", path.stem)
            if names and item.get("name") not in names:
                continue
            cases.append(item)
    return cases


def check_turn(body: dict[str, Any], expect: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    if "task" in expect and body.get("task") != expect["task"]:
        failures.append(f"task={body.get('task')!r}，期望 {expect['task']!r}")
    if "action" in expect and body.get("action") != expect["action"]:
        failures.append(f"action={body.get('action')!r}，期望 {expect['action']!r}")
    message = str(body.get("message") or "")
    for text in expect.get("contains", []):
        if text not in message:
            failures.append(f"回复缺少 {text!r}")
    for text in expect.get("not_contains", []):
        if text in message:
            failures.append(f"回复不应包含 {text!r}")
    if "min_targets" in expect and len(body.get("targets") or []) < expect["min_targets"]:
        failures.append(
            f"targets={len(body.get('targets') or [])}，期望至少 {expect['min_targets']}"
        )
    if "needs_confirmation" in expect and bool(body.get("needs_confirmation")) != bool(
        expect["needs_confirmation"]
    ):
        failures.append(
            f"needs_confirmation={body.get('needs_confirmation')!r}，"
            f"期望 {expect['needs_confirmation']!r}"
        )
    return failures


def run_case(
    client: httpx.Client,
    case: dict[str, Any],
    verbose: bool,
) -> tuple[bool, list[str]]:
    session_id: str | None = None
    failures: list[str] = []
    for index, turn in enumerate(case.get("turns", []), start=1):
        payload: dict[str, Any] = {"text": turn.get("text", "")}
        if session_id:
            payload["session_id"] = session_id
        try:
            response = client.post("/chat/command", json=payload)
            response.raise_for_status()
            body = response.json()
        except Exception as exc:  # noqa: BLE001 - eval 需要继续报告其余用例
            failures.append(f"第 {index} 轮请求失败：{type(exc).__name__}: {exc}")
            break
        session_id = body.get("session_id") or session_id
        turn_failures = check_turn(body, turn.get("expect", {}))
        if verbose:
            print(f"    {index}. {turn.get('text')}")
            print(f"       task={body.get('task')} action={body.get('action')}")
            print(f"       reply={str(body.get('message') or '')[:160]}")
        if turn_failures:
            failures.extend(f"第 {index} 轮：{item}" for item in turn_failures)
            break
    return not failures, failures


def main() -> int:
    parser = argparse.ArgumentParser(description="MailKitt Agent 用例回放")
    parser.add_argument("--base-url", default=os.getenv("AGENT_EVAL_BASE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--token", default=os.getenv("AGENT_EVAL_TOKEN", ""))
    parser.add_argument("--category", default="", help="逗号分隔，例如 email,plan")
    parser.add_argument("--case", default="", help="逗号分隔的用例名")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    categories = {item.strip() for item in args.category.split(",") if item.strip()}
    names = {item.strip() for item in args.case.split(",") if item.strip()}
    cases = load_cases(categories or None, names or None)
    if not cases:
        print("没有匹配到用例。")
        return 1
    if args.dry_run:
        for case in cases:
            print(f"[{case['category']}] {case['name']} ({len(case.get('turns', []))} 轮)")
        print(f"\n共 {len(cases)} 个用例。")
        return 0
    if not args.token:
        print("缺少 token：请设置 AGENT_EVAL_TOKEN 或传 --token。", file=sys.stderr)
        return 2

    headers = {"Authorization": f"Bearer {args.token}"}
    base_url = args.base_url.rstrip("/")
    passed = 0
    failed: list[tuple[str, str, list[str]]] = []
    with httpx.Client(
        base_url=base_url,
        headers=headers,
        timeout=args.timeout,
    ) as client:
        for case in cases:
            ok, failures = run_case(client, case, args.verbose)
            label = f"[{case['category']}] {case['name']}"
            if ok:
                passed += 1
                print(f"PASS {label}")
            else:
                failed.append((case["category"], case["name"], failures))
                print(f"FAIL {label}")
                for item in failures:
                    print(f"     - {item}")
    print(f"\n结果：{passed} passed / {len(cases) - passed} failed / {len(cases)} total")
    if failed:
        print("失败分类：" + "、".join(sorted({item[0] for item in failed})))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
