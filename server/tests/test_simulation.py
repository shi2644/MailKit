"""后台模拟测试邮件发送。"""

from __future__ import annotations

import asyncio

from pydantic import SecretStr
from shared.db.models import EmailSimulationRun
from sqlalchemy import select

from app.core.config import settings
from app.services import simulation_service

INTERNAL_HEADERS = {"X-Internal-Token": "internal-token"}


def test_simulation_send_creates_tracked_run(api_factory, monkeypatch) -> None:
    """模拟测试发送成功后会留下可追踪记录。"""
    client, _, factory = api_factory
    monkeypatch.setattr(settings, "internal_api_token", SecretStr("internal-token"))

    class FakeSender:
        async def send(self, *, target_email, subject, body, sender_name):
            assert "SIM-" in subject
            assert sender_name
            return "<simulation@example.com>"

    monkeypatch.setattr(
        simulation_service, "get_simulation_sender", lambda: FakeSender()
    )
    response = client.post(
        "/internal/simulation/send",
        json={
            "target_email": "test@example.com",
            "kind": "exam",
            "subject": "期末考试安排",
            "body": "",
            "created_by": "admin@example.com",
        },
        headers=INTERNAL_HEADERS,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "sent"
    assert "SIM-" in body["subject"]

    async def load() -> EmailSimulationRun:
        async with factory() as session:
            run = await session.scalar(select(EmailSimulationRun))
            assert run is not None
            return run

    run = asyncio.run(load())
    assert run.kind == "exam"
    assert run.message_id == "<simulation@example.com>"
    assert run.status == "sent"


def test_simulation_send_failure_is_recorded(api_factory, monkeypatch) -> None:
    """发送失败也会记录原因，供后台排查。"""
    client, _, factory = api_factory
    monkeypatch.setattr(settings, "internal_api_token", SecretStr("internal-token"))

    class BrokenSender:
        async def send(self, **_kwargs):
            raise simulation_service.SimulationDeliveryError("smtp down")

    monkeypatch.setattr(
        simulation_service, "get_simulation_sender", lambda: BrokenSender()
    )
    response = client.post(
        "/internal/simulation/send",
        json={
            "target_email": "user@example.com",
            "kind": "custom",
            "subject": "测试",
            "body": "正文",
            "created_by": "admin@example.com",
        },
        headers=INTERNAL_HEADERS,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "failed"

    async def load() -> EmailSimulationRun:
        async with factory() as session:
            run = await session.scalar(select(EmailSimulationRun))
            assert run is not None
            return run

    run = asyncio.run(load())
    assert run.status == "failed"
    assert "smtp down" in (run.error or "")
