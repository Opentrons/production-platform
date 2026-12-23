import os
from functools import partial
from pathlib import Path

from core import config
from core.google import GoogleDriver
from modules.bridge_tokens.emailer import BridgeEmailSender
from modules.ecn.repository import MongoEcnRepository
from modules.ecn.service import EcnService
from modules.ecn.monitor import EcnMonitorService


ecn_service = EcnService(MongoEcnRepository(), GoogleDriver())
gmail_token = Path(os.getenv("PRODUCTION_PLATFORM_ECN_GMAIL_TOKEN_PATH", str(config.BRIDGEFLOODS_GMAIL_TOKEN_PATH))).expanduser()
ecn_monitor_service = EcnMonitorService(
    ecn_service,
    send_mail=partial(BridgeEmailSender.send_gmail_message, gmail_token) if gmail_token.is_file() else None,
)
