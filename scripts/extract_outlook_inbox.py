"""从本机经典 Outlook 导出「收件箱」全部邮件到本地文件。

前提：经典 Outlook 已登录邮箱并完成同步。

用法（在项目根目录执行）：
    python scripts/extract_outlook_inbox.py
    python scripts/extract_outlook_inbox.py --out 数据/outlook_inbox --since 2025-01-01

输出：
    <out>/emails.jsonl      每行一封邮件（含正文 text/html 与元数据），可断点续跑
    <out>/attachments/      附件，按邮件序号分文件夹保存
    <out>/summary.csv       邮件摘要表
    <out>/meta.json         导出信息与统计
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import win32com.client

OL_FOLDER_INBOX = 6
OL_MAIL_CLASS = 43
LOCAL_TZ = datetime.now().astimezone().tzinfo


def safe_name(name: str, fallback: str = "attachment") -> str:
    """去掉 Windows 文件名非法字符，并限制长度。"""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (name or "").strip())
    return (cleaned or fallback)[:100]


def connect_outlook():
    try:
        outlook = win32com.client.Dispatch("Outlook.Application")
        namespace = outlook.GetNamespace("MAPI")
        inbox = namespace.GetDefaultFolder(OL_FOLDER_INBOX)
        # 触发一次访问，确认账户/配置文件已就绪
        _ = inbox.Items.Count
        return namespace, inbox
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(
            "无法连接经典 Outlook 的收件箱。\n"
            "请先打开「Outlook (classic)」，登录并等待邮件同步完成后重试。\n"
            f"原始错误：{exc}"
        ) from exc


def to_text(value) -> str:
    if value is None:
        return ""
    try:
        return str(value)
    except Exception:  # noqa: BLE001
        return ""


def to_local_iso(value) -> str:
    """Outlook 返回的是本地时间，但 pywin32 会错误地标成 UTC；这里补上真实时区。"""
    if not value:
        return ""
    try:
        naive = value.replace(tzinfo=None)
        return naive.replace(tzinfo=LOCAL_TZ).isoformat(timespec="seconds")
    except Exception:  # noqa: BLE001
        return to_text(value)


def load_done_ids(jsonl_path: Path) -> set[str]:
    done: set[str] = set()
    if not jsonl_path.exists():
        return done
    with jsonl_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            try:
                done.add(json.loads(line)["entry_id"])
            except Exception:  # noqa: BLE001
                continue
    return done


def export_mail(item, seq: int, out_dir: Path) -> dict:
    attachments_dir = out_dir / "attachments" / f"{seq:06d}"
    saved = []
    attachment_names = []
    try:
        count = item.Attachments.Count
    except Exception:  # noqa: BLE001
        count = 0
    for idx in range(1, count + 1):
        attachment = item.Attachments.Item(idx)
        name = to_text(attachment.FileName) or f"attachment_{idx}"
        attachment_names.append(name)
        try:
            attachments_dir.mkdir(parents=True, exist_ok=True)
            target = attachments_dir / f"{idx:02d}_{safe_name(name)}"
            attachment.SaveAsFile(str(target))
            saved.append(str(target.relative_to(out_dir)))
        except Exception as exc:  # noqa: BLE001
            saved.append(f"<保存失败: {exc}>")

    return {
        "entry_id": to_text(item.EntryID),
        "internet_message_id": to_text(getattr(item, "InternetMessageID", "")),
        "conversation_id": to_text(getattr(item, "ConversationID", "")),
        "subject": to_text(item.Subject),
        "sender_name": to_text(item.SenderName),
        "sender_email": to_text(item.SenderEmailAddress),
        "to": to_text(item.To),
        "cc": to_text(item.CC),
        "bcc": to_text(item.BCC),
        "received_at": to_local_iso(item.ReceivedTime),
        "sent_on": to_local_iso(getattr(item, "SentOn", "")),
        "unread": bool(getattr(item, "UnRead", False)),
        "categories": to_text(getattr(item, "Categories", "")),
        "body_text": to_text(item.Body),
        "body_html": to_text(getattr(item, "HTMLBody", "")),
        "attachment_names": attachment_names,
        "attachment_files": saved,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="导出经典 Outlook 收件箱全部邮件")
    parser.add_argument(
        "--out",
        default="数据/outlook_inbox",
        help="输出目录（默认：数据/outlook_inbox）",
    )
    parser.add_argument("--since", help="只导出该日期之后的邮件，格式 YYYY-MM-DD")
    parser.add_argument("--limit", type=int, help="最多导出多少封（调试用）")
    args = parser.parse_args()

    out_dir = Path(args.out).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / "emails.jsonl"
    done_ids = load_done_ids(jsonl_path)
    since = datetime.strptime(args.since, "%Y-%m-%d") if args.since else None

    namespace, inbox = connect_outlook()
    try:
        account = namespace.CurrentUser.Name
    except Exception:  # noqa: BLE001
        account = ""
    print(f"收件箱：{inbox.Name}（{inbox.Items.Count} 封），账户：{account}")
    print(f"输出目录：{out_dir}")

    items = inbox.Items
    try:
        items.Sort("[ReceivedTime]", True)
    except Exception:  # noqa: BLE001
        pass

    total = 0
    exported = 0
    skipped = 0
    errors = 0

    with jsonl_path.open("a", encoding="utf-8") as fh:
        item = items.GetFirst()
        while item is not None:
            total += 1
            try:
                if getattr(item, "Class", 0) != OL_MAIL_CLASS:
                    skipped += 1
                else:
                    received = getattr(item, "ReceivedTime", None)
                    if since is not None and received is not None:
                        if datetime(received.year, received.month, received.day) < since:
                            break  # 已按时间倒序，后面的都更早
                    entry_id = to_text(item.EntryID)
                    if entry_id in done_ids:
                        skipped += 1
                    else:
                        record = export_mail(item, exported + 1, out_dir)
                        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                        fh.flush()
                        done_ids.add(entry_id)
                        exported += 1
                        if args.limit and exported >= args.limit:
                            break
            except Exception as exc:  # noqa: BLE001
                errors += 1
                print(f"  [跳过] 第 {total} 封处理失败：{exc}")

            if total % 200 == 0:
                print(f"  已扫描 {total} 封，导出 {exported} 封……")
            item = items.GetNext()

    # 生成摘要 CSV
    summary_path = out_dir / "summary.csv"
    with summary_path.open("w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(
            ["序号", "收件时间", "发件人", "发件人邮箱", "主题", "附件数", "已读"]
        )
        index = 0
        with jsonl_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    row = json.loads(line)
                except Exception:  # noqa: BLE001
                    continue
                index += 1
                writer.writerow(
                    [
                        index,
                        row.get("received_at", ""),
                        row.get("sender_name", ""),
                        row.get("sender_email", ""),
                        row.get("subject", ""),
                        len(row.get("attachment_names") or []),
                        "" if row.get("unread") else "是",
                    ]
                )

    meta = {
        "account": account,
        "inbox": inbox.Name,
        "inbox_items": inbox.Items.Count,
        "exported_this_run": exported,
        "skipped": skipped,
        "errors": errors,
        "total_in_output": len(done_ids),
        "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    (out_dir / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(
        f"完成：本次导出 {exported} 封，跳过 {skipped} 封，失败 {errors} 封。\n"
        f"结果：{jsonl_path}\n摘要：{summary_path}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
