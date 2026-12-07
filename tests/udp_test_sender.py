"""Standalone UDP localhost sender for testing SmartCom live reception & AI anomaly inference.

Matches SmartCom's default UDP Local Port (5001) and default UAV Telemetry Frame:
  [0..1] Sync Header  : AA 55 (HEX)
  [2]    System ID    : UINT8 (1)
  [3]    Msg ID       : UINT8 (16)
  [4]    Heartbeat    : UINT8 (rolling 0..255)
  [5]    Mode Flags   : UINT8 (0x01)
  [6..7] Setpoint     : UINT16 little-endian
  [8..9] CRC-16/MODBUS: UINT16 little-endian over bytes 0..7

Usage:
    python udp_test_sender.py
    python udp_test_sender.py --host 127.0.0.1 --port 5001 --interval 0.05 --loop
"""

from __future__ import annotations

import argparse
import random
import socket
import struct
import time


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def build_uav_frame(heartbeat: int, setpoint: int = 1500, corrupt_crc: bool = False) -> bytes:
    header_and_payload = struct.pack(
        "<2sBBBBH",
        b"\xAA\x55",
        1,
        16,
        heartbeat & 0xFF,
        0x01,
        setpoint & 0xFFFF,
    )
    crc = crc16_modbus(header_and_payload)
    if corrupt_crc:
        crc ^= 0xFFFF
    return header_and_payload + struct.pack("<H", crc)


def run_sender(host: str, port: int, interval: float, baseline_count: int, loop: bool) -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    target = (host, port)
    hb = 0
    cycle = 0

    print(f"[SmartCom UDP Sender] Target: {host}:{port} | Interval: {interval*1000:.0f} ms")
    print("In SmartCom: select 'UDP', set Local Port to", port, "and click 'Connect'.\n")

    try:
        while True:
            cycle += 1
            print(f"--- Cycle {cycle}: Sending {baseline_count} clean UAV telemetry frames ---")
            for _ in range(baseline_count):
                setpoint = random.randint(1450, 1550)
                pkt = build_uav_frame(hb, setpoint=setpoint)
                sock.sendto(pkt, target)
                hb = (hb + 1) & 0xFF
                time.sleep(interval)

            print(f"--- Cycle {cycle}: Injecting 6 distinct anomaly scenarios ---")

            # 1. Corrupted Checksum
            bad_crc = build_uav_frame(hb, setpoint=1500, corrupt_crc=True)
            sock.sendto(bad_crc, target)
            print(f"  [1] Sent CORRUPTED CRC frame (hb={hb}): {bad_crc.hex(' ').upper()}")
            hb = (hb + 1) & 0xFF
            time.sleep(interval * 2)

            # 2. Heartbeat Gap (skip 5 frames)
            hb = (hb + 5) & 0xFF
            gap_pkt = build_uav_frame(hb, setpoint=1510)
            sock.sendto(gap_pkt, target)
            print(f"  [2] Sent HEARTBEAT GAP frame (jumped to hb={hb})")
            time.sleep(interval * 2)

            # 3. Duplicate Heartbeat (repeat same hb)
            dup_pkt = build_uav_frame(hb, setpoint=1510)
            sock.sendto(dup_pkt, target)
            print(f"  [3] Sent DUPLICATE HEARTBEAT frame (repeated hb={hb})")
            hb = (hb + 1) & 0xFF
            time.sleep(interval * 2)

            # 4. All-Zero Line Fault
            zero_pkt = b"\x00" * 16
            sock.sendto(zero_pkt, target)
            print("  [4] Sent ALL-ZERO fault frame (16 bytes of 0x00)")
            time.sleep(interval * 2)

            # 5. All-0xFF Noise Fault
            ff_pkt = b"\xFF" * 16
            sock.sendto(ff_pkt, target)
            print("  [5] Sent ALL-0xFF fault frame (16 bytes of 0xFF)")
            time.sleep(interval * 2)

            # 6. Timing Stall + High-Entropy Random Burst (triggers ML AnomalyNet / IsolationForest)
            time.sleep(1.2)
            burst_pkt = bytes(random.getrandbits(8) for _ in range(180))
            sock.sendto(burst_pkt, target)
            print("  [6] Sent TIMING STALL + 180-byte high-entropy burst (ML statistical anomaly)")
            time.sleep(interval * 2)

            print(f"--- Cycle {cycle}: Sending 15 recovery frames ---")
            for _ in range(15):
                pkt = build_uav_frame(hb, setpoint=random.randint(1480, 1520))
                sock.sendto(pkt, target)
                hb = (hb + 1) & 0xFF
                time.sleep(interval)

            if not loop:
                print("\nDone. Pass --loop to repeat continuously.")
                break
    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        sock.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="UDP localhost telemetry & anomaly sender for SmartCom")
    parser.add_argument("--host", default="127.0.0.1", help="Target host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5001, help="SmartCom Local UDP port (default: 5001)")
    parser.add_argument("--interval", type=float, default=0.05, help="Packet interval in seconds (default: 0.05)")
    parser.add_argument("--baseline", type=int, default=50, help="Clean frames per cycle (default: 50)")
    parser.add_argument("--loop", action="store_true", help="Repeat cycles continuously until Ctrl+C")
    args = parser.parse_args()

    run_sender(args.host, args.port, args.interval, args.baseline, args.loop)


if __name__ == "__main__":
    main()