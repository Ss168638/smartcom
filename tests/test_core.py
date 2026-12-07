"""Unit tests for SmartCom core engines (checksums, packets, heartbeat, pre-trained AI model, sequences, logger, SVG)."""

from __future__ import annotations

import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from core.ai_engine import DEFAULT_MODEL_PATH, SmartComAIEngine
from core.checksum import ChecksumConfig, compute_checksum_bytes, compute_checksum_int
from core.logger import DataLogger
from core.packet_builder import PacketTemplate
from core.sequences import ReceiveSequence, SendSequence


class TestChecksumEngine(unittest.TestCase):
    def test_standard_algorithms(self) -> None:
        sample = b"123456789"
        self.assertEqual(compute_checksum_int(sample, "CRC-16/MODBUS"), 0x4B37)
        self.assertEqual(compute_checksum_int(sample, "CRC-16/CCITT-FALSE"), 0x29B1)
        self.assertEqual(compute_checksum_int(sample, "CRC-32"), 0xCBF43926)
        self.assertEqual(compute_checksum_int(bytes([0x10, 0x20, 0x30]), "MOD256"), 0x60)
        self.assertEqual(compute_checksum_int(bytes([0xAA, 0x55]), "XOR8"), 0xFF)
        self.assertEqual(len(compute_checksum_bytes(sample, "CRC-16/MODBUS", "little")), 2)

    def test_range_and_store_byte(self) -> None:
        pkt = bytearray(b"\xAA\x55\x01\x02\x03\x00\x00")
        cfg = ChecksumConfig(
            enabled=True,
            algorithm="CRC-16/MODBUS",
            start_byte=0,
            end_byte=4,
            store_byte=5,
            endianness="little",
        )
        out = cfg.apply_to_packet(pkt)
        valid, expected, actual = cfg.verify_packet(out)
        self.assertTrue(valid)
        self.assertEqual(expected, actual)

        corrupted = bytearray(out)
        corrupted[2] ^= 0xFF
        valid_bad, _, _ = cfg.verify_packet(bytes(corrupted))
        self.assertFalse(valid_bad)


class TestPacketBuilderAndHeartbeat(unittest.TestCase):
    def test_default_uav_template_and_heartbeat_rollover(self) -> None:
        tmpl = PacketTemplate.create_default_uav_template()
        tmpl.heartbeat.current_value = 254
        tmpl.heartbeat.max_value = 255

        p1 = tmpl.build_packet(advance_heartbeat=True)
        p2 = tmpl.build_packet(advance_heartbeat=True)
        p3 = tmpl.build_packet(advance_heartbeat=True)

        self.assertEqual(len(p1), 10)
        self.assertEqual(p1[4], 254)
        self.assertEqual(p2[4], 255)
        self.assertEqual(p3[4], 0)

        for pkt in (p1, p2, p3):
            ok, _, _ = tmpl.checksum.verify_packet(pkt)
            self.assertTrue(ok)


class TestSequences(unittest.TestCase):
    def test_send_and_wildcard_receive(self) -> None:
        s = SendSequence("Cmd", "AA 55 01 02", "HEX")
        self.assertEqual(s.to_bytes(), b"\xAA\x55\x01\x02")

        r = ReceiveSequence("HeaderMatch", "AA 55 ?? 02", "HEX")
        self.assertTrue(r.matches(b"\x00\xAA\x55\x99\x02\xFF"))
        self.assertFalse(r.matches(b"\xAA\x55\x99\x03"))


class TestPretrainedAndLiveAIEngine(unittest.TestCase):
    def test_bundled_pretrained_model_immediate_inference(self) -> None:
        self.assertTrue(DEFAULT_MODEL_PATH.exists(), "Bundled smartcom_anomaly_net.npz is missing")
        self.assertLess(DEFAULT_MODEL_PATH.stat().st_size, 1024 * 1024)

        ai = SmartComAIEngine(baseline_samples=40, contamination=0.05)
        self.assertTrue(ai.has_pretrained_model)
        self.assertTrue(ai.is_trained)

        tmpl = PacketTemplate.create_default_uav_template()
        normal_pkt = tmpl.build_packet(advance_heartbeat=True)
        res_ok = ai.analyze_sync(time.time(), "RX", normal_pkt)
        self.assertFalse(res_ok.is_anomaly)

        garbage = bytes((i * 73 + 19) & 0xFF for i in range(240))
        res_bad = ai.analyze_sync(time.time() + 4.5, "RX", garbage)
        self.assertTrue(res_bad.is_anomaly)
        self.assertIn("ML anomaly", " ".join(res_bad.issues))

    def test_save_and_load_npz_and_pkl_models(self) -> None:
        ai = SmartComAIEngine(baseline_samples=40)
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Reload bundled .npz directly
            ok_npz, msg_npz = ai.load_model(DEFAULT_MODEL_PATH)
            self.assertTrue(ok_npz, msg_npz)

            # 2. Save .npz copy and reload
            copy_npz = Path(tmp) / "copy_net.npz"
            ai.save_model(copy_npz)
            ok_copy, msg_copy = ai.load_model(copy_npz)
            self.assertTrue(ok_copy, msg_copy)

            # 3. Save .pkl BEFORE 40 live frames and reload (previously failed!)
            early_pkl = Path(tmp) / "early.pkl"
            ai.save_model(early_pkl)
            ai2 = SmartComAIEngine(pretrained_model_path=None)
            ok_pkl, msg_pkl = ai2.load_model(early_pkl)
            self.assertTrue(ok_pkl, msg_pkl)

            # 4. Invalid file returns clean (False, reason)
            bad_file = Path(tmp) / "bad.txt"
            bad_file.write_text("not a model", encoding="utf-8")
            ok_bad, msg_bad = ai2.load_model(bad_file)
            self.assertFalse(ok_bad)
            self.assertIn("Unsupported", msg_bad)

    def test_live_adaptation_and_protocol_checks(self) -> None:
        tmpl = PacketTemplate.create_default_uav_template()
        ai = SmartComAIEngine(baseline_samples=20, contamination=0.05)
        ai.configure_protocol_checks(
            checksum_cfg=tmpl.checksum,
            heartbeat_span=tmpl.find_heartbeat_span(),
            heartbeat_max=255,
        )

        t0 = time.time()
        for i in range(25):
            pkt = tmpl.build_packet(advance_heartbeat=True)
            res = ai.analyze_sync(t0 + i * 0.05, "RX", pkt)
            self.assertFalse(res.is_anomaly)

        tmpl.heartbeat.current_value = (tmpl.heartbeat.current_value + 5) % 256
        bad_pkt = bytearray(tmpl.build_packet(advance_heartbeat=True))
        bad_pkt[-1] ^= 0xFF
        res_bad = ai.analyze_sync(t0 + 26 * 0.05, "RX", bytes(bad_pkt))
        self.assertTrue(res_bad.is_anomaly)
        self.assertEqual(res_bad.severity, "CRITICAL")
        joined = " ".join(res_bad.issues)
        self.assertIn("Checksum mismatch", joined)
        self.assertIn("Heartbeat gap", joined)


class TestDataLoggerAndSVG(unittest.TestCase):
    def test_multi_format_logging(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for fmt in ("TXT", "CSV", "HTML", "RAW"):
                logger = DataLogger()
                path = logger.start(tmp, fmt=fmt)
                logger.log_frame(time.time(), "RX", b"\xAA\x55\x01\x02", ai_note="OK")
                logger.log_frame(time.time(), "TX", b"\xAA\x55\x01\x03")
                time.sleep(0.15)
                logger.stop()
                self.assertTrue(path.exists())
                self.assertGreater(path.stat().st_size, 0)

    def test_uav_svg_is_valid_xml(self) -> None:
        svg_path = Path(__file__).resolve().parent.parent / "assets" / "uav_icon.svg"
        tree = ET.parse(svg_path)
        root = tree.getroot()
        self.assertTrue(root.tag.endswith("svg"))


if __name__ == "__main__":
    unittest.main()
