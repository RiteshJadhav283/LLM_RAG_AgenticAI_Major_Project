"""PHI-free operational and clinical safety metrics with Prometheus text exposition."""
from collections import Counter
import threading

_LOCK = threading.Lock()
_COUNTERS: Counter[str] = Counter()
_LATENCY_MS: list[float] = []


def inc(metric: str, labels: dict[str, str] | None = None, amount: int = 1) -> None:
    label_str = ",".join(f'{k}="{v}"' for k, v in sorted((labels or {}).items()))
    key = f"{metric}{{{label_str}}}" if label_str else metric
    with _LOCK:
        _COUNTERS[key] += amount


def observe_latency(ms: float) -> None:
    with _LOCK:
        _LATENCY_MS.append(float(ms))
        if len(_LATENCY_MS) > 1000:
            del _LATENCY_MS[:-1000]


def prometheus_text() -> str:
    """Render all counters and latency summary in Prometheus exposition format."""
    with _LOCK:
        lines = [f"{k} {v}" for k, v in sorted(_COUNTERS.items())]
        if _LATENCY_MS:
            sorted_lat = sorted(_LATENCY_MS)
            p50 = sorted_lat[len(sorted_lat) // 2]
            p95 = sorted_lat[min(len(sorted_lat) - 1, int(len(sorted_lat) * 0.95))]
            lines.append(f"shiftcare_draft_latency_ms_p50 {p50:.2f}")
            lines.append(f"shiftcare_draft_latency_ms_p95 {p95:.2f}")
            lines.append(f"shiftcare_draft_latency_ms_count {len(sorted_lat)}")
    return "\n".join(lines) + ("\n" if lines else "")
