from __future__ import annotations

import logging
import os
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

from core.google.proxy import get_proxy_url
from modules.bridge_tokens.emailer import GMAIL_SEND_SCOPE


def main() -> None:
    directory = Path(__file__).resolve().parents[1] / "auth-files"
    destination = directory / "ecn-gmail-token.json"
    if destination.exists():
        raise SystemExit("ECN 授权文件已存在，请先备份并移走原文件。")
    flow = InstalledAppFlow.from_client_secrets_file(
        directory / "credentials.json", scopes=[GMAIL_SEND_SCOPE], autogenerate_code_verifier=True,
    )
    if proxy := get_proxy_url():
        flow.oauth2session.proxies.update({"https": proxy})
    logging.getLogger("google_auth_oauthlib.flow").setLevel(logging.WARNING)
    credentials = flow.run_local_server(
        host="127.0.0.1", port=0, timeout_seconds=600, prompt="select_account consent",
        authorization_prompt_message="请在浏览器选择 ECN 发信账号并授权，等待时间为 10 分钟。",
        success_message="Google authorization received. Return to the terminal to confirm the result.",
    )
    if not credentials.refresh_token or not credentials.valid or not credentials.has_scopes([GMAIL_SEND_SCOPE]):
        raise SystemExit("未获得有效的 Gmail 离线发信授权，未保存文件。")
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        output.write(credentials.to_json())
    print(f"已保存 ECN 发信授权：{destination}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit(f"ECN 授权未完成：{type(exc).__name__}") from None
