"""Tabular custom packet builder with heartbeat counter and checksum injection."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .checksum import ChecksumConfig, checksum_byte_width


FIELD_TYPES = [
    "UINT8",
    "UINT16",
    "UINT32",
    "INT8",
    "INT16",
    "INT32",
    "FLOAT32",
    "HEX",
    "ASCII",
]

FIELD_ROLES = [
    "Header",
    "Heartbeat",
    "Payload",
    "Checksum",
    "Footer",
]


@dataclass
class PacketField:
    """Single row in the tabular custom packet editor."""

    name: str = "Field"
    role: str = "Payload"
    field_type: str = "UINT8"
    endianness: str = "little"
    value: str = "0"
    description: str = ""

    def encode(self, override_int: Optional[int] = None) -> bytes:
        """Encode this field into raw bytes."""
        ftype = self.field_type.upper()
        prefix = ">" if self.endianness.lower().startswith("b") else "<"

        if ftype == "HEX":
            cleaned = self.value.replace("0x", "").replace("0X", "").replace(",", " ").strip()
            parts = cleaned.split()
            if len(parts) == 1 and len(parts[0]) > 2:
                hex_str = parts[0]
                if len(hex_str) % 2 != 0:
                    hex_str = "0" + hex_str
                return bytes.fromhex(hex_str)
            if not cleaned:
                return b""
            return bytes(int(p, 16) for p in parts)

        if ftype == "ASCII":
            return self.value.encode("latin-1", errors="replace")

        if ftype == "FLOAT32":
            num = float(override_int) if override_int is not None else float(self.value or 0.0)
            return struct.pack(f"{prefix}f", num)

        # Integer types
        if override_int is not None:
            num_int = int(override_int)
        else:
            raw = self.value.strip() or "0"
            num_int = int(raw, 0)

        fmt_map = {
            "UINT8": ("B", 0xFF),
            "UINT16": ("H", 0xFFFF),
            "UINT32": ("I", 0xFFFFFFFF),
            "INT8": ("b", None),
            "INT16": ("h", None),
            "INT32": ("i", None),
        }
        if ftype not in fmt_map:
            raise ValueError(f"Unknown field type: {self.field_type}")

        fmt, mask = fmt_map[ftype]
        if mask is not None:
            num_int &= mask
        return struct.pack(f"{prefix}{fmt}", num_int)

    def byte_length(self) -> int:
        try:
            return len(self.encode())
        except Exception:
            return 0

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "role": self.role,
            "field_type": self.field_type,
            "endianness": self.endianness,
            "value": self.value,
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PacketField":
        return cls(
            name=str(data.get("name", "Field")),
            role=str(data.get("role", "Payload")),
            field_type=str(data.get("field_type", "UINT8")),
            endianness=str(data.get("endianness", "little")),
            value=str(data.get("value", "0")),
            description=str(data.get("description", "")),
        )


@dataclass
class HeartbeatConfig:
    """Auto-incrementing heartbeat counter configuration."""

    enabled: bool = True
    current_value: int = 0
    start_value: int = 0
    step: int = 1
    max_value: int = 255
    auto_increment: bool = True

    def next_value(self, advance: bool = True) -> int:
        val = self.current_value
        if advance and self.auto_increment:
            nxt = self.current_value + self.step
            if nxt > self.max_value:
                nxt = self.start_value
            self.current_value = nxt
        return val

    def reset(self) -> None:
        self.current_value = self.start_value

    def to_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "current_value": self.current_value,
            "start_value": self.start_value,
            "step": self.step,
            "max_value": self.max_value,
            "auto_increment": self.auto_increment,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "HeartbeatConfig":
        return cls(
            enabled=bool(data.get("enabled", True)),
            current_value=int(data.get("current_value", 0)),
            start_value=int(data.get("start_value", 0)),
            step=int(data.get("step", 1)),
            max_value=int(data.get("max_value", 255)),
            auto_increment=bool(data.get("auto_increment", True)),
        )


@dataclass
class PacketTemplate:
    """Complete tabular packet definition with heartbeat and checksum."""

    name: str = "UAV Telemetry Frame"
    fields: List[PacketField] = field(default_factory=list)
    heartbeat: HeartbeatConfig = field(default_factory=HeartbeatConfig)
    checksum: ChecksumConfig = field(default_factory=ChecksumConfig)

    @classmethod
    def create_default_uav_template(cls) -> "PacketTemplate":
        """Create a practical default UAV telemetry command packet."""
        return cls(
            name="UAV Heartbeat Command",
            fields=[
                PacketField("Sync Header", "Header", "HEX", "big", "AA 55", "Start-of-frame marker"),
                PacketField("System ID", "Header", "UINT8", "little", "1", "UAV Node ID"),
                PacketField("Msg ID", "Header", "UINT8", "little", "16", "Command message type"),
                PacketField("Heartbeat", "Heartbeat", "UINT8", "little", "0", "Rolling sequence counter"),
                PacketField("Mode Flags", "Payload", "UINT8", "little", "0x01", "Armed / telemetry mode"),
                PacketField("Setpoint", "Payload", "UINT16", "little", "1500", "Throttle / parameter"),
                PacketField("CRC-16", "Checksum", "UINT16", "little", "0", "Auto-computed checksum"),
            ],
            heartbeat=HeartbeatConfig(enabled=True, current_value=0, start_value=0, step=1, max_value=255),
            checksum=ChecksumConfig(
                enabled=True,
                algorithm="CRC-16/MODBUS",
                start_byte=0,
                end_byte=7,
                store_byte=8,
                endianness="little",
            ),
        )

    def field_spans(self) -> List[Tuple[int, int, PacketField]]:
        """Return list of (start_offset, byte_length, field) for every row."""
        spans: List[Tuple[int, int, PacketField]] = []
        offset = 0
        for fld in self.fields:
            length = fld.byte_length()
            spans.append((offset, length, fld))
            offset += length
        return spans

    def find_heartbeat_span(self) -> Optional[Tuple[int, int, str]]:
        """Return (offset, length, endianness) of the first Heartbeat field, if any."""
        for offset, length, fld in self.field_spans():
            if fld.role == "Heartbeat" and length > 0:
                return (offset, length, fld.endianness)
        return None

    def build_packet(self, advance_heartbeat: bool = True) -> bytes:
        """Assemble the full packet bytes, injecting heartbeat and checksum."""
        buf = bytearray()
        hb_val: Optional[int] = None
        if self.heartbeat.enabled:
            hb_val = self.heartbeat.next_value(advance=advance_heartbeat)

        for fld in self.fields:
            if fld.role == "Heartbeat" and hb_val is not None:
                buf.extend(fld.encode(override_int=hb_val))
            elif fld.role == "Checksum" and self.checksum.enabled:
                width = checksum_byte_width(self.checksum.algorithm)
                if width > 0:
                    buf.extend(b"\x00" * width)
                else:
                    buf.extend(fld.encode())
            else:
                buf.extend(fld.encode())

        if self.checksum.enabled and self.checksum.algorithm != "NONE":
            return self.checksum.apply_to_packet(buf)
        return bytes(buf)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "fields": [f.to_dict() for f in self.fields],
            "heartbeat": self.heartbeat.to_dict(),
            "checksum": self.checksum.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PacketTemplate":
        return cls(
            name=str(data.get("name", "Custom Packet")),
            fields=[PacketField.from_dict(f) for f in data.get("fields", [])],
            heartbeat=HeartbeatConfig.from_dict(data.get("heartbeat", {})),
            checksum=ChecksumConfig.from_dict(data.get("checksum", {})),
        )
