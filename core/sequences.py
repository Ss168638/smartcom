"""Docklight-style Send Sequences and Receive Sequences with wildcard matching."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional


def parse_sequence_bytes(text: str, mode: str = "HEX") -> bytes:
    """Parse user sequence text in HEX or ASCII mode into raw bytes."""
    mode = mode.upper()
    if mode == "ASCII":
        # Support common escape sequences like \r, \n, \t, \x00
        return bytes(text, "utf-8").decode("unicode_escape").encode("latin-1", errors="replace")
    cleaned = text.replace("0x", "").replace("0X", "").replace(",", " ").strip()
    if not cleaned:
        return b""
    tokens = cleaned.split()
    out = bytearray()
    for tok in tokens:
        if len(tok) > 2:
            if len(tok) % 2 != 0:
                tok = "0" + tok
            out.extend(bytes.fromhex(tok))
        else:
            out.append(int(tok, 16))
    return bytes(out)


def parse_wildcard_pattern(pattern_text: str, mode: str = "HEX") -> List[Optional[int]]:
    """Parse a receive pattern into a list of byte values or None (wildcard '??')."""
    mode = mode.upper()
    if mode == "ASCII":
        out: List[Optional[int]] = []
        i = 0
        while i < len(pattern_text):
            if pattern_text[i] == "?":
                out.append(None)
                i += 1
            else:
                out.append(ord(pattern_text[i]) & 0xFF)
                i += 1
        return out

    cleaned = pattern_text.replace("0x", "").replace("0X", "").replace(",", " ").strip()
    if not cleaned:
        return []
    result: List[Optional[int]] = []
    for tok in cleaned.split():
        if tok in ("?", "??", "*", "**"):
            result.append(None)
        else:
            result.append(int(tok, 16) & 0xFF)
    return result


@dataclass
class SendSequence:
    """Reusable outgoing command sequence (Docklight Send Sequence)."""

    name: str
    data_str: str
    mode: str = "HEX"  # HEX or ASCII
    repeat_enabled: bool = False
    repeat_interval_ms: int = 1000
    comment: str = ""

    def to_bytes(self) -> bytes:
        return parse_sequence_bytes(self.data_str, self.mode)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "data_str": self.data_str,
            "mode": self.mode,
            "repeat_enabled": self.repeat_enabled,
            "repeat_interval_ms": self.repeat_interval_ms,
            "comment": self.comment,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SendSequence":
        return cls(
            name=str(data.get("name", "Send Seq")),
            data_str=str(data.get("data_str", "")),
            mode=str(data.get("mode", "HEX")),
            repeat_enabled=bool(data.get("repeat_enabled", False)),
            repeat_interval_ms=int(data.get("repeat_interval_ms", 1000)),
            comment=str(data.get("comment", "")),
        )


@dataclass
class ReceiveSequence:
    """Incoming pattern detector with optional auto-response (Docklight Receive Sequence)."""

    name: str
    pattern_str: str
    mode: str = "HEX"
    enabled: bool = True
    auto_reply_sequence: str = ""  # Name of a SendSequence to trigger
    comment: str = ""
    hit_count: int = 0
    _compiled: List[Optional[int]] = field(default_factory=list, init=False, repr=False)

    def __post_init__(self) -> None:
        self.recompile()

    def recompile(self) -> None:
        try:
            self._compiled = parse_wildcard_pattern(self.pattern_str, self.mode)
        except Exception:
            self._compiled = []

    def matches(self, data: bytes) -> bool:
        """Return True if `self._compiled` occurs anywhere inside `data`."""
        if not self.enabled or not self._compiled or len(data) < len(self._compiled):
            return False
        pat = self._compiled
        plen = len(pat)
        limit = len(data) - plen + 1
        for start in range(limit):
            matched = True
            for j in range(plen):
                expected = pat[j]
                if expected is not None and data[start + j] != expected:
                    matched = False
                    break
            if matched:
                return True
        return False

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "pattern_str": self.pattern_str,
            "mode": self.mode,
            "enabled": self.enabled,
            "auto_reply_sequence": self.auto_reply_sequence,
            "comment": self.comment,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ReceiveSequence":
        return cls(
            name=str(data.get("name", "Recv Seq")),
            pattern_str=str(data.get("pattern_str", "")),
            mode=str(data.get("mode", "HEX")),
            enabled=bool(data.get("enabled", True)),
            auto_reply_sequence=str(data.get("auto_reply_sequence", "")),
            comment=str(data.get("comment", "")),
        )
