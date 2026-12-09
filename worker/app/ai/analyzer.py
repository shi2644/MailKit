"""校园邮件 AI 研判：按 `skill/email-analysis` 的规则调用大模型。

- 系统提示词来自 `skill/email-analysis/SKILL.md`（随镜像分发）；
- 输入：主题、发件人、收件时间、附件文件名、正文；
- 输出：必须通过 `assets/output.schema.json` 校验，并按权重表复算
  `overall_confidence`；
- 不把邮件正文、附件内容或 API Key 写入日志。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
from jsonschema import Draft202012Validator

from worker.app.ai.language import select_analysis_body
from worker.app.ai.schema_repair import repair_analysis
from worker.app.core.config import WorkerSettings

logger = logging.getLogger(__name__)

SKILL_DIR = Path(__file__).resolve().parents[3] / "skill" / "email-analysis"
PROMPT_VERSION = "email-analysis-0.7"
INSTRUCTION = (
    "你是校园邮件结构化解析器。严格按给定规则与 JSON Schema 分析这封邮件，"
    "只输出一个 JSON 对象，不要 markdown 代码块，不要解释。所有字段必须齐全。"
)
_CODE_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
_MAX_ATTEMPTS = 2
#: 单封邮件送入模型的正文上限，避免超长正文撑爆上下文。
MAX_BODY_CHARS = 40000

#: overall_confidence 的块权重与短板封顶规则（与 skill 的检查脚本一致）。
_WEIGHTS = {
    "times": 0.35,
    "key_points": 0.30,
    "intent": 0.25,
    "speech": 0.10,
}
_DEADLINE_TYPES = {"registration", "payment", "reply", "deadline"}
_FLOOR_THRESHOLD = 0.5
_FLOOR_CAP = 0.6


class AnalysisError(Exception):
    """AI 研判失败（调用失败、输出非法等）；消息不含邮件内容。"""


@dataclass(frozen=True)
class AnalysisResult:
    """一次成功的 AI 研判结果。"""

    data: dict[str, Any]
    model: str
    latency_ms: int


@lru_cache(maxsize=1)
def load_system_prompt() -> str:
    """读取 skill 的规则与 schema，拼接系统提示词。

    与 skill 自带的模型脚本保持一致：规则与完整 schema 都放进提示词，
    模型照着 schema 输出的成功率更高。
    """
    skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    schema_text = (SKILL_DIR / "assets" / "output.schema.json").read_text(
        encoding="utf-8"
    )
    return (
        f"{INSTRUCTION}\n\n<规则>\n{skill_md}\n</规则>\n\n"
        f"<schema>\n{schema_text}\n</schema>"
    )


@lru_cache(maxsize=1)
def load_schema() -> dict[str, Any]:
    """读取输出 JSON Schema。"""
    return json.loads(
        (SKILL_DIR / "assets" / "output.schema.json").read_text(encoding="utf-8")
    )


def _event_items(guess: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """顶层字段 + 各事件内的同名字段并集（多事件模式下顶层可能为空）。"""
    items = [
        item for item in guess.get(key) or [] if isinstance(item, dict)
    ]
    for event in guess.get("events") or []:
        if isinstance(event, dict):
            items.extend(
                item for item in event.get(key) or [] if isinstance(item, dict)
            )
    return items


def compute_overall_confidence(guess: dict[str, Any]) -> float:
    """按 skill 的权重表复算 overall_confidence。"""
    blocks: dict[str, float] = {
        "intent": float(guess["intent"]["confidence"]),
        "speech": float(guess["speech"]["confidence"]),
    }
    key_points = _event_items(guess, "key_points")
    if key_points:
        blocks["key_points"] = min(
            float(item["confidence"]) for item in key_points
        )
    times = _event_items(guess, "times")
    if times:
        total = 0.0
        weight_sum = 0.0
        for item in times:
            is_deadline_point = (
                item.get("kind") == "point"
                and item.get("type") in _DEADLINE_TYPES
            )
            weight = 1.5 if is_deadline_point else 1.0
            total += float(item["confidence"]) * weight
            weight_sum += weight
        blocks["times"] = total / weight_sum

    weight_sum = sum(_WEIGHTS[name] for name in blocks)
    weighted = sum(_WEIGHTS[name] * value for name, value in blocks.items())
    raw = weighted / weight_sum
    if min(blocks.values()) < _FLOOR_THRESHOLD:
        raw = min(raw, _FLOOR_CAP)
    return round(raw, 2)


def _few_shot_block(examples: list[dict[str, Any]] | None) -> str:
    """把人工确认的示例压缩成提示词片段；只保留 guess 与置信度。"""
    if not examples:
        return ""
    rendered: list[str] = []
    for index, example in enumerate(examples[:2], start=1):
        guess = example.get("guess")
        if not isinstance(guess, dict):
            continue
        subset = {
            # 旧金标准可能带旧版本号：统一展示当前版本，避免误导模型。
            "schema_version": PROMPT_VERSION.split("-")[-1],
            "guess": guess,
            "overall_confidence": example.get("overall_confidence"),
        }
        rendered.append(
            f"示例 {index}：\n{json.dumps(subset, ensure_ascii=False)}"
        )
    if not rendered:
        return ""
    return (
        "\n\n<few_shot_examples>\n"
        "以下是人工确认的优质示例，仅参考判断口径、字段详略和表达方式；"
        "不得照抄与当前邮件无关的事实。\n"
        + "\n\n".join(rendered)
        + "\n</few_shot_examples>"
    )


def build_messages(
    *,
    subject: str,
    sender: str,
    received_at: str,
    attachment_names: list[str],
    body_text: str,
    analysis_language: str = "zh",
    qr_links: list[str] | None = None,
    few_shot_examples: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    """构造 chat/completions 的消息体。"""
    attachments = "、".join(attachment_names) if attachment_names else "无"
    body = body_text or "（无正文）"
    if len(body) > MAX_BODY_CHARS:
        body = f"{body[:MAX_BODY_CHARS]}\n（正文过长，已截断）"
    language = "中文" if analysis_language == "zh" else analysis_language
    qr_text = "\n".join(f"- {url}" for url in qr_links or []) or "无"
    user = (
        f"主题：{subject}\n"
        f"发件人：{sender}\n"
        f"收件时间：{received_at}\n"
        f"分析语言：{language}\n"
        f"附件：{attachments}\n"
        f"二维码识别链接（已从图片解码，description 用「二维码链接」）：\n{qr_text}\n"
        f"正文：\n{body}"
    )
    return [
        {
            "role": "system",
            "content": load_system_prompt() + _few_shot_block(few_shot_examples),
        },
        {"role": "user", "content": user},
    ]


ChatCall = Callable[[WorkerSettings, list[dict[str, str]]], Awaitable[str]]


async def _default_chat(
    settings: WorkerSettings, messages: list[dict[str, str]]
) -> str:
    """调用 OpenAI 兼容的 chat/completions 接口，返回文本内容。"""
    payload = {
        "model": settings.llm_model,
        "messages": messages,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "max_tokens": 8000,
    }
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key.get_secret_value()}",
        "Content-Type": "application/json",
    }
    url = f"{settings.llm_base_url.rstrip('/')}/chat/completions"

    last_error: Exception | None = None
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(
                timeout=settings.llm_timeout_seconds
            ) as client:
                response = await client.post(url, headers=headers, json=payload)
            if response.status_code == 429 or response.status_code >= 500:
                raise RuntimeError(f"HTTP {response.status_code}")
            response.raise_for_status()
            data = response.json()
            return str(data["choices"][0]["message"]["content"])
        except (httpx.HTTPError, KeyError, IndexError, ValueError, RuntimeError) as exc:
            last_error = exc
            if attempt < 2:
                await asyncio.sleep(min(2 ** (attempt + 1), 10))
    raise AnalysisError("大模型接口调用失败") from last_error


def _parse_json(content: str) -> dict[str, Any]:
    """去掉可能的 markdown 代码块并解析 JSON。"""
    cleaned = _CODE_FENCE.sub("", content.strip())
    try:
        data = json.loads(cleaned)
    except ValueError as exc:
        raise AnalysisError("模型输出不是有效 JSON") from exc
    if not isinstance(data, dict):
        raise AnalysisError("模型输出不是 JSON 对象")
    return data


def _schema_errors(data: dict[str, Any]) -> list[str]:
    """返回 schema 校验错误摘要（只含字段路径，不含邮件内容）。"""
    validator = Draft202012Validator(load_schema())
    errors = sorted(validator.iter_errors(data), key=lambda err: list(err.path))
    return [
        f"{'/'.join(str(part) for part in error.path) or '$'}: {error.validator}"
        for error in errors[:8]
    ]


async def analyze_email(
    settings: WorkerSettings,
    *,
    subject: str,
    sender: str,
    received_at: str,
    attachment_names: list[str],
    body_text: str,
    sender_name: str | None = None,
    sender_address: str = "",
    qr_links: list[str] | None = None,
    few_shot_examples: list[dict[str, Any]] | None = None,
    chat: ChatCall | None = None,
) -> AnalysisResult:
    """调用大模型完成一封邮件的研判。

    Args:
        settings: Worker 配置（接口地址、Key、模型）。
        subject: 邮件主题。
        sender: 发件人（姓名与地址，用于提示词）。
        received_at: 收件时间（ISO8601）。
        attachment_names: 附件文件名列表。
        body_text: 还原后的正文。
        sender_name: 发件人显示名；用于补全结果中的 source.from。
        sender_address: 发件人地址；用于补全结果中的 source.from。
        qr_links: 接入层从二维码图片解码出的 http(s) 链接。
        few_shot_examples: 人工确认的金标准示例，用于动态注入提示词。
        chat: 可注入的模型调用函数，测试时使用。

    Returns:
        通过 schema 校验的研判结果。

    Raises:
        AnalysisError: 调用失败或输出始终不合法。
    """
    call = chat or _default_chat
    messages = build_messages(
        subject=subject,
        sender=sender,
        received_at=received_at,
        attachment_names=attachment_names,
        body_text=select_analysis_body(body_text, settings.analysis_language),
        analysis_language=settings.analysis_language,
        qr_links=qr_links,
        few_shot_examples=few_shot_examples,
    )

    started = asyncio.get_running_loop().time()
    data: dict[str, Any] | None = None
    for attempt in range(_MAX_ATTEMPTS):
        content = await call(settings, messages)
        try:
            candidate = _parse_json(content)
        except AnalysisError:
            if attempt == 0:
                messages = [
                    *messages,
                    {
                        "role": "user",
                        "content": "上一个输出不是有效 JSON，请严格只输出一个 JSON 对象。",
                    },
                ]
                continue
            raise

        data = repair_analysis(
            candidate,
            subject=subject,
            sender_name=sender_name,
            sender_address=sender_address,
            received_at=received_at,
            qr_links=qr_links,
        )
        errors = _schema_errors(data)
        if not errors:
            break
        if attempt == 0:
            messages = [
                *messages,
                {
                    "role": "user",
                    "content": (
                        "上一个输出未通过 Schema 校验，请修正后重新输出完整 JSON。"
                        f"问题字段：{'; '.join(errors)}"
                    ),
                },
            ]
            data = None
            continue
        raise AnalysisError("模型输出不符合 Schema")

    if data is None:
        raise AnalysisError("模型输出不符合 Schema")

    try:
        data["overall_confidence"] = compute_overall_confidence(data["guess"])
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
        raise AnalysisError("模型输出缺少必要字段") from exc

    latency_ms = int(
        (asyncio.get_running_loop().time() - started) * 1000
    )
    return AnalysisResult(
        data=data, model=settings.llm_model, latency_ms=latency_ms
    )
