"""Lightweight on-device ML anomaly detection engine (< 1 MB bundled model + live adaptation).

Ships with a pre-trained 7-32-16-4-16-32-7 NumPy Neural Autoencoder
(`models/smartcom_anomaly_net.npz`, ~10 KB) for instant zero-cold-start inference
from Packet #1, and seamlessly pairs with a live scikit-learn IsolationForest
(or NumPy Z-score fallback) that adapts to the user's specific device stream.
"""

from __future__ import annotations

import pickle
import queue
import threading
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Deque, List, Optional, Tuple

import numpy as np

from .checksum import ChecksumConfig

try:
    from sklearn.ensemble import IsolationForest

    HAS_SKLEARN = True
except ImportError:
    IsolationForest = None  # type: ignore
    HAS_SKLEARN = False


DEFAULT_MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
DEFAULT_MODEL_PATH = DEFAULT_MODELS_DIR / "smartcom_anomaly_net.npz"


@dataclass
class AIAnalysisResult:
    """Inference output for a single analyzed frame."""

    timestamp: float
    direction: str
    packet_len: int
    anomaly_score: float  # Higher = more normal; negative = anomalous
    is_anomaly: bool
    severity: str  # "OK", "INFO", "WARNING", "CRITICAL"
    issues: List[str]
    model_state: str


def _shannon_entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = np.bincount(np.frombuffer(data, dtype=np.uint8), minlength=256)
    probs = counts[counts > 0] / float(len(data))
    return float(-np.sum(probs * np.log2(probs)))


def extract_features(data: bytes, inter_arrival_ms: float) -> np.ndarray:
    """Extract a 7-dimensional numerical feature vector from a raw communication frame."""
    n = len(data)
    if n == 0:
        return np.zeros(7, dtype=np.float64)

    arr = np.frombuffer(data, dtype=np.uint8)
    mean_val = float(np.mean(arr))
    std_val = float(np.std(arr))
    entropy = _shannon_entropy(data)
    null_ratio = float(np.count_nonzero(arr == 0)) / n
    printable_ratio = float(np.count_nonzero((arr >= 32) & (arr <= 126))) / n
    iat = min(max(inter_arrival_ms, 0.0), 10000.0)
    return np.array([float(n), iat, entropy, mean_val, std_val, null_ratio, printable_ratio], dtype=np.float64)


class PretrainedAnomalyNet:
    """Pre-trained lightweight neural autoencoder loaded from `.npz` weights (< 1 MB)."""

    def __init__(self, model_path: Path) -> None:
        self.path = Path(model_path).resolve()
        if not self.path.exists():
            raise FileNotFoundError(f"Model file not found: {self.path}")
        self.size_bytes = self.path.stat().st_size
        with np.load(self.path, allow_pickle=False) as npz:
            required = ("mean", "std", "threshold", "num_layers")
            missing = [k for k in required if k not in npz.files]
            if missing:
                raise ValueError(f"Invalid AnomalyNet .npz file (missing keys: {', '.join(missing)})")
            self.mean = np.array(npz["mean"], dtype=np.float64, copy=True)
            self.std = np.array(npz["std"], dtype=np.float64, copy=True)
            self.threshold = float(npz["threshold"][0])
            num_layers = int(npz["num_layers"][0])
            self.weights = [np.array(npz[f"W{i}"], dtype=np.float64, copy=True) for i in range(num_layers)]
            self.biases = [np.array(npz[f"b{i}"], dtype=np.float64, copy=True) for i in range(num_layers)]

    def to_dict(self) -> dict:
        out = {
            "mean": self.mean.astype(np.float32),
            "std": self.std.astype(np.float32),
            "threshold": np.array([self.threshold], dtype=np.float32),
            "num_layers": np.array([len(self.weights)], dtype=np.int32),
        }
        for i, (W, b) in enumerate(zip(self.weights, self.biases)):
            out[f"W{i}"] = W.astype(np.float32)
            out[f"b{i}"] = b.astype(np.float32)
        return out

    def score_feature(self, feat: np.ndarray, sensitivity_mult: float = 1.0) -> Tuple[float, bool, int]:
        """Run forward pass and return (score, is_anomaly, top_error_feature_idx)."""
        xn = (feat - self.mean) / self.std
        a = xn.reshape(1, -1)
        last = len(self.weights) - 1
        for idx, (W, b) in enumerate(zip(self.weights, self.biases)):
            z = a @ W + b
            a = np.tanh(z) if idx < last else z

        sq_err = (a[0] - xn) ** 2
        mse = float(np.mean(sq_err))
        eff_thresh = max(1e-5, self.threshold * sensitivity_mult)
        score = float((eff_thresh - mse) / eff_thresh)
        top_idx = int(np.argmax(sq_err))
        return (score, mse > eff_thresh, top_idx)


class SmartComAIEngine:
    """On-device ML + protocol-aware anomaly detector with bundled pre-trained weights."""

    FEATURE_NAMES = ["length", "timing_iat", "entropy", "byte_mean", "byte_std", "null_ratio", "ascii_ratio"]

    def __init__(
        self,
        baseline_samples: int = 40,
        contamination: float = 0.05,
        on_result: Optional[Callable[[AIAnalysisResult], None]] = None,
        pretrained_model_path: Optional[Path] = DEFAULT_MODEL_PATH,
    ) -> None:
        self.baseline_samples = max(15, baseline_samples)
        self.contamination = min(max(contamination, 0.01), 0.25)
        self._on_result = on_result
        self.last_load_error: str = ""

        self._lock = threading.RLock()
        self._pretrained: Optional[PretrainedAnomalyNet] = None
        if pretrained_model_path and Path(pretrained_model_path).exists():
            try:
                self._pretrained = PretrainedAnomalyNet(Path(pretrained_model_path))
            except Exception as exc:
                self.last_load_error = str(exc)
                self._pretrained = None

        self._live_model = None
        self._training_buffer: List[np.ndarray] = []
        self._recent_features: Deque[np.ndarray] = deque(maxlen=500)
        self._mean: Optional[np.ndarray] = None
        self._std: Optional[np.ndarray] = None

        self._last_rx_ts: Optional[float] = None
        self._last_hb_val: Optional[int] = None
        self._hb_span: Optional[Tuple[int, int, str]] = None
        self._hb_max: int = 255
        self._checksum_cfg: Optional[ChecksumConfig] = None

        self._queue: "queue.Queue[Tuple[float, str, bytes]]" = queue.Queue(maxsize=2048)
        self._stop_event = threading.Event()
        self._worker: Optional[threading.Thread] = None

    @property
    def engine_backend_name(self) -> str:
        live = "IsolationForest" if HAS_SKLEARN else "Adaptive-ZScore"
        if self._pretrained is not None:
            kb = self._pretrained.size_bytes / 1024.0
            return f"{self._pretrained.path.name} ({kb:.1f} KB) + {live}"
        return f"{live} (live baseline)"

    @property
    def has_pretrained_model(self) -> bool:
        return self._pretrained is not None

    @property
    def is_trained(self) -> bool:
        with self._lock:
            return self._pretrained is not None or self._live_model is not None or self._mean is not None

    def configure_protocol_checks(
        self,
        checksum_cfg: Optional[ChecksumConfig] = None,
        heartbeat_span: Optional[Tuple[int, int, str]] = None,
        heartbeat_max: int = 255,
    ) -> None:
        with self._lock:
            self._checksum_cfg = checksum_cfg
            self._hb_span = heartbeat_span
            self._hb_max = max(1, heartbeat_max)
            self._last_hb_val = None

    def set_contamination(self, contamination: float) -> None:
        with self._lock:
            self.contamination = min(max(contamination, 0.01), 0.25)
            if len(self._recent_features) >= self.baseline_samples:
                self._fit_live_model_locked(list(self._recent_features))

    def reset_baseline(self) -> None:
        with self._lock:
            self._live_model = None
            self._mean = None
            self._std = None
            self._training_buffer.clear()
            self._recent_features.clear()
            self._last_rx_ts = None
            self._last_hb_val = None

    def start_worker(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._stop_event.clear()
        self._worker = threading.Thread(target=self._worker_loop, name="SmartCom-AI", daemon=True)
        self._worker.start()

    def stop_worker(self) -> None:
        self._stop_event.set()
        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=1.5)
        self._worker = None

    def submit_frame(self, timestamp: float, direction: str, data: bytes) -> None:
        if direction not in ("RX", "CH1", "CH2") or not data:
            return
        try:
            self._queue.put_nowait((timestamp, direction, data))
        except queue.Full:
            try:
                self._queue.get_nowait()
                self._queue.put_nowait((timestamp, direction, data))
            except queue.Empty:
                pass

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                ts, direction, data = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            res = self.analyze_sync(ts, direction, data)
            if self._on_result is not None:
                self._on_result(res)

    def _fit_live_model_locked(self, samples: List[np.ndarray]) -> None:
        X = np.vstack(samples)
        self._mean = np.mean(X, axis=0)
        self._std = np.std(X, axis=0) + 1e-6
        if HAS_SKLEARN and IsolationForest is not None:
            model = IsolationForest(
                n_estimators=64,
                max_samples=min(256, len(samples)),
                contamination=self.contamination,
                random_state=42,
                n_jobs=1,
            )
            model.fit(X)
            self._live_model = model
        else:
            self._live_model = None

    def analyze_sync(self, timestamp: float, direction: str, data: bytes) -> AIAnalysisResult:
        with self._lock:
            iat_ms = 50.0
            if self._last_rx_ts is not None:
                iat_ms = max(0.0, (timestamp - self._last_rx_ts) * 1000.0)
            self._last_rx_ts = timestamp

            feat = extract_features(data, iat_ms)
            issues: List[str] = []
            severity = "OK"

            if self._checksum_cfg and self._checksum_cfg.enabled and self._checksum_cfg.algorithm != "NONE":
                valid, expected, actual = self._checksum_cfg.verify_packet(data)
                if not valid and expected:
                    issues.append(
                        f"Checksum mismatch ({self._checksum_cfg.algorithm}): "
                        f"expected {expected.hex(' ').upper()}, got {actual.hex(' ').upper()}"
                    )
                    severity = "CRITICAL"

            if self._hb_span is not None:
                offset, length, endianness = self._hb_span
                if len(data) >= offset + length:
                    order = "big" if endianness.lower().startswith("b") else "little"
                    hb_val = int.from_bytes(data[offset : offset + length], byteorder=order, signed=False)
                    if self._last_hb_val is not None:
                        expected_hb = (self._last_hb_val + 1) % (self._hb_max + 1)
                        if hb_val == self._last_hb_val:
                            issues.append(f"Duplicate heartbeat counter ({hb_val}) — possible stall or retransmit")
                            if severity != "CRITICAL":
                                severity = "WARNING"
                        elif hb_val != expected_hb:
                            gap = (hb_val - expected_hb) % (self._hb_max + 1)
                            issues.append(
                                f"Heartbeat gap: expected {expected_hb}, got {hb_val} (~{gap} frame(s) missed)"
                            )
                            severity = "CRITICAL"
                    self._last_hb_val = hb_val

            if len(data) >= 4:
                if all(b == 0x00 for b in data):
                    issues.append(f"All-zero frame ({len(data)} B) — possible disconnected RX line / floating ground")
                    severity = "CRITICAL"
                elif all(b == 0xFF for b in data):
                    issues.append(f"All-0xFF frame ({len(data)} B) — possible baud mismatch or idle line noise")
                    severity = "CRITICAL"

            self._recent_features.append(feat)
            if self._mean is None:
                self._training_buffer.append(feat)
                if len(self._training_buffer) >= self.baseline_samples:
                    self._fit_live_model_locked(self._training_buffer)

            score = 0.0
            ml_anomaly = False
            top_idx = 0

            if self._mean is not None:
                if self._live_model is not None:
                    score = float(self._live_model.decision_function(feat.reshape(1, -1))[0])
                    ml_anomaly = score < 0.0
                    model_state = "ACTIVE (IsolationForest)"
                else:
                    z = np.abs((feat - self._mean) / self._std)
                    max_z = float(np.max(z))
                    score = float(1.0 - (max_z / 3.5))
                    ml_anomaly = max_z > 3.5
                    model_state = "ACTIVE (Adaptive-ZScore)"
                top_idx = int(np.argmax(np.abs((feat - self._mean) / self._std)))
            elif self._pretrained is not None:
                sens_mult = 0.05 / self.contamination
                score, ml_anomaly, top_idx = self._pretrained.score_feature(feat, sensitivity_mult=sens_mult)
                model_state = f"READY (AnomalyNet; adapting {len(self._training_buffer)}/{self.baseline_samples})"
            else:
                model_state = f"CALIBRATING ({len(self._training_buffer)}/{self.baseline_samples})"

            if ml_anomaly:
                ref_mean = self._mean[top_idx] if self._mean is not None else (
                    self._pretrained.mean[top_idx] if self._pretrained is not None else 0.0
                )
                issues.append(
                    f"ML anomaly (score {score:.3f}): unusual {self.FEATURE_NAMES[top_idx]} "
                    f"(value={feat[top_idx]:.2f}, baseline={ref_mean:.2f})"
                )
                if severity == "OK":
                    severity = "WARNING"

            return AIAnalysisResult(
                timestamp=timestamp,
                direction=direction,
                packet_len=len(data),
                anomaly_score=score,
                is_anomaly=len(issues) > 0,
                severity=severity,
                issues=issues,
                model_state=model_state,
            )

    def save_model(self, path: Path) -> None:
        """Persist either AnomalyNet (.npz) or full session baseline (.pkl) to disk."""
        with self._lock:
            path = Path(path)
            if path.suffix.lower() == ".npz":
                if self._pretrained is None:
                    raise ValueError("No AnomalyNet weights loaded to save as .npz.")
                np.savez_compressed(path, **self._pretrained.to_dict())
                return

            mean = self._mean if self._mean is not None else (
                self._pretrained.mean if self._pretrained is not None else None
            )
            std = self._std if self._std is not None else (
                self._pretrained.std if self._pretrained is not None else None
            )
            payload = {
                "model": self._live_model,
                "mean": mean,
                "std": std,
                "baseline_samples": self.baseline_samples,
                "contamination": self.contamination,
                "pretrained_path": str(self._pretrained.path) if self._pretrained is not None else None,
            }
            with open(path, "wb") as f:
                pickle.dump(payload, f)

    def load_model(self, path: Path) -> Tuple[bool, str]:
        """Load a `.npz` AnomalyNet weight file or a `.pkl` baseline model.

        Returns:
            (success, human_readable_message)
        """
        with self._lock:
            try:
                p = Path(path).resolve()
                if not p.exists():
                    return (False, f"File does not exist: {p}")

                suffix = p.suffix.lower()
                if suffix == ".npz":
                    net = PretrainedAnomalyNet(p)
                    self._pretrained = net
                    # Reset stale live baseline so the newly loaded .npz takes immediate effect
                    self._live_model = None
                    self._mean = None
                    self._std = None
                    self._training_buffer.clear()
                    self.last_load_error = ""
                    return (True, f"Loaded AnomalyNet weights: {p.name} ({net.size_bytes / 1024.0:.1f} KB)")

                if suffix == ".pkl":
                    with open(p, "rb") as f:
                        payload = pickle.load(f)
                    if not isinstance(payload, dict):
                        return (False, "Unsupported .pkl format: expected a SmartCom model dictionary.")
                    self._live_model = payload.get("model")
                    self._mean = payload.get("mean")
                    self._std = payload.get("std")
                    self.baseline_samples = int(payload.get("baseline_samples", self.baseline_samples))
                    self.contamination = float(payload.get("contamination", self.contamination))
                    pt_path = payload.get("pretrained_path")
                    if pt_path and Path(pt_path).exists():
                        self._pretrained = PretrainedAnomalyNet(Path(pt_path))
                    if self._mean is None and self._pretrained is None:
                        return (False, "The .pkl file contains no trained baseline or pre-trained weights.")
                    self.last_load_error = ""
                    return (True, f"Loaded baseline model: {p.name}")

                return (False, f"Unsupported model file extension '{suffix}'. Please choose a .npz or .pkl file.")
            except Exception as exc:
                self.last_load_error = str(exc)
                return (False, f"Failed to load model: {exc}")
