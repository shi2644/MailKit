"""研判语言选择测试：双语对照邮件只保留中文主体。"""

import asyncio
import json

from worker.app.ai.analyzer import analyze_email
from worker.app.ai.language import select_analysis_body
from worker.app.core.config import WorkerSettings
from worker.tests.ai_fixtures import VALID_ANALYSIS


def _bilingual_body() -> tuple[str, str, str]:
    """构造中文 ≥80 字、英文 ≥60 词的双语对照正文。"""
    chinese = "这是一段中文活动通知内容，请按时报名参加。" * 8
    english = "This is the English duplicate of the same notice. " * 12
    return chinese, english, chinese + "\n" + english


def _chinese_with_english_metadata() -> str:
    """中文摘要 + 英文日程行：英文时间/地点是唯一信息源。"""
    chinese = "水凝胶具有丰富的刺激响应行为，是构筑软体机器的理想材料。" * 4
    english = (
        "You are cordially invited to an academic seminar delivered by "
        "Prof. Ziliang WU. Please find the details as follows.\n"
        "Time & Date: 10:00 AM-11:00 AM, December 6 (Sunday)\n"
        "Venue: Room 1001, Research Complex\n"
        "Speaker: Prof. Ziliang WU, Zhejiang University\n"
        "Host: Prof. Qi ZHANG\n"
        "Language: Chinese\n"
        "This English paragraph only repeats the Chinese abstract without "
        "adding any new facts or details. " * 2
    )
    return chinese + "\n" + english


def test_select_analysis_body_keeps_chinese_only() -> None:
    """双语对照邮件只保留中文部分。"""
    chinese, english, body = _bilingual_body()

    selected = select_analysis_body(body)

    assert chinese in selected
    assert "English duplicate" not in selected
    assert english not in selected


def test_select_analysis_body_keeps_english_metadata() -> None:
    """英文独占的日程行必须保留，纯复述英文段仍被过滤。"""
    body = _chinese_with_english_metadata()

    selected = select_analysis_body(body)

    assert "Time & Date: 10:00 AM-11:00 AM, December 6 (Sunday)" in selected
    assert "Venue: Room 1001, Research Complex" in selected
    assert "Speaker: Prof. Ziliang WU" in selected
    assert "only repeats the Chinese abstract" not in selected


def test_select_analysis_body_short_text_unchanged() -> None:
    """未达到双语对照阈值时原样返回。"""
    body = "中文一句话。\nEnglish sentence."

    assert select_analysis_body(body) == body


def test_select_analysis_body_other_language_unchanged() -> None:
    """未实现的语言模式先按原文返回。"""
    _, _, body = _bilingual_body()

    assert select_analysis_body(body, "en") == body


def test_analyze_email_sends_only_chinese_part() -> None:
    """analyzer 送入模型的正文已去掉英文对照段。"""
    seen: dict[str, str] = {}

    async def chat(settings, messages):
        seen["user"] = messages[-1]["content"]
        return json.dumps(VALID_ANALYSIS, ensure_ascii=False)

    chinese, _, body = _bilingual_body()

    async def run() -> None:
        await analyze_email(
            WorkerSettings(),
            subject="活动通知",
            sender="a@b.c",
            received_at="2026-11-23T09:00:00+08:00",
            attachment_names=[],
            body_text=body,
            chat=chat,
        )

    asyncio.run(run())

    assert chinese in seen["user"]
    assert "English duplicate" not in seen["user"]
    assert "分析语言：中文" in seen["user"]


def test_analyze_email_sends_english_time_and_venue() -> None:
    """中文摘要 + 英文日程行时，模型必须能看到时间与地点。"""
    seen: dict[str, str] = {}

    async def chat(settings, messages):
        seen["user"] = messages[-1]["content"]
        return json.dumps(VALID_ANALYSIS, ensure_ascii=False)

    async def run() -> None:
        await analyze_email(
            WorkerSettings(),
            subject="SSE TALK | #194 Hydrogels",
            sender="sse@cuhk.edu.cn",
            received_at="2026-12-04T15:11:21+08:00",
            attachment_names=[],
            body_text=_chinese_with_english_metadata(),
            chat=chat,
        )

    asyncio.run(run())

    assert "Time & Date: 10:00 AM-11:00 AM, December 6 (Sunday)" in seen["user"]
    assert "Venue: Room 1001, Research Complex" in seen["user"]
    assert "only repeats the Chinese abstract" not in seen["user"]
