"""Asynchronous buffered data logger supporting TXT, CSV, HTML, and RAW binary formats."""

from __future__ import annotations

import csv
import html
import queue
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional


def _format_ascii_safe(data: bytes) -> str:
    return "".join(chr(b) if 32 <= b <= 126 else "." for b in data)


class DataLogger:
    """Non-blocking background file logger writing to a user-specified directory."""

    def __init__(self) -> None:
        self._active = False
        self._directory: Optional[Path] = None
        self._format: str = "TXT"
        self._file_path: Optional[Path] = None
        self._queue: "queue.Queue[tuple]" = queue.Queue(maxsize=10000)
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._records_written = 0

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def current_file(self) -> Optional[Path]:
        return self._file_path

    @property
    def records_written(self) -> int:
        return self._records_written

    def start(self, directory: str | Path, fmt: str = "TXT", prefix: str = "smartcom_log") -> Path:
        """Start logging to `directory` in TXT, CSV, HTML, or RAW format."""
        self.stop()
        out_dir = Path(directory).expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        fmt = fmt.upper()
        ext_map = {"TXT": ".txt", "CSV": ".csv", "HTML": ".html", "RAW": ".bin"}
        ext = ext_map.get(fmt, ".txt")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        file_path = out_dir / f"{prefix}_{stamp}{ext}"

        self._directory = out_dir
        self._format = fmt
        self._file_path = file_path
        self._records_written = 0
        self._stop_event.clear()
        self._active = True

        self._thread = threading.Thread(
            target=self._writer_loop,
            args=(file_path, fmt),
            name="SmartCom-Logger",
            daemon=True,
        )
        self._thread.start()
        return file_path

    def log_frame(
        self,
        timestamp: float,
        direction: str,
        data: bytes,
        ai_note: str = "",
    ) -> None:
        """Enqueue a communication frame for asynchronous disk logging."""
        if not self._active:
            return
        try:
            self._queue.put_nowait((timestamp, direction, data, ai_note))
        except queue.Full:
            pass

    def stop(self) -> None:
        """Flush all pending records and close the active log file."""
        if not self._active:
            return
        self._active = False
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._thread = None

    def _writer_loop(self, file_path: Path, fmt: str) -> None:
        if fmt == "RAW":
            with open(file_path, "wb") as f:
                while not (self._stop_event.is_set() and self._queue.empty()):
                    try:
                        _, _, data, _ = self._queue.get(timeout=0.1)
                        f.write(data)
                        self._records_written += 1
                    except queue.Empty:
                        f.flush()
                f.flush()
            return

        with open(file_path, "w", encoding="utf-8", newline="") as f:
            csv_writer = None
            if fmt == "CSV":
                csv_writer = csv.writer(f)
                csv_writer.writerow(["Timestamp", "Direction", "Length", "HEX", "ASCII", "AI_Diagnostics"])
            elif fmt == "HTML":
                f.write(
                    "<!DOCTYPE html><html><head><meta charset='utf-8'>"
                    "<title>SmartCom Communication Log</title>"
                    "<style>body{background:#0F172A;color:#E2E8F0;font-family:Consolas,monospace;font-size:13px;padding:16px;}"
                    ".tx{color:#38BDF8;}.rx{color:#10B981;}.sys{color:#F59E0B;}.err{color:#F87171;font-weight:bold;}"
                    ".ts{color:#64748B;margin-right:8px;}div.row{margin:3px 0;}</style></head><body>"
                    f"<h2>SmartCom Session Log — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</h2>\n"
                )
            else:
                f.write(f"# SmartCom Session Log — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")

            last_flush = time.time()
            while not (self._stop_event.is_set() and self._queue.empty()):
                try:
                    ts, direction, data, ai_note = self._queue.get(timeout=0.1)
                except queue.Empty:
                    if time.time() - last_flush > 1.0:
                        f.flush()
                        last_flush = time.time()
                    continue

                ts_str = datetime.fromtimestamp(ts).strftime("%H:%M:%S.%f")[:-3]
                hex_str = data.hex(" ").upper()
                ascii_str = _format_ascii_safe(data)

                if fmt == "CSV" and csv_writer is not None:
                    csv_writer.writerow([ts_str, direction, len(data), hex_str, ascii_str, ai_note])
                elif fmt == "HTML":
                    cls = "tx" if direction == "TX" else ("rx" if direction == "RX" else "sys")
                    note_html = f" <span class='err'>[AI: {html.escape(ai_note)}]</span>" if ai_note else ""
                    f.write(
                        f"<div class='row'><span class='ts'>[{ts_str}]</span>"
                        f"<span class='{cls}'>[{direction}] ({len(data)}B) {hex_str} | {html.escape(ascii_str)}</span>"
                        f"{note_html}</div>\n"
                    )
                else:
                    note_txt = f"  [AI: {ai_note}]" if ai_note else ""
                    f.write(f"[{ts_str}] [{direction:3s}] ({len(data):4d}B) HEX: {hex_str} | ASCII: {ascii_str}{note_txt}\n")

                self._records_written += 1
                if time.time() - last_flush > 1.0:
                    f.flush()
                    last_flush = time.time()

            if fmt == "HTML":
                f.write("</body></html>\n")
            f.flush()
