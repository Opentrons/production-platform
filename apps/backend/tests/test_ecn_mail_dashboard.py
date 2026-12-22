from datetime import datetime, timezone, timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import mongomock
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from reportlab.pdfgen import canvas

from core.google import GoogleDriver, GoogleDriverError
from modules.ecn.models import EcnRecord
from modules.ecn.monitor import EcnMonitorService
from modules.ecn.mail import DEFAULT_TO, MailRequest, capture, draft_for, make_message, send_record


def payload(**kwargs):
    return MailRequest(to=['Frank Zhang <frank@opentrons.com>'], cc=['copy@example.com'],
        subject='ECN-0570 1CH 8CH Pipette Software Touchpoints Update', body='<Review>\n变更前：old\n变更后：new',
        link='https://docs.google.com/spreadsheets/d/example/edit', request_id=uuid4(), **kwargs)


def test_dashboard_covers_all_saved_scans_deduplicates_per_scan_and_uses_latest(monkeypatch):
    db = mongomock.MongoClient().db
    monkeypatch.setattr('modules.ecn.monitor.get_message_database', lambda: db)
    service = EcnMonitorService(Mock())
    assert service.summary() == dict(scan_count=0, total_alerts=0, pending_alerts=0, last_scanned_at=None)
    now = datetime.now(timezone.utc)
    for i in range(40):
        db.ecn_risk_scan_results.insert_one({'scanned_at': now + timedelta(minutes=i), 'categories': [
            {'category': 'missing_ipqc', 'details': [{'ecn_number': 'ECN-0570', 'message': 'missing'}]},
            {'category': 'linked_number', 'details': [{'ecn_number': 'ECN-0570', 'message': 'mismatch'}]},
        ]})
    assert len(service.list_results()) == 30
    summary = service.summary()
    assert summary['scan_count'] == 40
    assert summary['total_alerts'] == 40
    assert summary['pending_alerts'] == 1
    db.ecn_risk_scan_results.insert_one({'scanned_at': now + timedelta(days=1), 'categories': []})
    assert service.summary()['pending_alerts'] == 0
    assert service.summary()['total_alerts'] == 40


def sample_service():
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=(600, 240))
    pdf.drawString(20, 200, 'Before / After')
    pdf.rect(20, 20, 560, 160)
    pdf.save()
    driver = Mock()
    driver.get_sheet_metadata.return_value = [{'sheetId': 5, 'title': '工程变更通知单'}, {'sheetId': 6, 'title': 'Other'}]
    driver.export_sheet_range_pdf.return_value = output.getvalue()
    return SimpleNamespace(driver=driver)


def test_original_range_render_is_png_and_defaults_have_all_20_recipients():
    service = sample_service()
    record = EcnRecord(id='test', ecn_number='ECN-0570', ecn_title='1CH 8CH Pipette Software Touchpoints Update', record_url='https://docs.google.com/spreadsheets/d/example/edit')
    draft = draft_for(service, record)
    assert draft['subject'] == 'ECN-0570 1CH 8CH Pipette Software Touchpoints Update'
    assert draft['sender'] == 'software.sz@opentrons.com'
    assert draft['image'].startswith('data:image/png;base64,iVBOR')
    assert len(draft['to']) == 20 and draft['cc'] == []
    assert DEFAULT_TO[0] == ('Frank Zhang', 'frank@opentrons.com')
    assert DEFAULT_TO[-1] == ('Leo Liang', 'leoliang@opentrons.com')
    service.driver.export_sheet_range_pdf.assert_called_once_with('example', 5, 'A26:CL49')
    png = capture(service, record, 'https://docs.google.com/spreadsheets/d/example/edit#gid=6')
    assert png.startswith(b'\x89PNG')
    service.driver.export_sheet_range_pdf.assert_called_with('example', 6, 'A26:CL49')


def test_capture_refuses_external_urls_missing_gid_and_multipage_output():
    service = sample_service()
    record = EcnRecord(id='test')
    for url in ['https://attacker.example/spreadsheets/d/example', 'file:///tmp/a', 'https://docs.google.com.attacker.test/spreadsheets/d/id']:
        with pytest.raises(HTTPException):
            capture(service, record, url)
    service.driver.export_sheet_range_pdf.assert_not_called()
    service.driver.get_sheet_metadata.return_value = [{'sheetId': 7, 'title': 'Other'}, {'sheetId': 8, 'title': 'Unknown'}]
    with pytest.raises(HTTPException):
        capture(service, record, payload().link)


def test_pdf_export_requests_exact_range_and_preserves_embedded_images():
    driver = GoogleDriver()
    driver._ensure_services = Mock()
    driver._drive_service = Mock()
    driver._drive_service._http.request.return_value = (SimpleNamespace(status=200), b'%PDF-fixture')
    assert driver.export_sheet_range_pdf('example', 5, 'A26:CL49') == b'%PDF-fixture'
    url = driver._drive_service._http.request.call_args.args[0]
    params = parse_qs(urlparse(url).query)
    assert params['range'] == ['A26:CL49'] and params['gid'] == ['5'] and params['scale'] == ['4']
    driver._drive_service._http.request.return_value = (SimpleNamespace(status=403), b'forbidden')
    with pytest.raises(GoogleDriverError):
        driver.export_sheet_range_pdf('example', 5, 'A26:CL49')


def test_mime_message_has_correct_sender_editable_addresses_and_inline_image_attachment():
    item = payload()
    item.cc += ['frank@opentrons.com']
    message = make_message(item, b'png-fixture')
    assert message['From'].addresses[0].addr_spec == 'software.sz@opentrons.com'
    assert len(message['Cc'].addresses) == 1
    html = message.get_body(preferencelist=('html',)).get_content()
    assert '&lt;Review&gt;' in html
    assert html.index('变更后：new') < html.index('cid:ecn-change')
    assert any(part.get('Content-ID') == '<ecn-change>' for part in message.walk())
    assert len(list(message.iter_attachments())) == 1
    assert list(message.iter_attachments())[0].get_payload(decode=True) == b'png-fixture'


def test_invalid_recipients_or_subject_cannot_inject_headers():
    for change in [{'to': ['bad address']}, {'to': ['a@example.com\nBcc: b@example.com']}, {'subject': 'Title\nBcc: b@example.com'}]:
        values = payload().model_dump()
        values.update(change)
        with pytest.raises(ValidationError):
            MailRequest(**values)


def test_no_test_email_is_sent_and_same_request_cannot_send_twice(monkeypatch):
    db = mongomock.MongoClient().db
    monkeypatch.setattr('modules.ecn.mail.get_message_database', lambda: db)
    send = Mock()
    record = EcnRecord(id='test')
    item = payload()
    assert send_record(sample_service(), record, item, send)['sent']
    with pytest.raises(HTTPException) as duplicate:
        send_record(sample_service(), record, item, send)
    assert duplicate.value.status_code == 409
    assert send.call_count == 1


def test_unconfigured_or_failed_scan_sender_never_reports_success(monkeypatch):
    db = mongomock.MongoClient().db
    monkeypatch.setattr('modules.ecn.mail.get_message_database', lambda: db)
    record = EcnRecord(id='test')
    item = payload()
    with pytest.raises(HTTPException) as unconfigured:
        send_record(sample_service(), record, item)
    assert unconfigured.value.status_code == 503
    assert db.ecn_manual_mail_deliveries.count_documents({}) == 0
    sender = Mock(side_effect=RuntimeError('network error'))
    with pytest.raises(HTTPException) as failed:
        send_record(sample_service(), record, item, sender)
    assert failed.value.status_code == 502
    assert db.ecn_manual_mail_deliveries.find_one({'_id': str(item.request_id)})['status'] == 'unconfirmed'
    with pytest.raises(HTTPException) as duplicate:
        send_record(sample_service(), record, item, sender)
    assert duplicate.value.status_code == 409
    assert sender.call_count == 1


def test_mail_route_reuses_existing_scan_sender_and_preview_does_not_send(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from modules.ecn import routes
    app = FastAPI()
    app.include_router(routes.router)
    db = mongomock.MongoClient().db
    monkeypatch.setattr('modules.ecn.mail.get_message_database', lambda: db)
    service = sample_service()
    service.repository = Mock()
    service.repository.find_by_id.return_value = EcnRecord(id='google:sheet:0:5', ecn_number='ECN-0570', record_url=payload().link)
    sender = Mock()
    monkeypatch.setattr(routes, 'ecn_service', service)
    monkeypatch.setattr(routes.ecn_monitor_service, 'send_mail', sender, raising=False)
    with TestClient(app) as client:
        assert client.get('/information/ecn/google%3Asheet%3A0%3A5/mail/draft').status_code == 200
        sender.assert_not_called()
        item = payload().model_dump(mode='json')
        assert client.post('/information/ecn/google%3Asheet%3A0%3A5/mail/send', json=item).status_code == 200
        assert sender.call_count == 1
        assert client.post('/information/ecn/google%3Asheet%3A0%3A5/mail/send', json=item).status_code == 409
        assert sender.call_count == 1
        service.repository.find_by_id.return_value = None
        assert client.get('/information/ecn/missing/mail/draft').status_code == 404
