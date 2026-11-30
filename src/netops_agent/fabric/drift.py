"""Intended (Git → configs/) vs running config, via frr-reload.py --test."""
import hashlib
from dataclasses import dataclass, field

from netops_agent.fabric.device import run

RELOAD = "/usr/lib/frr/frr-reload.py"
# frr-reload quirks on a healthy FRR 10.7 router (verified 2026-11-13)
IGNORE = {"service integrated-vtysh-config", "no use-underlays-nexthop-weight"}
SKIP = {"exit", "exit-address-family", "end"}


@dataclass
class Drift:
    node: str
    to_add: list[str] = field(default_factory=list)
    to_delete: list[str] = field(default_factory=list)
    raw: str = ""

    @property
    def clean(self) -> bool:
        return not self.to_add and not self.to_delete

    @property
    def changes(self) -> list[str]:
        return [f"- {l}" for l in self.to_delete] + [f"+ {l}" for l in self.to_add]

    @property
    def sha(self) -> str:
        return hashlib.sha256("\n".join(self.changes).encode()).hexdigest()[:12]


def parse(text: str) -> tuple[list[str], list[str]]:
    out = {"add": [], "delete": []}
    section = stanza = None
    children = 0

    def close():
        # a top-level line without children is a change by itself (e.g. 'service ...')
        if section and stanza and children == 0 and stanza not in IGNORE:
            out[section].append(stanza)

    for line in text.splitlines():
        s = line.strip()
        if s.startswith("Lines To"):
            close()
            section, stanza, children = ("delete" if "Delete" in s else "add"), None, 0
        elif section is None or not s or set(s) == {"="}:
            continue
        elif not line.startswith(" "):           # top-level line
            close()
            stanza, children = (None, 0) if s in SKIP else (s, 0)
        else:                                    # indented: belongs to the stanza
            children += 1
            if s not in SKIP and s not in IGNORE:
                out[section].append(f"{stanza} / {s}" if stanza else s)
    close()
    return out["add"], out["delete"]


def diff_intended(node: str) -> Drift:
    text = run(node, ["python3", RELOAD, "--test", "/etc/frr/frr.conf"], timeout=60)
    add, delete = parse(text)
    return Drift(node, add, delete, text)
