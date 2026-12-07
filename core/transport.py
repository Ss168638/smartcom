"""Cross-platform asynchronous communication transports: Serial (UART/COM), TCP, and UDP.

Designed to run strictly on dedicated worker threads so UI responsiveness is never
impacted regardless of baud rate or network throughput.
"""

from __future__ import annotations

import queue
import socket
import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

try:
    import serial
    import serial.tools.list_ports

    HAS_PYSERIAL = True
except ImportError:
    serial = None  # type: ignore
    HAS_PYSERIAL = False


@dataclass
class DataFrame:
    """Single transmitted or received frame chunk with timestamp and channel info."""

    timestamp: float
    direction: str  # "RX", "TX", "CH1", "CH2", "SYS"
    data: bytes
    source: str = ""


@dataclass
class TransportConfig:
    """Connection parameters for Serial, TCP Client/Server, or UDP."""

    transport_type: str = "Serial"  # "Serial", "TCP Client", "TCP Server", "UDP"
    # Serial settings
    port: str = ""
    baudrate: int = 115200
    bytesize: int = 8
    parity: str = "N"  # N, E, O, M, S
    stopbits: float = 1.0  # 1, 1.5, 2
    rtscts: bool = False
    xonxoff: bool = False
    # Network settings
    host: str = "127.0.0.1"
    tcp_udp_port: int = 5000
    local_udp_port: int = 5001

    def summary(self) -> str:
        if self.transport_type == "Serial":
            return f"Serial {self.port} @ {self.baudrate} {self.bytesize}{self.parity}{int(self.stopbits)}"
        if self.transport_type == "TCP Client":
            return f"TCP Client -> {self.host}:{self.tcp_udp_port}"
        if self.transport_type == "TCP Server":
            return f"TCP Server :{self.tcp_udp_port}"
        return f"UDP local:{self.local_udp_port} <-> {self.host}:{self.tcp_udp_port}"

    def to_dict(self) -> dict:
        return {
            "transport_type": self.transport_type,
            "port": self.port,
            "baudrate": self.baudrate,
            "bytesize": self.bytesize,
            "parity": self.parity,
            "stopbits": self.stopbits,
            "rtscts": self.rtscts,
            "xonxoff": self.xonxoff,
            "host": self.host,
            "tcp_udp_port": self.tcp_udp_port,
            "local_udp_port": self.local_udp_port,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TransportConfig":
        return cls(
            transport_type=str(data.get("transport_type", "Serial")),
            port=str(data.get("port", "")),
            baudrate=int(data.get("baudrate", 115200)),
            bytesize=int(data.get("bytesize", 8)),
            parity=str(data.get("parity", "N")),
            stopbits=float(data.get("stopbits", 1.0)),
            rtscts=bool(data.get("rtscts", False)),
            xonxoff=bool(data.get("xonxoff", False)),
            host=str(data.get("host", "127.0.0.1")),
            tcp_udp_port=int(data.get("tcp_udp_port", 5000)),
            local_udp_port=int(data.get("local_udp_port", 5001)),
        )


def list_serial_ports() -> List[Tuple[str, str]]:
    """Return list of (device_name, human_description) across Windows, macOS, and Linux."""
    if not HAS_PYSERIAL:
        return []
    ports = []
    for p in serial.tools.list_ports.comports():
        desc = p.description or p.device
        ports.append((p.device, f"{p.device} — {desc}"))
    return sorted(ports, key=lambda x: x[0])


class TransportManager:
    """Thread-safe transport runner managing Serial, TCP Client/Server, and UDP I/O."""

    def __init__(
        self,
        on_frame: Callable[[DataFrame], None],
        on_status: Callable[[bool, str], None],
    ) -> None:
        self._on_frame = on_frame
        self._on_status = on_status
        self._stop_event = threading.Event()
        self._tx_queue: "queue.Queue[bytes]" = queue.Queue(maxsize=4096)
        self._thread: Optional[threading.Thread] = None
        self._connected = False
        self._config: Optional[TransportConfig] = None
        self._last_udp_peer: Optional[Tuple[str, int]] = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(self, config: TransportConfig) -> None:
        """Start the transport I/O worker thread."""
        self.disconnect()
        self._config = config
        self._stop_event.clear()
        self._drain_tx_queue()
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(config,),
            name=f"SmartCom-IO-{config.transport_type}",
            daemon=True,
        )
        self._thread.start()

    def disconnect(self) -> None:
        """Signal the I/O thread to close sockets/ports cleanly."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None
        if self._connected:
            self._connected = False
            self._on_status(False, "Disconnected")

    def send(self, data: bytes) -> bool:
        """Enqueue outgoing bytes without blocking the UI thread."""
        if not self._connected or not data:
            return False
        try:
            self._tx_queue.put_nowait(data)
            return True
        except queue.Full:
            self._on_frame(DataFrame(time.time(), "SYS", b"TX queue full - packet dropped", "transport"))
            return False

    def _drain_tx_queue(self) -> None:
        while True:
            try:
                self._tx_queue.get_nowait()
            except queue.Empty:
                break

    def _run_loop(self, cfg: TransportConfig) -> None:
        try:
            if cfg.transport_type == "Serial":
                self._run_serial(cfg)
            elif cfg.transport_type == "TCP Client":
                self._run_tcp_client(cfg)
            elif cfg.transport_type == "TCP Server":
                self._run_tcp_server(cfg)
            elif cfg.transport_type == "UDP":
                self._run_udp(cfg)
            else:
                self._on_status(False, f"Unsupported transport: {cfg.transport_type}")
        except Exception as exc:
            self._connected = False
            self._on_status(False, f"Transport error: {exc}")

    def _run_serial(self, cfg: TransportConfig) -> None:
        if not HAS_PYSERIAL:
            self._on_status(False, "pyserial is not installed. Run: pip install pyserial")
            return
        if not cfg.port:
            self._on_status(False, "No serial port selected.")
            return

        parity_map = {
            "N": serial.PARITY_NONE,
            "E": serial.PARITY_EVEN,
            "O": serial.PARITY_ODD,
            "M": serial.PARITY_MARK,
            "S": serial.PARITY_SPACE,
        }
        stop_map = {
            1.0: serial.STOPBITS_ONE,
            1.5: serial.STOPBITS_ONE_POINT_FIVE,
            2.0: serial.STOPBITS_TWO,
        }

        ser = serial.Serial(
            port=cfg.port,
            baudrate=cfg.baudrate,
            bytesize=cfg.bytesize,
            parity=parity_map.get(cfg.parity.upper(), serial.PARITY_NONE),
            stopbits=stop_map.get(cfg.stopbits, serial.STOPBITS_ONE),
            rtscts=cfg.rtscts,
            xonxoff=cfg.xonxoff,
            timeout=0.02,
            write_timeout=0.5,
        )
        self._connected = True
        self._on_status(True, f"Connected: {cfg.summary()}")

        try:
            while not self._stop_event.is_set():
                # Transmit pending packets
                while not self._tx_queue.empty():
                    payload = self._tx_queue.get_nowait()
                    ser.write(payload)
                    self._on_frame(DataFrame(time.time(), "TX", payload, cfg.port))

                # Read available bytes efficiently
                waiting = ser.in_waiting
                chunk = ser.read(waiting if waiting > 0 else 4096)
                if chunk:
                    self._on_frame(DataFrame(time.time(), "RX", chunk, cfg.port))
        finally:
            try:
                ser.close()
            except Exception:
                pass
            self._connected = False
            self._on_status(False, "Serial port closed")

    def _run_tcp_client(self, cfg: TransportConfig) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(3.0)
        sock.connect((cfg.host, cfg.tcp_udp_port))
        sock.settimeout(0.02)
        self._connected = True
        self._on_status(True, f"Connected: {cfg.summary()}")

        try:
            while not self._stop_event.is_set():
                while not self._tx_queue.empty():
                    payload = self._tx_queue.get_nowait()
                    sock.sendall(payload)
                    self._on_frame(DataFrame(time.time(), "TX", payload, f"{cfg.host}:{cfg.tcp_udp_port}"))
                try:
                    chunk = sock.recv(4096)
                    if not chunk:
                        self._on_frame(DataFrame(time.time(), "SYS", b"Remote TCP host closed connection", "tcp"))
                        break
                    self._on_frame(DataFrame(time.time(), "RX", chunk, f"{cfg.host}:{cfg.tcp_udp_port}"))
                except socket.timeout:
                    continue
        finally:
            try:
                sock.close()
            except Exception:
                pass
            self._connected = False
            self._on_status(False, "TCP client disconnected")

    def _run_tcp_server(self, cfg: TransportConfig) -> None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", cfg.tcp_udp_port))
        srv.listen(1)
        srv.settimeout(0.2)
        self._connected = True
        self._on_status(True, f"Listening on TCP :{cfg.tcp_udp_port}")

        client_sock: Optional[socket.socket] = None
        client_addr = ""
        try:
            while not self._stop_event.is_set():
                if client_sock is None:
                    try:
                        conn, addr = srv.accept()
                        conn.settimeout(0.02)
                        client_sock = conn
                        client_addr = f"{addr[0]}:{addr[1]}"
                        self._on_frame(
                            DataFrame(time.time(), "SYS", f"TCP client connected: {client_addr}".encode(), "tcp")
                        )
                    except socket.timeout:
                        continue
                else:
                    while not self._tx_queue.empty():
                        payload = self._tx_queue.get_nowait()
                        try:
                            client_sock.sendall(payload)
                            self._on_frame(DataFrame(time.time(), "TX", payload, client_addr))
                        except OSError:
                            client_sock.close()
                            client_sock = None
                            break
                    if client_sock is None:
                        continue
                    try:
                        chunk = client_sock.recv(4096)
                        if not chunk:
                            self._on_frame(
                                DataFrame(time.time(), "SYS", f"TCP client disconnected: {client_addr}".encode(), "tcp")
                            )
                            client_sock.close()
                            client_sock = None
                            continue
                        self._on_frame(DataFrame(time.time(), "RX", chunk, client_addr))
                    except socket.timeout:
                        continue
        finally:
            if client_sock:
                try:
                    client_sock.close()
                except Exception:
                    pass
            try:
                srv.close()
            except Exception:
                pass
            self._connected = False
            self._on_status(False, "TCP server stopped")

    def _run_udp(self, cfg: TransportConfig) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", cfg.local_udp_port))
        sock.settimeout(0.02)
        self._connected = True
        self._on_status(True, f"Connected: {cfg.summary()}")

        try:
            while not self._stop_event.is_set():
                while not self._tx_queue.empty():
                    payload = self._tx_queue.get_nowait()
                    target = (cfg.host, cfg.tcp_udp_port) if cfg.host else self._last_udp_peer
                    if target:
                        sock.sendto(payload, target)
                        self._on_frame(DataFrame(time.time(), "TX", payload, f"{target[0]}:{target[1]}"))
                try:
                    chunk, addr = sock.recvfrom(65535)
                    self._last_udp_peer = addr
                    if chunk:
                        self._on_frame(DataFrame(time.time(), "RX", chunk, f"{addr[0]}:{addr[1]}"))
                except socket.timeout:
                    continue
        finally:
            try:
                sock.close()
            except Exception:
                pass
            self._connected = False
            self._on_status(False, "UDP socket closed")
