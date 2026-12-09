"""AI 研判核心逻辑测试：模型调用用假函数替换，不访问网络。"""

import asyncio
import json

import pytest
from worker.app.ai.analyzer import (
    AnalysisError,
    analyze_email,
    build_messages,
    compute_overall_confidence,
    load_schema,
)
from worker.app.core.config import WorkerSettings
from worker.tests.ai_fixtures import VALID_ANALYSIS


def _fake_chat(content: str):
    async def chat(settings, messages):
        return content

    return chat


def test_compute_overall_confidence_matches_weight_table() -> None:
    """按权重表复算：times 为空时归一化 key_points/intent/speech 权重到 0.74。"""
    assert compute_overall_confidence(VALID_ANALYSIS["guess"]) == 0.74


def test_schema_file_is_loadable() -> None:
    """随镜像分发的输出 schema 可以被读取。"""
    schema = load_schema()

    assert schema["title"] == "校园邮件初步推测"


def test_analyze_email_returns_validated_result() -> None:
    """合法输出应通过 schema 校验并复算 overall_confidence。"""

    async def run() -> None:
        result = await analyze_email(
            WorkerSettings(),
            subject="讲座通知",
            sender="Longfeng Forum <longfeng@cuhk.edu.cn>",
            received_at="2026-11-23T09:00:00+08:00",
            attachment_names=[],
            body_text="正文",
            chat=_fake_chat(json.dumps(VALID_ANALYSIS, ensure_ascii=False)),
        )

        assert result.data["overall_confidence"] == 0.74
        assert result.data["guess"]["summary"] == "通知一场讲座"
        assert result.model == WorkerSettings().llm_model

    asyncio.run(run())


def test_analyze_email_retries_invalid_json_then_fails() -> None:
    """两次输出都不是 JSON 时抛出 AnalysisError。"""

    async def run() -> None:
        with pytest.raises(AnalysisError):
            await analyze_email(
                WorkerSettings(),
                subject="s",
                sender="a@b.c",
                received_at="",
                attachment_names=[],
                body_text="正文",
                chat=_fake_chat("这不是 JSON"),
            )

    asyncio.run(run())


def test_build_messages_injects_few_shot_examples() -> None:
    """few-shot 示例应注入系统提示词，且只包含 guess 与置信度。"""
    messages = build_messages(
        subject="讲座通知",
        sender="Longfeng Forum <longfeng@cuhk.edu.cn>",
        received_at="2026-11-23T09:00:00+08:00",
        attachment_names=[],
        body_text="正文",
        few_shot_examples=[VALID_ANALYSIS],
    )

    system = messages[0]["content"]
    assert "<few_shot_examples>" in system
    assert "示例 1" in system
    assert "通知一场讲座" in system


def test_analyze_email_repairs_minimal_output() -> None:
    """结构修复应把模型的最小输出补全为合法结果。"""

    async def run() -> None:
        minimal = {"guess": {"summary": "只有摘要"}}
        result = await analyze_email(
            WorkerSettings(),
            subject="讲座通知",
            sender="Longfeng Forum <longfeng@cuhk.edu.cn>",
            received_at="2026-11-23T09:00:00+08:00",
            attachment_names=[],
            body_text="正文",
            sender_name="Longfeng Forum",
            sender_address="longfeng@cuhk.edu.cn",
            chat=_fake_chat(json.dumps(minimal, ensure_ascii=False)),
        )

        assert result.data["schema_version"] == "0.7"
        assert result.data["guess"]["schedule_summary"]
        assert result.data["source"]["subject"] == "讲座通知"
        assert result.data["source"]["from"]["name"] == "Longfeng Forum"
        assert result.data["guess"]["key_points"]
        assert result.data["guess"]["intent"]["primary"] == "仅知会"
        assert result.data["overall_confidence"] > 0

    asyncio.run(run())


def test_analyze_email_rejects_non_object_json() -> None:
    """输出 JSON 不是对象（如数组）时应重试后失败。"""

    async def run() -> None:
        with pytest.raises(AnalysisError):
            await analyze_email(
                WorkerSettings(),
                subject="s",
                sender="a@b.c",
                received_at="",
                attachment_names=[],
                body_text="正文",
                chat=_fake_chat("[]"),
            )

    asyncio.run(run())
