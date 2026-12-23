from __future__ import annotations

from collections import Counter
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from modules.ecn.models import EcnScanNotification
from modules.ecn.people import CONTACTS, SCAN_CC, assignee
from modules.ecn.report import render_report


def notification_for(report: dict) -> EcnScanNotification:
    owners = set()
    unmatched = set()
    for item in report["items"]:
        if owner := assignee(item["submitter"]):
            owners.add(owner)
        else:
            unmatched.add(item["submitter"])
    if not owners:
        return EcnScanNotification(status="no_match" if unmatched else "no_alerts", unmatched=sorted(unmatched))
    return EcnScanNotification(
        status="pending",
        recipients=[CONTACTS[name] for name in sorted(owners)],
        cc=[CONTACTS[name] for name in SCAN_CC if name not in owners],
        unmatched=sorted(unmatched),
    )


def scan_message(result: dict, notification: EcnScanNotification) -> EmailMessage:
    stamp = result["scanned_at"].astimezone(ZoneInfo("Asia/Shanghai"))
    items = result["report"]["items"]
    trigger = "自动触发" if result["trigger"] == "scheduled" else "手动触发"
    counts = Counter(assignee(item["submitter"]) or item["submitter"] for item in items)
    lines = [
        "大家好，", "",
        f"{stamp:%Y-%m-%d %H:%M} 的 ECN 扫描（{trigger}），共发现 {len(items)} 个异常 ECN。",
        "", "异常汇总：",
    ]
    lines.extend(f"• {name}：{count} 个" for name, count in counts.most_common())
    lines.extend(["", "具体异常请查看附件中的 PDF 报告，并及时处理。谢谢！"])
    message = EmailMessage()
    message["To"] = ", ".join(notification.recipients)
    if notification.cc:
        message["Cc"] = ", ".join(notification.cc)
    message["Subject"] = f"【ECN 告警】{stamp:%Y-%m-%d} 有 {len(items)} 个异常 ECN，请及时处理"
    message.set_content("\n".join(lines))
    message.add_attachment(
        render_report(result), maintype="application", subtype="pdf", filename=f"ECN-{stamp:%Y%m%d-%H%M%S}.pdf",
    )
    return message
