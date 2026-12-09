"""AI 研判前的语言选择。

中英对照的双语邮件只把分析语言的主体部分交给模型，避免同一事实中英
各登记一次。当前默认中文；后续新增语言模式时在此扩展。
"""

from __future__ import annotations

import re

_CHINESE_RE = re.compile(r"[一-龥]")
_ENGLISH_WORD_RE = re.compile(r"[A-Za-z]{2,}")
_ENGLISH_CHAR_RE = re.compile(r"[A-Za-z]")
_SEGMENT_RE = re.compile(r"(?<=[。！？!?\n])")
#: 英文独占但承载结构化事实的行：带标签、链接、邮箱，或含数字（日期 /
#: 时刻 / 房间号 / 金额 / 电话）。这类行即使中文主体完整也必须保留，
#: 否则 Time & Date、Venue 等英文元信息会在双语过滤时丢失。
_STRUCTURED_ENGLISH_RE = re.compile(r"[:：]|https?://|www\.|\S+@\S+|\d")
#: 当前支持的分析语言；其他取值暂按原文返回。
SUPPORTED_LANGUAGES = ("zh",)


def select_analysis_body(body: str, language: str = "zh") -> str:
    """按分析语言选择送入模型的正文。

    Args:
        body: 还原后的邮件正文（可能中英双语）。
        language: 分析语言，默认 `zh`；后续支持英文模式。

    Returns:
        选中的正文；中文模式下，中英对照邮件只保留中文主体。
    """
    if language != "zh":
        return body
    return prefer_chinese(body)


def prefer_chinese(body: str) -> str:
    """中英对照双语邮件只保留中文部分。

    与 skill 自带脚本 `analyze_emails.py` 的判断一致：中文 ≥ 80 字且
    英文单词 ≥ 60 才视为双语对照；去掉英文段后中文主体必须仍保留
    60% 以上，否则按原文返回。

    英文独占的元信息行（标签、日期、时刻、房间号、链接等）保留在
    原位，避免 Time & Date / Venue 之类只出现在英文里的关键事实被
    过滤掉；仅去掉纯叙述的英文对照段。

    Args:
        body: 邮件正文。

    Returns:
        中文主体（含英文元信息行）；非双语对照或中文主体不完整时返回原文。
    """
    zh_total = len(_CHINESE_RE.findall(body))
    en_words = len(_ENGLISH_WORD_RE.findall(body))
    if zh_total < 80 or en_words < 60:
        return body

    kept: list[str] = []
    for segment in _SEGMENT_RE.split(body):
        if not segment.strip():
            kept.append(segment)
            continue
        zh = len(_CHINESE_RE.findall(segment))
        en = len(_ENGLISH_CHAR_RE.findall(segment))
        # 中文为主，或含中文的短标题行；纯数字/标点段保留
        keep = (zh and (zh * 3 >= en or len(segment) <= 100)) or not en
        # 英文叙述段默认丢弃，但带结构化事实的英文行必须保留
        if not keep and _STRUCTURED_ENGLISH_RE.search(segment):
            keep = True
        if keep:
            kept.append(segment)

    zh_body = "".join(kept)
    zh_kept = len(_CHINESE_RE.findall(zh_body))
    # 去掉英文段后中文主体必须仍然完整，否则按原文分析
    if zh_kept < max(80, int(zh_total * 0.6)):
        return body
    return zh_body
