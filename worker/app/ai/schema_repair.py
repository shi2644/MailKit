"""模型输出的结构修复：在 schema 校验前把常见偏差纠回 0.7 schema。

移植自 `skill/email-analysis/scripts/regen_with_model.py` 的 `repair()`，
并补充：顶层字段收敛、`source` 用我们已知的邮件信息兜底填充。
只修正结构与枚举，不改变语义判断；不打印任何邮件内容。
"""

from __future__ import annotations

import re
from typing import Any

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

GUESS_KEYS = {
    "complexity",
    "summary",
    "schedule_summary",
    "times",
    "key_points",
    "precautions",
    "speech",
    "intent",
    "is_event",
    "interest_points",
    "missed_impact",
    "events",
}
TIME_KEYS = (
    "kind",
    "type",
    "start_date",
    "start_time",
    "end_date",
    "end_time",
    "raw",
    "confidence",
)
KP_KEYS = (
    "subject",
    "status",
    "location",
    "materials",
    "fee",
    "channel",
    "links",
    "notes",
    "confidence",
)
IMPACT_ALIASES = {
    "影响学业": "影响成绩",
    "学业影响": "影响成绩",
    "成绩影响": "影响成绩",
    "经济损失": "财务损失",
    "金钱损失": "财务损失",
    "社交损失": "错过活动",
    "错过报名": "错过活动",
    "无影响": "无实质影响",
    "无实质损失": "无实质影响",
}
IMPACT_CATEGORIES = {
    "影响学籍",
    "影响毕业",
    "影响成绩",
    "影响教学",
    "财务损失",
    "安全风险",
    "错过活动",
    "无实质影响",
    "其他",
}
SPEECH_ACTS = {"请求", "承诺", "拒绝", "告知", "确认", "威胁", "道歉", "感谢", "催促"}
EMOTIONS = {"中性", "焦急", "不满", "强硬", "友好"}
INTENSITIES = {"low", "medium", "high"}
INTENTS = {
    "需报名",
    "需提交",
    "需回复",
    "需有条件回复",
    "需审批",
    "需决策",
    "需提供材料",
    "仅知会",
}
TIME_TYPES = {
    "event",
    "registration",
    "payment",
    "exam",
    "reply",
    "deadline",
    "effective",
}
#: raw 统一为「含义：时间」；模型未写含义时按 type/kind 兜底。
TIME_LABELS = {
    ("event", "point"): "活动时间",
    ("event", "range"): "活动时间",
    ("registration", "point"): "报名截止时间",
    ("registration", "range"): "报名时间",
    ("payment", "point"): "缴费截止时间",
    ("payment", "range"): "缴费时间",
    ("exam", "point"): "考试时间",
    ("exam", "range"): "考试时间",
    ("reply", "point"): "回复截止时间",
    ("reply", "range"): "回复时间",
    ("deadline", "point"): "截止时间",
    ("deadline", "range"): "截止时间",
    ("effective", "point"): "生效时间",
    ("effective", "range"): "生效时间",
}
#: 已带「含义：」前缀；开头不能是纯数字，避免把 10:00 当成含义。
RAW_LABEL_RE = re.compile(r"^\s*[^：:\n0-9]{1,20}\s*[：:]\s*")
#: note / precaution 的「含义：内容」；不以数字开头，避免把时间当含义。
LABELED_TEXT_RE = re.compile(
    r"^\s*([^：:\n0-9][^：:\n]{0,19})\s*[：:]\s*(.+?)\s*$",
    re.DOTALL,
)
CATEGORIES = {
    "演出",
    "学术会议",
    "讲座",
    "社团招新",
    "体育赛事",
    "招聘宣讲",
    "志愿服务",
    "竞赛",
    "工作坊",
    "展览",
    "其他",
}


def _clamp(value: Any, default: float) -> float:
    """把置信度/分数收敛到 0–1 的两位小数。"""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        value = default
    return round(max(0.0, min(1.0, float(value))), 2)


def _clean_date(value: Any) -> str | None:
    return value if isinstance(value, str) and DATE_RE.match(value) else None


def _clean_time(value: Any) -> str | None:
    return value if isinstance(value, str) and TIME_RE.match(value) else None


def _clean_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _labeled_text(value: Any, default_label: str) -> str:
    """把一条补充信息/要求统一成「含义：内容」，统一使用中文冒号。"""
    text = " ".join(str(value).split())
    match = LABELED_TEXT_RE.match(text)
    if match is not None:
        label = match.group(1).strip()
        content = match.group(2).strip()
        if label and content:
            return f"{label}：{content}"
    return f"{default_label}：{text}" if text else ""


def _clean_labeled_list(value: Any, default_label: str) -> list[str]:
    """清理 note / precaution 列表：去空、补含义、保序去重。"""
    items: list[str] = []
    for raw in value if isinstance(value, list) else []:
        if not isinstance(raw, str) or not raw.strip():
            continue
        normalized = _labeled_text(raw, default_label)
        if normalized and normalized not in items:
            items.append(normalized)
    return items


def _with_time_meaning(raw: str, time_type: str, kind: str) -> str:
    """给时间摘录补上「含义：」前缀；已有含义时保持原样。"""
    text = raw.strip()
    if not text or RAW_LABEL_RE.match(text):
        return text
    label = TIME_LABELS.get((time_type, kind), "时间")
    return f"{label}：{text}"


def _repair_complexity(guess: dict[str, Any]) -> None:
    cx = guess.get("complexity")
    if not isinstance(cx, dict):
        cx = {}
    if isinstance(cx.get("summary"), str) and not guess.get("summary"):
        guess["summary"] = cx["summary"]
    score = _clamp(cx.get("score"), 0.15)
    level = cx.get("level")
    if level not in ("low", "medium", "high"):
        level = "low" if score < 0.35 else "medium" if score < 0.70 else "high"
    guess["complexity"] = {"level": level, "score": score}


def _repair_schedule_summary(guess: dict[str, Any]) -> None:
    """补全日程标题并限制在 50 字内。"""
    summary = str(guess.get("summary") or "").strip()
    value = guess.get("schedule_summary")
    if not isinstance(value, str) or not value.strip():
        value = summary[:50] or "邮件日程"
    guess["schedule_summary"] = value.strip()[:50]


def _repair_times(container: dict[str, Any]) -> None:
    times: list[dict[str, Any]] = []
    for item in container.get("times") or []:
        if not isinstance(item, dict):
            continue
        cleaned = {key: item.get(key) for key in TIME_KEYS}
        cleaned["start_date"] = _clean_date(cleaned.get("start_date"))
        cleaned["start_time"] = _clean_time(cleaned.get("start_time"))
        cleaned["end_date"] = _clean_date(cleaned.get("end_date"))
        cleaned["end_time"] = _clean_time(cleaned.get("end_time"))
        if not (
            cleaned.get("kind") == "range"
            and cleaned["end_date"]
        ):
            # 只有起点没有终点按时间点处理
            cleaned["kind"] = "point"
            cleaned["end_date"] = None
            cleaned["end_time"] = None
        if cleaned.get("type") not in TIME_TYPES:
            cleaned["type"] = "event"
        raw = cleaned.get("raw")
        if not isinstance(raw, str) or not raw.strip():
            raw = " ".join(
                filter(None, [cleaned.get("start_date"), cleaned.get("start_time")])
            )
        cleaned["raw"] = _with_time_meaning(raw, cleaned["type"], cleaned["kind"])
        cleaned["confidence"] = _clamp(cleaned.get("confidence"), 0.6)
        if cleaned["raw"]:
            times.append(cleaned)
    container["times"] = times


def _clean_links(value: Any) -> list[dict[str, Any]]:
    """链接只保留「描述 + http(s) 链接 + 置信度 ≥0.9」的对象。"""
    links: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in value if isinstance(value, list) else []:
        if isinstance(item, str):
            url, description, confidence = item.strip(), "正文链接", 0.95
        elif isinstance(item, dict):
            url = str(item.get("url") or "").strip()
            description = str(item.get("description") or "正文链接").strip()
            confidence = _clamp(item.get("confidence"), 0.95)
        else:
            continue
        if not url.startswith(("http://", "https://")) or url in seen:
            continue
        if confidence < 0.9:
            continue
        seen.add(url)
        links.append(
            {
                "description": description[:50] or "正文链接",
                "url": url,
                "confidence": round(confidence, 2),
            }
        )
    return links


def _merge_qr_links(guess: dict[str, Any], qr_links: list[str]) -> None:
    """把接入层解码出的二维码链接补到第一条事项，按 URL 去重。"""
    if not qr_links:
        return
    key_points = [point for point in guess.get("key_points") or [] if isinstance(point, dict)]
    if not key_points:
        # 多事件模式下顶层 key_points 可能为空：建一条「邮件内链接」承载，
        # 保证二维码链接不丢失（前端在详情区展示顶层链接）。
        key_points = [
            {
                "subject": "邮件内链接",
                "status": None,
                "location": None,
                "materials": [],
                "fee": None,
                "channel": None,
                "links": [],
                "notes": [],
                "confidence": 0.5,
            }
        ]
        guess["key_points"] = key_points
    target = key_points[0]
    existing = {
        str(link.get("url"))
        for point in key_points
        for link in point.get("links") or []
        if isinstance(link, dict)
    }
    for url in qr_links:
        if not url.startswith(("http://", "https://")) or url in existing:
            continue
        target["links"].append(
            {"description": "二维码链接", "url": url, "confidence": 0.95}
        )
        existing.add(url)


def _repair_key_points(
    container: dict[str, Any], *, ensure_one: bool = True
) -> None:
    key_points: list[dict[str, Any]] = []
    for item in container.get("key_points") or []:
        if not isinstance(item, dict):
            continue
        cleaned: dict[str, Any] = {key: item.get(key) for key in KP_KEYS}
        cleaned["subject"] = str(cleaned.get("subject") or "未命名事项")
        for key in ("status", "location", "fee", "channel"):
            cleaned[key] = (
                cleaned.get(key) if isinstance(cleaned.get(key), str) else None
            )
        cleaned["materials"] = _clean_string_list(cleaned.get("materials"))
        cleaned["notes"] = _clean_labeled_list(cleaned.get("notes"), "补充")
        cleaned["links"] = _clean_links(cleaned.get("links"))
        cleaned["confidence"] = _clamp(cleaned.get("confidence"), 0.85)
        key_points.append(cleaned)
    if ensure_one and not key_points:
        key_points.append(
            {
                "subject": "邮件内容",
                "status": None,
                "location": None,
                "materials": [],
                "fee": None,
                "channel": None,
                "links": [],
                "notes": [],
                "confidence": 0.5,
            }
        )
    container["key_points"] = key_points


def _repair_precautions(container: dict[str, Any]) -> None:
    """注意事项统一为「含义：内容」，无内容时输出空列表。"""
    container["precautions"] = _clean_labeled_list(
        container.get("precautions"), "要求"
    )


def _repair_events(guess: dict[str, Any]) -> None:
    """把 `events` 收敛为 ≥2 条的有效事件列表；单条或无效时清空，
    由前端回退到单卡模式（与旧数据一致）。"""
    events: list[dict[str, Any]] = []
    for item in guess.get("events") or []:
        if not isinstance(item, dict):
            continue
        event: dict[str, Any] = {}
        summary = item.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            summary = str(guess.get("summary") or "原邮件未生成摘要，请查看原邮件。")
        event["summary"] = summary.strip()
        schedule = item.get("schedule_summary")
        if not isinstance(schedule, str) or not schedule.strip():
            schedule = event["summary"]
        event["schedule_summary"] = schedule.strip()[:50]
        event["times"] = item.get("times")
        event["key_points"] = item.get("key_points")
        event["precautions"] = item.get("precautions")
        _repair_times(event)
        _repair_key_points(event, ensure_one=False)
        _repair_precautions(event)
        events.append(event)
    guess["events"] = events if len(events) >= 2 else []


def _repair_speech(guess: dict[str, Any]) -> None:
    speech = guess.get("speech")
    if not isinstance(speech, dict):
        speech = {}
    acts = [act for act in _clean_string_list(speech.get("acts")) if act in SPEECH_ACTS]
    primary = speech.get("primary_act")
    if primary not in SPEECH_ACTS:
        primary = acts[0] if acts else "告知"
    if not acts:
        acts = [primary]
    emotion = speech.get("emotion")
    if emotion not in EMOTIONS:
        emotion = "中性"
    intensity = speech.get("intensity")
    if intensity not in INTENSITIES:
        intensity = "low"
    guess["speech"] = {
        "acts": acts,
        "primary_act": primary,
        "emotion": emotion,
        "intensity": intensity,
        "confidence": _clamp(speech.get("confidence"), 0.6),
        "evidence": _clean_string_list(speech.get("evidence")),
    }


def _repair_intent(guess: dict[str, Any]) -> None:
    intent = guess.get("intent")
    if not isinstance(intent, dict):
        intent = {}
    all_intents = [
        item for item in _clean_string_list(intent.get("all")) if item in INTENTS
    ]
    primary = intent.get("primary")
    if primary not in INTENTS:
        primary = all_intents[0] if all_intents else "仅知会"
    if not all_intents:
        all_intents = [primary]
    guess["intent"] = {
        "primary": primary,
        "all": all_intents,
        "confidence": _clamp(intent.get("confidence"), 0.6),
    }


def _repair_interest_points(guess: dict[str, Any]) -> None:
    interest = guess.get("interest_points")
    if isinstance(interest, dict):
        category = interest.get("category")
        if category not in CATEGORIES:
            category = "其他"
        tags = _clean_string_list(interest.get("tags")) or ["未提取活动主题"]
        guess["interest_points"] = {"category": category, "tags": tags}
    elif guess.get("is_event"):
        guess["interest_points"] = {
            "category": "其他",
            "tags": ["未提取活动主题"],
        }
    if guess.get("is_event") is False:
        guess["interest_points"] = None


def _repair_impact(guess: dict[str, Any]) -> None:
    impact = guess.get("missed_impact")
    if not isinstance(impact, dict):
        impact = {}
    category = impact.get("category")
    if category not in IMPACT_CATEGORIES:
        impact["category"] = IMPACT_ALIASES.get(category, "其他")
    impact["score"] = _clamp(impact.get("score"), 0.15)
    if (
        not isinstance(impact.get("description"), str)
        or not impact["description"].strip()
    ):
        impact["description"] = "错过该邮件所述事项可能带来一定影响，建议查看原邮件确认。"
    guess["missed_impact"] = impact


def repair_analysis(
    data: dict[str, Any],
    *,
    subject: str,
    sender_name: str | None,
    sender_address: str,
    received_at: str,
    qr_links: list[str] | None = None,
) -> dict[str, Any]:
    """把模型输出收敛到可校验的结构。

    Args:
        data: 模型解析出的 JSON。
        subject: 邮件主题（用于补全 source）。
        sender_name: 发件人显示名。
        sender_address: 发件人地址。
        received_at: 收件时间（ISO8601）。
        qr_links: 接入层从二维码图片解码出的链接，补入 key_points。

    Returns:
        修复后的完整对象（顶层仅保留 schema 允许的四个键）。
    """
    source = data.get("source") if isinstance(data.get("source"), dict) else {}
    from_value = source.get("from") if isinstance(source.get("from"), dict) else {}
    cleaned_source = {
        "subject": str(source.get("subject") or subject),
        "from": {
            "name": (
                from_value.get("name")
                if isinstance(from_value.get("name"), str)
                else sender_name
            ),
            "address": str(from_value.get("address") or sender_address),
        },
        "received_at": str(source.get("received_at") or received_at),
    }

    guess = data.get("guess") if isinstance(data.get("guess"), dict) else {}
    guess = {key: guess[key] for key in guess if key in GUESS_KEYS}
    guess["is_event"] = bool(guess.get("is_event"))
    _repair_complexity(guess)
    if not isinstance(guess.get("summary"), str) or not guess["summary"].strip():
        guess["summary"] = "原邮件未生成摘要，请查看原邮件。"
    _repair_schedule_summary(guess)
    _repair_times(guess)
    _repair_events(guess)
    # 多事件邮件的顶层 key_points 保持空（信息在各事件内），不补占位条。
    _repair_key_points(guess, ensure_one=not guess.get("events"))
    _repair_precautions(guess)
    _merge_qr_links(guess, qr_links or [])
    _repair_speech(guess)
    _repair_intent(guess)
    _repair_interest_points(guess)
    _repair_impact(guess)

    return {
        "schema_version": "0.7",
        "source": cleaned_source,
        "guess": guess,
        "overall_confidence": _clamp(data.get("overall_confidence"), 0.5),
    }
