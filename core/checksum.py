"""Checksum and CRC calculation engine supporting byte-range selection and target insertion.

Inspired by Docklight's Checksum Specification with explicit start-to-end byte
slicing and configurable storage byte offset and endianness.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass
from typing import Dict, Tuple


CHECKSUM_SPECS: Dict[str, Tuple[int, str]] = {
    "NONE": (0, "No Checksum"),
    "MOD256": (1, "8-bit Sum Modulo 256"),
    "TWOS_COMP8": (1, "8-bit Two's Complement (-Sum mod 256)"),
    "XOR8": (1, "8-bit XOR"),
    "SUM16": (2, "16-bit Sum Modulo 65536"),
    "CRC-8": (1, "CRC-8 (Poly 0x07, Init 0x00)"),
    "CRC-8/MAXIM": (1, "CRC-8/MAXIM (Poly 0x31 Reflected)"),
    "CRC-16/CCITT-FALSE": (2, "CRC-16/CCITT-FALSE (Poly 0x1021, Init 0xFFFF)"),
    "CRC-16/MODBUS": (2, "CRC-16/MODBUS (Poly 0xA001 Reflected, Init 0xFFFF)"),
    "CRC-16/XMODEM": (2, "CRC-16/XMODEM (Poly 0x1021, Init 0x0000)"),
    "CRC-32": (4, "CRC-32 (IEEE 802.3)"),
}


def checksum_byte_width(algo: str) -> int:
    """Return the byte length produced by the given checksum algorithm."""
    return CHECKSUM_SPECS.get(algo, (0, ""))[0]


def _crc8(data: bytes, poly: int = 0x07, init: int = 0x00) -> int:
    crc = init
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ poly) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def _crc8_maxim(data: bytes) -> int:
    crc = 0x00
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x01:
                crc = (crc >> 1) ^ 0x8C
            else:
                crc >>= 1
    return crc & 0xFF


def _crc16_ccitt(data: bytes, init: int = 0xFFFF) -> int:
    crc = init
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def _crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def compute_checksum_int(data: bytes, algo: str) -> int:
    """Compute integer checksum value over `data` using `algo`."""
    algo = algo.upper()
    if algo == "NONE":
        return 0
    if algo == "MOD256":
        return sum(data) & 0xFF
    if algo == "TWOS_COMP8":
        return (-sum(data)) & 0xFF
    if algo == "XOR8":
        acc = 0
        for b in data:
            acc ^= b
        return acc
    if algo == "SUM16":
        return sum(data) & 0xFFFF
    if algo == "CRC-8":
        return _crc8(data, poly=0x07, init=0x00)
    if algo == "CRC-8/MAXIM":
        return _crc8_maxim(data)
    if algo == "CRC-16/CCITT-FALSE":
        return _crc16_ccitt(data, init=0xFFFF)
    if algo == "CRC-16/XMODEM":
        return _crc16_ccitt(data, init=0x0000)
    if algo == "CRC-16/MODBUS":
        return _crc16_modbus(data)
    if algo == "CRC-32":
        return zlib.crc32(data) & 0xFFFFFFFF
    raise ValueError(f"Unsupported checksum algorithm: {algo}")


def compute_checksum_bytes(
    data: bytes,
    algo: str,
    endianness: str = "little",
) -> bytes:
    """Compute checksum bytes with specified byte order ('little' or 'big')."""
    width = checksum_byte_width(algo)
    if width == 0:
        return b""
    val = compute_checksum_int(data, algo)
    order = "big" if endianness.lower().startswith("b") else "little"
    return val.to_bytes(width, byteorder=order, signed=False)


@dataclass
class ChecksumConfig:
    """Configuration for checksum range and storage location within a packet.

    Attributes:
        enabled: Whether checksum computation/validation is active.
        algorithm: One of CHECKSUM_SPECS keys.
        start_byte: Inclusive 0-based start index for checksum calculation.
        end_byte: Inclusive 0-based end index (supports negative indices like -2
            meaning second-to-last byte; if None, uses store_byte - 1).
        store_byte: 0-based byte offset where checksum bytes are stored
            (supports negative index like -1 or -2; if None, appended at end).
        endianness: 'little' or 'big'.
    """

    enabled: bool = False
    algorithm: str = "CRC-16/MODBUS"
    start_byte: int = 0
    end_byte: int = -3
    store_byte: int = -2
    endianness: str = "little"

    def resolve_indices(self, packet_len: int) -> Tuple[int, int, int, int]:
        """Resolve (start, end_inclusive, store_offset, width) for a packet of length `packet_len`."""
        width = checksum_byte_width(self.algorithm)
        if packet_len <= 0 or width == 0:
            return (0, -1, 0, width)

        start = self.start_byte if self.start_byte >= 0 else packet_len + self.start_byte
        end = self.end_byte if self.end_byte >= 0 else packet_len + self.end_byte
        store = self.store_byte if self.store_byte >= 0 else packet_len + self.store_byte

        start = max(0, min(start, packet_len - 1))
        end = max(start, min(end, packet_len - 1))
        store = max(0, min(store, max(0, packet_len - width)))
        return (start, end, store, width)

    def apply_to_packet(self, packet: bytearray) -> bytes:
        """Compute checksum over [start_byte..end_byte] and write it into `store_byte`."""
        if not self.enabled or self.algorithm == "NONE":
            return bytes(packet)
        width = checksum_byte_width(self.algorithm)
        if width == 0 or len(packet) < width:
            return bytes(packet)

        start, end, store, width = self.resolve_indices(len(packet))
        # Ensure we don't accidentally include stale checksum bytes if range overlaps store
        slice_bytes = bytes(packet[start : end + 1])
        cs_bytes = compute_checksum_bytes(slice_bytes, self.algorithm, self.endianness)
        packet[store : store + width] = cs_bytes
        return bytes(packet)

    def verify_packet(self, packet: bytes) -> Tuple[bool, bytes, bytes]:
        """Verify checksum of a received packet.

        Returns:
            (is_valid, expected_bytes, actual_bytes)
        """
        if not self.enabled or self.algorithm == "NONE":
            return (True, b"", b"")
        width = checksum_byte_width(self.algorithm)
        if len(packet) < width + 1:
            return (False, b"", b"")

        start, end, store, width = self.resolve_indices(len(packet))
        if store + width > len(packet) or end >= len(packet):
            return (False, b"", b"")
        slice_bytes = packet[start : end + 1]
        expected = compute_checksum_bytes(slice_bytes, self.algorithm, self.endianness)
        actual = packet[store : store + width]
        return (expected == actual, expected, actual)

    def to_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "algorithm": self.algorithm,
            "start_byte": self.start_byte,
            "end_byte": self.end_byte,
            "store_byte": self.store_byte,
            "endianness": self.endianness,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ChecksumConfig":
        return cls(
            enabled=bool(data.get("enabled", False)),
            algorithm=str(data.get("algorithm", "CRC-16/MODBUS")),
            start_byte=int(data.get("start_byte", 0)),
            end_byte=int(data.get("end_byte", -3)),
            store_byte=int(data.get("store_byte", -2)),
            endianness=str(data.get("endianness", "little")),
        )
