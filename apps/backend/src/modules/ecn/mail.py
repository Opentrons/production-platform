"""Manual ECN announcements sent by the platform's software.sz mailbox."""
from __future__ import annotations

import base64
import re
from collections.abc import Callable
from email.message import EmailMessage
from email.utils import formataddr, getaddresses
from html import escape
from io import BytesIO
from uuid import UUID
from urllib.parse import urlparse, parse_qs

from PIL import ImageChops, Image

import pypdfium2 as pdfium
from pydantic import BaseModel, Field, field_validator
from fastapi import HTTPException
from pymongo.errors import DuplicateKeyError

from core.google import GoogleDriverError
from core.persistence import get_message_database
from modules.ecn.models import EcnRecord

SENDER = "software.sz@opentrons.com"
CAPTURE_RANGE = "A26:CL49"
DEFAULT_TO = [
    ("Frank Zhang", "frank@opentrons.com"), ("Kenneth Zeng", "Kenneth@opentrons.com"),
    ("Yan Shao", "yan.shao@opentrons.com"), ("Stephen Yu", "stephen.yu@opentrons.com"),
    ("Xiaoliang Jiang", "xiaoliang.jiang@opentrons.com"), ("Zhao -", "zhao@opentrons.com"),
    ("Shan Chen", "shan.chen@opentrons.com"), ("Bingjie Yan", "bingjie@opentrons.com"),
    ("Yan Luo", "yan.luo@opentrons.com"), ("Micco Wu", "micco.wu@opentrons.com"),
    ("Daniel Smith", "danny@opentrons.com"), ("Nick Starno", "nstarno@opentrons.com"),
    ("Andy Hu", "andy.hu@opentrons.com"), ("Zane Wang", "zane.wang@opentrons.com"),
    ("Huaibing Zhang", "huaibing@opentrons.com"), ("Leung Liang", "leung.liang@opentrons.com"),
    ("Ryan Howard", "ryan.howard@opentrons.com"), ("Caila Marashaj", "caila.marashaj@opentrons.com"),
    ("Peter Li", "peter.li@opentrons.com"), ("Leo Liang", "leoliang@opentrons.com"),
]


def addresses(values: list[str]) -> list[str]:
    result, seen = [], set()
    for value in values:
        if '\r' in value or '\n' in value:
            raise ValueError("邮箱不可包含换行")
        parsed = getaddresses([value])
        if not parsed:
            raise ValueError("请输入有效邮箱")
        for name, email in parsed:
            if not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}", email):
                raise ValueError("请输入有效邮箱")
            if email.casefold() not in seen:
                seen.add(email.casefold())
                result.append(formataddr((name, email)))
    return result


class MailRequest(BaseModel):
    to: list[str] = Field(min_length=1, max_length=100)
    cc: list[str] = Field(default_factory=list, max_length=100)
    subject: str = Field(min_length=1, max_length=250)
    body: str = Field(min_length=1, max_length=20000)
    link: str = Field(default="", max_length=1000)
    request_id: UUID

    @field_validator("to", "cc")
    @classmethod
    def validate_addresses(cls, values):
        return addresses(values)

    @field_validator("subject")
    @classmethod
    def validate_subject(cls, value):
        if '\r' in value or '\n' in value or not value.strip():
            raise ValueError("标题不可为空或包含换行")
        return value.strip()


def capture(service, record: EcnRecord, link: str = "") -> bytes:
    parsed = urlparse(link or record.record_url)
    match = re.fullmatch(r"/spreadsheets/d/([A-Za-z0-9_-]+)(?:/.*)?", parsed.path)
    if parsed.scheme != "https" or parsed.hostname != "docs.google.com" or not match:
        raise HTTPException(422, "请填写有效的 Google Sheets 单表链接")
    sheet_id = match[1]
    sheets = service.driver.get_sheet_metadata(sheet_id, retry_safe=True)
    gid = (parse_qs(parsed.fragment).get("gid") or parse_qs(parsed.query).get("gid") or [None])[0]
    selected = next((s for s in sheets if str(s['sheetId']) == gid), None) if gid else next((s for s in sheets if s['title'] in ('工程变更通知单', 'ECN')), None)
    if selected is None and not gid and len(sheets) == 1:
        selected = sheets[0]
    if selected is None:
        raise HTTPException(422, "无法确定 ECN 工作表，请在链接中指定 gid")
    pdf = service.driver.export_sheet_range_pdf(sheet_id, int(selected['sheetId']), CAPTURE_RANGE)
    with pdfium.PdfDocument(pdf) as document:
        if len(document) != 1:
            raise GoogleDriverError("ECN 截图导出不完整，请检查打印范围")
        page = document[0]
        bitmap = page.render(scale=2)
        try:
            image = bitmap.to_pil().convert('RGB')
            # PDF pages add paper whitespace outside the selected grid. Keep only the visible range.
            bounds = ImageChops.difference(image, Image.new('RGB', image.size, 'white')).getbbox()
            if bounds:
                left, top, right, bottom = bounds
                image = image.crop((max(0, left - 8), max(0, top - 8), min(image.width, right + 8), min(image.height, bottom + 8)))
            output = BytesIO()
            image.save(output, format='PNG')
            return output.getvalue()
        finally:
            bitmap.close()
            page.close()


def draft_for(service, record: EcnRecord, link: str = "") -> dict:
    image = capture(service, record, link)
    number = record.ecn_number or record.form_number
    title = record.ecn_title if record.ecn_title != number else record.change_item or record.product_name
    title = re.sub(r'^' + re.escape(number) + r'\s*', '', title, flags=re.IGNORECASE).strip() if number else title
    return {"sender": SENDER, "to": [formataddr(pair) for pair in DEFAULT_TO], "cc": [],
            "subject": f"{number} {title}".strip(), "range": CAPTURE_RANGE,
            "image": "data:image/png;base64," + base64.b64encode(image).decode()}


def make_message(payload: MailRequest, image: bytes) -> EmailMessage:
    to_emails = {email.casefold() for _, email in getaddresses(payload.to)}
    cc = [value for value in payload.cc if getaddresses([value])[0][1].casefold() not in to_emails]
    message = EmailMessage()
    message['From'] = formataddr(('Software SZ', SENDER))
    message['To'] = ', '.join(payload.to)
    if cc:
        message['Cc'] = ', '.join(cc)
    message['Subject'] = payload.subject
    plain = payload.body + '\n\n变更前／变更后\n截图见附件：ECN-change.png'
    if payload.link:
        plain += '\n\n' + payload.link
    message.set_content(plain)
    html = '<div style="white-space:pre-wrap">' + escape(payload.body) + '</div>'
    html += '<h3>变更前／变更后</h3><img alt="ECN A26:CL49" style="max-width:100%;height:auto" src="cid:ecn-change">'
    if payload.link:
        html += '<p><a href="' + escape(payload.link, quote=True) + '">ECN 单表</a></p>'
    message.add_alternative(html, subtype='html')
    message.get_payload()[-1].add_related(image, maintype='image', subtype='png', cid='<ecn-change>', filename='ECN-change.png', disposition='inline')
    message.add_attachment(image, maintype='image', subtype='png', filename='ECN-change.png')
    return message


def send_record(service, record: EcnRecord, payload: MailRequest, send_mail: Callable[[EmailMessage], None] | None = None) -> dict:
    if send_mail is None:
        raise HTTPException(503, "尚未配置 ECN 扫描的 Gmail 发信授权")
    image = capture(service, record, payload.link)
    message = make_message(payload, image)
    delivery = get_message_database()['ecn_manual_mail_deliveries']
    try:
        delivery.insert_one({'_id': str(payload.request_id), 'record_id': record.id, 'status': 'sending'})
    except DuplicateKeyError:
        raise HTTPException(409, "该邮件已提交过，请检查发送结果，勿重复发送")
    try:
        send_mail(message)
    except Exception as exc:
        delivery.update_one({'_id': str(payload.request_id)}, {'$set': {'status': 'unconfirmed'}})
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(502, "邮件发送未确认，请检查发件记录后再操作") from exc
    delivery.update_one({'_id': str(payload.request_id)}, {'$set': {'status': 'sent'}})
    return {'sent': True, 'sender': SENDER}
