from __future__ import annotations

import re


FRANK = "Frank Zhang"
ANDY = "Andy Hu"
SCAN_CC = (FRANK, ANDY)
CONTACTS = {
    FRANK: "frank@opentrons.com",
    "Kenke Ke": "kenke.ke@opentrons.com",
    "Liang": "liang.zhou@opentrons.com",
    "Leo Liang": "leoliang@opentrons.com",
    "Jerome Li": "jerome.li@opentrons.com",
    "Stephen Yu": "stephen.yu@opentrons.com",
    "Peter Li": "peter.li@opentrons.com",
    "Zane Wang": "zane.wang@opentrons.com",
    ANDY: "andy.hu@opentrons.com",
    "Yan Shao": "yan.shao@opentrons.com",
}
DELEGATES = {"Bruce": "Peter Li", "Brain": "Yan Shao"}


def _key(name: str) -> str:
    return re.sub(r"[\s._-]+", "", name.casefold())


_ALIASES = {
    _key(alias): name
    for name, address in CONTACTS.items()
    for alias in (name, name.split()[0], address.split("@")[0])
}
_ALIASES.update({_key(name): name for name in DELEGATES})
_ALIASES["ken"] = "Kenke Ke"
_BY_ADDRESS = {address: name for name, address in CONTACTS.items()}


def normalize_submitter(value: str) -> str:
    name = " ".join(value.split())
    if "@" in name:
        return _BY_ADDRESS.get(name.casefold(), value)
    return _ALIASES.get(_key(name), value)


def assignee(value: str) -> str | None:
    name = normalize_submitter(value)
    return name if name in CONTACTS else DELEGATES.get(name)
