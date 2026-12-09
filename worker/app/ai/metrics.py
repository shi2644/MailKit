"""金标准与模型输出的逐字段对比指标。"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from jsonschema import Draft202012Validator

from worker.app.ai.analyzer import load_schema

NUMERIC_KEYS = (
    "schema_valid",
    "intent_accuracy",
    "impact_accuracy",
    "complexity_accuracy",
    "is_event_accuracy",
    "times_f1",
    "links_f1",
    "key_points_f1",
    "notes_f1",
    "precautions_f1",
    "summary_similarity",
    "schedule_summary_similarity",
    "overall_score",
)


def _normalize(value: Any) -> str:
    """去掉空白并转小写，降低排版差异。"""
    return re.sub(r"\s+", "", str(value or "")).lower()


def _bigrams(value: Any) -> set[str]:
    """字符二元组集合，用于中文短文本相似度。"""
    text = _normalize(value)
    if len(text) < 2:
        return {text} if text else set()
    return {text[index : index + 2] for index in range(len(text) - 1)}


def _similarity(gold: Any, predicted: Any) -> float:
    """Jaccard 相似度；两者都为空时按 1 处理。"""
    left, right = _bigrams(gold), _bigrams(predicted)
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _set_f1(gold_items: list[str], predicted_items: list[str]) -> float:
    """集合 F1；两者都为空时按 1 处理。"""
    gold, predicted = set(gold_items), set(predicted_items)
    if not gold and not predicted:
        return 1.0
    if not gold or not predicted:
        return 0.0
    overlap = len(gold & predicted)
    precision = overlap / len(predicted)
    recall = overlap / len(gold)
    if precision + recall == 0:
        return 0.0
    return 2 * precision * recall / (precision + recall)


def _guess(data: dict[str, Any]) -> dict[str, Any]:
    value = data.get("guess")
    return value if isinstance(value, dict) else {}


def _times(items: Any) -> list[str]:
    """时间集合键：只看语义与起止字段，不看 raw 表述。"""
    result: list[str] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        key = "|".join(
            str(item.get(field) or "")
            for field in (
                "type",
                "start_date",
                "start_time",
                "end_date",
                "end_time",
            )
        )
        result.append(key)
    return result


def _links(guess: dict[str, Any]) -> list[str]:
    """所有事项中的链接 URL。"""
    urls: list[str] = []
    for point in guess.get("key_points") or []:
        if not isinstance(point, dict):
            continue
        for link in point.get("links") or []:
            if isinstance(link, dict) and link.get("url"):
                urls.append(str(link["url"]).strip())
            elif isinstance(link, str):
                urls.append(link.strip())
    return urls


def _subjects(guess: dict[str, Any]) -> list[str]:
    """事项主题集合。"""
    return [
        _normalize(point.get("subject"))
        for point in guess.get("key_points") or []
        if isinstance(point, dict) and point.get("subject")
    ]


def _notes(guess: dict[str, Any]) -> list[str]:
    """所有事项的补充信息。"""
    return [
        _normalize(note)
        for point in guess.get("key_points") or []
        if isinstance(point, dict)
        for note in point.get("notes") or []
        if isinstance(note, str)
    ]


def _precautions(guess: dict[str, Any]) -> list[str]:
    """注意事项集合。"""
    return [
        _normalize(item)
        for item in guess.get("precautions") or []
        if isinstance(item, str)
    ]


def _schema_errors(data: dict[str, Any]) -> list[str]:
    """schema 错误路径摘要。"""
    validator = Draft202012Validator(load_schema())
    errors = sorted(validator.iter_errors(data), key=lambda item: list(item.path))
    return [
        f"{'/'.join(str(part) for part in error.path) or '$'}:{error.validator}"
        for error in errors[:8]
    ]


def compare_analysis(
    gold: dict[str, Any],
    predicted: dict[str, Any],
) -> dict[str, Any]:
    """对比一份金标准与模型输出。

    Args:
        gold: 人工确认的完整 JSON。
        predicted: 当前 skill 的完整输出。

    Returns:
        逐字段指标、错误字段列表与综合分。
    """
    gold_guess = _guess(gold)
    predicted_guess = _guess(predicted)

    schema_errors = _schema_errors(predicted)
    schema_valid = not schema_errors

    gold_intent = (gold_guess.get("intent") or {}).get("primary")
    predicted_intent = (predicted_guess.get("intent") or {}).get("primary")
    intent_accuracy = 1.0 if gold_intent == predicted_intent else 0.0

    gold_impact = (gold_guess.get("missed_impact") or {}).get("category")
    predicted_impact = (predicted_guess.get("missed_impact") or {}).get("category")
    impact_accuracy = 1.0 if gold_impact == predicted_impact else 0.0

    gold_complexity = (gold_guess.get("complexity") or {}).get("level")
    predicted_complexity = (predicted_guess.get("complexity") or {}).get("level")
    complexity_accuracy = (
        1.0 if gold_complexity == predicted_complexity else 0.0
    )

    is_event_accuracy = (
        1.0 if gold_guess.get("is_event") == predicted_guess.get("is_event") else 0.0
    )

    times_f1 = _set_f1(_times(gold_guess.get("times")), _times(predicted_guess.get("times")))
    links_f1 = _set_f1(_links(gold_guess), _links(predicted_guess))
    key_points_f1 = _set_f1(_subjects(gold_guess), _subjects(predicted_guess))
    notes_f1 = _set_f1(_notes(gold_guess), _notes(predicted_guess))
    precautions_f1 = _set_f1(_precautions(gold_guess), _precautions(predicted_guess))
    summary_similarity = _similarity(
        gold_guess.get("summary"), predicted_guess.get("summary")
    )
    schedule_similarity = _similarity(
        gold_guess.get("schedule_summary"),
        predicted_guess.get("schedule_summary"),
    )

    errors: list[str] = []
    if not schema_valid:
        errors.append("schema")
    if not intent_accuracy:
        errors.append("intent.primary")
    if not impact_accuracy:
        errors.append("missed_impact.category")
    if not complexity_accuracy:
        errors.append("complexity.level")
    if not is_event_accuracy:
        errors.append("is_event")
    if times_f1 < 0.8:
        errors.append("times")
    if links_f1 < 0.8:
        errors.append("links")
    if key_points_f1 < 0.8:
        errors.append("key_points")
    if notes_f1 < 0.7:
        errors.append("notes")
    if precautions_f1 < 0.7:
        errors.append("precautions")
    if summary_similarity < 0.55:
        errors.append("summary")
    if schedule_similarity < 0.55:
        errors.append("schedule_summary")

    metrics = {
        "schema_valid": 1.0 if schema_valid else 0.0,
        "schema_errors": schema_errors,
        "intent_accuracy": intent_accuracy,
        "impact_accuracy": impact_accuracy,
        "complexity_accuracy": complexity_accuracy,
        "is_event_accuracy": is_event_accuracy,
        "times_f1": round(times_f1, 4),
        "links_f1": round(links_f1, 4),
        "key_points_f1": round(key_points_f1, 4),
        "notes_f1": round(notes_f1, 4),
        "precautions_f1": round(precautions_f1, 4),
        "summary_similarity": round(summary_similarity, 4),
        "schedule_summary_similarity": round(schedule_similarity, 4),
        "errors": errors,
    }
    metrics["overall_score"] = round(
        sum(float(metrics[key]) for key in NUMERIC_KEYS if key != "overall_score")
        / (len(NUMERIC_KEYS) - 1),
        4,
    )
    return metrics


def aggregate_metrics(items: list[dict[str, Any]]) -> dict[str, Any]:
    """汇总多封金标准的平均指标与错误类型分布。"""
    if not items:
        return {
            "succeeded": 0,
            "error_counts": {},
            **{key: 0.0 for key in NUMERIC_KEYS},
        }
    counts = Counter(
        error
        for item in items
        for error in (item.get("errors") or [])
    )
    result: dict[str, Any] = {
        "succeeded": len(items),
        "error_counts": dict(counts.most_common()),
    }
    for key in NUMERIC_KEYS:
        result[key] = round(
            sum(float(item.get(key) or 0) for item in items) / len(items),
            4,
        )
    return result
