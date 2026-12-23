from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from datetime import timezone
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import CondPageBreak, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from modules.ecn.definition import normalize_ecn_number
from modules.ecn.models import EcnRecord
from modules.ecn.people import normalize_submitter


CHECKS = {
    "sync": "总表同步",
    "count": "ENG / IPQC 数量与编号",
    "sequence": "ECN 编号连续性",
    "missing_ipqc": "IPQC 缺失与延迟",
    "master_links": "总表链接",
    "linked_number": "关联表格编号",
    "single_choice": "单选字段",
}
UNKNOWN = "未登记"


def _key(number: str) -> tuple[int, ...]:
    return tuple(map(int, re.findall(r"\d+", number)))


def _findings(category: str, issue: dict) -> Iterator[tuple[str, str]]:
    if category == "count":
        for table in ("ipqc", "eng"):
            for number in issue.get(f"missing_{table}", []):
                yield number, f"{table.upper()} 未登记"
    elif category == "sequence" and issue.get("missing_numbers"):
        for number in issue["missing_numbers"]:
            yield f"ECN-{number:04d}", f"{issue['table'].upper()} 跳号"
    else:
        yield issue.get("ecn_number") or "", issue["message"]


def update_alert_counts(result: dict) -> None:
    affected = set()
    delays = [issue["ecn_number"] for group in result["categories"] if group["category"] == "missing_ipqc"
              for issue in group["details"] if issue.get("ecn_number")]
    for group in result["categories"]:
        category = group["category"]
        if category == "count" and delays:
            for issue in group["details"]:
                issue.setdefault("missing_ipqc", delays)
        numbers = {_key(number) for issue in group["details"] for number, _ in _findings(category, issue)}
        numbers.discard(())
        group["count"] = len(numbers)
        affected.update(numbers)
    result["total_alerts"] = len(affected)
    message = f"扫描完成，发现 {len(affected)} 个异常 ECN"
    if result.get("process") and result["process"][-1].startswith("扫描完成"):
        result["process"][-1] = message
    for log in result.get("process_logs", []):
        if log["step"] == "complete":
            log.update(message=message, alert_count=len(affected))


def _record_index(records: list[EcnRecord]) -> dict[tuple[int, ...], EcnRecord]:
    return {key: row for row in records if (key := _key(row.ecn_number or normalize_ecn_number(row.form_number)))}


def report_snapshot(result: dict, eng: list[EcnRecord], ipqc: list[EcnRecord], *, historical: bool = False) -> dict:
    engineering = _record_index(eng)
    quality = _record_index(ipqc)
    items: dict[tuple[int, ...], dict[str, Any]] = {}
    delays = {
        _key(issue["ecn_number"]) for group in result["categories"] if group["category"] == "missing_ipqc"
        for issue in group["details"] if issue.get("ecn_number")
    }

    def owner_for(key: tuple[int, ...]) -> str:
        owner = ""
        if key in engineering:
            owner = engineering[key].changed_by.strip()
        if owner.lower() in {"", "/", "-", "—", "n/a"} and key in quality:
            owner = quality[key].extra_fields.get("issuer", "").strip()
        return UNKNOWN if owner.lower() in {"", "/", "-", "—", "n/a"} else normalize_submitter(owner)

    def add(number: str, message: str) -> None:
        key = _key(number)
        if not key:
            return
        record = engineering.get(key) or quality.get(key)
        item = items.setdefault(key, {
            "number": number,
            "submitter": owner_for(key),
            "title": (record.ecn_title or record.change_item or record.product_name) if record else "",
            "issues": [],
        })
        if message not in item["issues"]:
            item["issues"].append(message)

    for group in result["categories"]:
        category = group["category"]
        for issue in group["details"]:
            for number, message in _findings(category, issue):
                if category == "count" and _key(number) in delays:
                    continue
                add(number, message)
    sync_owners = {number: owner_for(_key(number)) for number, _ in _sync_changes(result) if number}
    return {"items": [items[key] for key in sorted(items, reverse=True)],
            "historical": historical, "sync_owners": sync_owners}


def _sync_changes(result: dict) -> Iterator[tuple[str, str]]:
    for table in result.get("sync_records", []):
        for kind, label in (("missing", "本地缺少"), ("extra", "本地多出"), ("changed", "内容变更")):
            for record in table.get(f"{kind}_records", []):
                number = record.get("ecn_number") or normalize_ecn_number(record.get("form_number", ""))
                yield number, f"{table['table'].upper()} {label}（第 {record['source_row']} 行）"


def _check_details(result: dict, category: str, issues: list[dict], submitter: str | None) -> tuple[list[str], dict]:
    report = result["report"]
    people = {_key(item["number"]): item["submitter"] for item in report["items"]}
    rows = defaultdict(list)
    summary = []

    def append(number: str, problem: str) -> None:
        owner = people.get(_key(number), report.get("sync_owners", {}).get(number, UNKNOWN))
        if submitter is None or owner == submitter:
            rows[problem, owner].append(number or "无编号")

    for log in result.get("process_logs", []):
        if log["step"] != category:
            continue
        if category == "sync" or (category == "sequence" and log["status"] != "warning"):
            summary.append(f"{log['title']}，{log['message']}")
        elif log["status"] == "success":
            summary.append(log["message"])
    if category == "sync":
        for number, problem in _sync_changes(result):
            append(number, problem)
    for issue in issues:
        if category == "count":
            if "count_eng" in issue and "count_ipqc" in issue:
                summary.append(f"ENG 共 {issue['count_eng']} 条，IPQC 共 {issue['count_ipqc']} 条")
            for table in ("eng", "ipqc"):
                if f"missing_{table}" in issue:
                    summary.append(f"{table.upper()} 缺少 {len(issue[f'missing_{table}'])} 个编号")
                else:
                    summary.append(f"{table.upper()} 缺失清单未保存")
                extra = issue.get(f"unmatched_rows_{table}", 0)
                if extra:
                    summary.append(f"{table.upper()} 有 {extra} 条记录编号重复或无法识别")
        elif category == "sequence" and issue.get("missing_numbers"):
            summary.append(f"{issue['table'].upper()} 缺少 {len(issue['missing_numbers'])} 个编号")
        for number, problem in _findings(category, issue):
            if category == "missing_ipqc" and "delay_days" in issue:
                problem = f"IPQC 缺失，延迟 {issue['delay_days']} 天"
            if category == "master_links":
                problem = "ENG 总表缺少链接"
            append(number, problem)
    return summary, rows


def submitter_counts(report: dict) -> dict[str, int]:
    counts = Counter(item["submitter"] for item in report["items"])
    return dict(sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])))


@lru_cache(maxsize=1)
def _font() -> str:
    for path in ("/usr/share/fonts/truetype/arphic/uming.ttc", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                 "/System/Library/Fonts/STHeiti Light.ttc", "C:/Windows/Fonts/msyh.ttc"):
        if Path(path).is_file():
            pdfmetrics.registerFont(TTFont("EcnChinese", path))
            return "EcnChinese"
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light"


def render_report(result: dict, submitter: str | None = None) -> bytes:
    report = result["report"]
    owners = submitter_counts(report)
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=36, rightMargin=36, topMargin=64, bottomMargin=56,
        title="ECN 风险扫描报告", author="Production Platform",
    )
    scanned = result["scanned_at"]
    if scanned.tzinfo is None:
        scanned = scanned.replace(tzinfo=timezone.utc)
    stamp = scanned.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M")
    ink, teal, muted, red = "#173047", "#087768", "#516578", "#AF3D29"
    font = _font()
    story = []

    def paragraph(text, size=10, color=ink, **options):
        style = ParagraphStyle("ecn", fontName=font, fontSize=size, leading=size * 1.55,
                               textColor=colors.HexColor(color), wordWrap="CJK", **options)
        return Paragraph(escape(str(text)).replace("\n", "<br/>"), style)

    def section(title, required_height=100):
        story.append(CondPageBreak(required_height))
        story.append(paragraph(title, 14, teal, spaceBefore=15, spaceAfter=7))

    def grid(headers, rows, widths, centered=()):
        cells = [[paragraph(label, 9, "#FFFFFF", alignment=int(index in centered))
                  for index, label in enumerate(headers)], *rows]
        table = Table(cells, colWidths=widths, repeatRows=1, splitInRow=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(ink)),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F0F6F6")]),
            ("GRID", (0, 1), (-1, -1), 0.4, colors.HexColor("#DCE6E8")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(table)

    def frame(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor(teal))
        canvas.rect(36, 805, 18, 10, stroke=0, fill=1)
        canvas.setFont("Helvetica-Bold", 10)
        canvas.drawString(62, 805, "ECN   /   RISK MONITOR")
        canvas.setFillColor(colors.HexColor(muted))
        canvas.setFont("Helvetica", 9)
        canvas.drawRightString(559, 805, stamp + "   UTC+8")
        canvas.setStrokeColor(colors.HexColor("#DCE6E8"))
        canvas.line(36, 42, 559, 42)
        canvas.drawString(36, 26, "SCAN   /   " + str(result["_id"]))
        canvas.drawRightString(559, 26, "PAGE   /   %02d" % doc.page)
        canvas.restoreState()

    limit = result.get("scan_limit")
    scope = f"最后 {limit} 条" if limit else "全部"
    trigger = "自动扫描" if result["trigger"] == "scheduled" else "手动扫描"
    story.append(paragraph("ECN 风险扫描报告", 23))
    story.append(paragraph(f"{trigger}　·　{scope}　·　{submitter or '全部提交人'}", 11, muted))
    story.append(Spacer(1, 12))
    named = len(owners) - int(UNKNOWN in owners)
    metrics = [("异常 ECN", result["total_alerts"]), ("涉及提交人", named), ("未登记", owners.get(UNKNOWN, 0))]
    cards = Table([[[paragraph(label, 9, muted), paragraph(value, 20, red if index == 0 and value else teal)]
                    for index, (label, value) in enumerate(metrics)]], colWidths=[174, 173, 173])
    cards.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EAF4F2")),
                               ("LEFTPADDING", (0, 0), (-1, -1), 11), ("TOPPADDING", (0, 0), (-1, -1), 8)]))
    story.append(cards)
    section("01    扫描结果")
    groups = {group["category"]: group for group in result["categories"]}
    statuses = {}
    checks = []
    for key, title in CHECKS.items():
        if key not in result["selected_items"]:
            continue
        count = groups.get(key, {}).get("count", 0)
        status = "告警" if count else "待核对" if key in groups else "通过"
        if key == "sync" and any(log["step"] == "sync" and log["status"] == "warning" for log in result.get("process_logs", [])):
            status = "已执行同步"
        if key == "sequence" and not count:
            skipped = sum(log["step"] == key and log["status"] == "info" for log in result.get("process_logs", []))
            if skipped:
                status = "跳过" if skipped == 2 else "部分跳过"
        statuses[key] = status
        checks.append([paragraph(f"{len(statuses)}. {title}"), paragraph(status, 10, red if key in groups else teal, alignment=1),
                       paragraph("—" if status == "待核对" else count, alignment=1)])
    grid(["检查项", "结果", "异常 ECN 数"], checks, [276, 122, 122], (1, 2))
    section("02    提交人汇总")
    if owners:
        entries = list(owners.items())
        height = (len(entries) + 1) // 2
        rows = []
        for index in range(height):
            row = []
            for owner, count in entries[index::height]:
                row.extend([paragraph(owner), paragraph(count, 10, teal, alignment=1)])
            rows.append(row if len(row) == 4 else [*row, "", ""])
        grid(["提交人", "异常 ECN 数"] * 2, rows, [154, 106] * 2, (1, 3))
        if report["historical"]:
            story.append(paragraph("历史扫描的提交人和标题取自当前记录。", 9, muted, spaceBefore=6))
    else:
        story.append(paragraph("暂无可统计的异常编号。"))
    story.append(PageBreak())
    story.append(paragraph("03    各检查项明细", 19))
    if submitter:
        story.append(paragraph(f"提交人：{submitter}。汇总数据为本次扫描总计。", 9, muted))
    for index, (key, status) in enumerate(statuses.items(), 1):
        group = groups.get(key, {})
        summary, findings = _check_details(result, key, group.get("details", []), submitter)
        outcome = f"{group['count']} 个异常 ECN" if group.get("count") else status
        section(f"{index}. {CHECKS[key]}　·　{outcome}", 172 if findings else 90)
        if group.get("count") and not group.get("details"):
            summary.append("原扫描未保存问题明细。")
        elif submitter and group.get("count") and not findings:
            summary.append("当前提交人没有对应的问题编号。")
        if summary:
            separator = "，" if key == "sequence" else "。"
            story.append(paragraph(separator.join(line.rstrip("。") for line in summary) + "。", 9, muted, spaceAfter=6))
        if not findings:
            continue
        rows = []
        for (problem, owner), values in findings.items():
            for offset in range(0, len(values), 12):
                chunk = values[offset:offset + 12]
                lines = ["   ".join(chunk[start:start + 4]) for start in range(0, len(chunk), 4)]
                rows.append([paragraph(problem, 9), paragraph(owner, alignment=1), paragraph("\n".join(lines), 10, teal)])
        grid([f"{index}. {CHECKS[key]}", "提交人", "ECN 编号"], rows, [158, 96, 266], (1,))
    if report["items"]:
        story.append(PageBreak())
        story.append(paragraph("04    按提交人查看问题 ECN", 19))
        for owner, count in owners.items():
            if submitter is not None and owner != submitter:
                continue
            section(f"{owner}　·　{count} 个异常 ECN", 145)
            rows = [
                [paragraph(item["number"], 10, teal), paragraph(item["title"] or "未登记", 9),
                 paragraph("\n".join(item["issues"]), 9)]
                for item in report["items"] if item["submitter"] == owner
            ]
            grid(["ECN 编号", "标题或产品", f"问题详情（{owner}）"], rows, [94, 185, 241])
    document.build(story, onFirstPage=frame, onLaterPages=frame)
    return buffer.getvalue()
