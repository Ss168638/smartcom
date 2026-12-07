# SmartCom — Cross-Platform Intelligent Serial & Network Protocol Analyzer

SmartCom is a modern, Docklight-inspired communication analyzer built with **Python** and **PySide6**, running natively on **Windows 10/11, macOS, and Linux**. Made with AI.

## Key Features
- **Cross-Platform Transports**: Serial (`COM` / `/dev/ttyUSB*` / `/dev/cu.*`), TCP Client, TCP Server, and UDP Peer/Server.
- **Docklight-Style Console & Sequences**: 8-bit oriented live monitor (`HEX`, `ASCII`, `DEC`, `BIN`, `HEX+ASCII`), timestamps, quick keyboard send bar, reusable Send Sequences, and wildcard Receive Sequences with auto-reply.
- **Tabular Custom Packet Builder**: Row-based field editor (`UINT8/16/32`, `INT8/16/32`, `FLOAT32`, `HEX`, `ASCII`, Little/Big endian), auto-incrementing **Heartbeat Counter**, and flexible **Byte-Range Checksum** (`MOD256`, `TWOS_COMP8`, `XOR8`, `SUM16`, `CRC-8`, `CRC-8/MAXIM`, `CRC-16/MODBUS`, `CRC-16/CCITT-FALSE`, `CRC-16/XMODEM`, `CRC-32`) with configurable start byte, end byte, and storage offset.
- **Integrated On-Device AI (< 5 MB)**: Background `scikit-learn` `IsolationForest` + protocol-aware analyzer detecting checksum errors, heartbeat gaps/duplicates, line faults, timing jitter, and byte-entropy anomalies without blocking I/O or UI.
- **Quick Visualization Dashboard**: Real-time KPI cards, TX/RX throughput plot, and AI anomaly score timeline via PyQtGraph.
- **Scalable SVG UAV Icon**: HiDPI-aware vector UAV icon rendered cleanly in the window title bar, toolbar, Help dialog, and OS taskbar.
- **Async Data Logging**: Save sessions in `TXT`, `CSV`, `HTML`, or `RAW` binary format to any user-specified folder.
- **Built-in Help Documentation**: Press `F1` or open **Help → SmartCom Documentation** inside the app.

## Installation & Running

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS / Linux: source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

## Running Unit Tests

```bash
python -m unittest discover -s tests -v
```
