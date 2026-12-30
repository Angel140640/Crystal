"""Métricas leves do processo Crystal (sem dependência obrigatória de psutil)."""
from __future__ import annotations

import os
import time
from typing import Any

try:
    import psutil  # opcional; melhora a medição de RSS/CPU quando instalado
except ImportError:  # pragma: no cover - depende do ambiente
    psutil = None


class ProcessMetrics:
    """Coleta métricas do processo atual com baixo overhead."""

    def __init__(self) -> None:
        self.started_at = time.monotonic()
        self._last_cpu = self._cpu_seconds()
        self._last_sample = time.monotonic()
        self._last_cpu_percent = 0.0
        self.gateway_events = 0
        self.dispatch_events = 0
        self._last_event_count = 0

    @staticmethod
    def _cpu_seconds() -> float:
        if psutil is not None:
            try:
                p = psutil.Process(os.getpid())
                t = p.cpu_times()
                return float(t.user + t.system)
            except Exception:
                pass
        t = os.times()
        return float(t.user + t.system)

    @staticmethod
    def _rss_bytes() -> int | None:
        if psutil is not None:
            try:
                return int(psutil.Process(os.getpid()).memory_info().rss)
            except Exception:
                pass
        # Linux /proc: RSS atual, não o pico histórico.
        try:
            with open('/proc/self/status', encoding='ascii') as f:
                for line in f:
                    if line.startswith('VmRSS:'):
                        return int(line.split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            pass
        return None

    def record_gateway_event(self, payload: Any = None) -> None:
        self.gateway_events += 1
        if isinstance(payload, dict) and payload.get('t'):
            self.dispatch_events += 1

    def snapshot(self) -> dict[str, Any]:
        now = time.monotonic()
        cpu_now = self._cpu_seconds()
        elapsed = max(now - self._last_sample, 0.001)
        cpu_delta = max(cpu_now - self._last_cpu, 0.0)
        self._last_cpu_percent = (cpu_delta / elapsed) * 100.0
        self._last_cpu = cpu_now
        self._last_sample = now
        rss = self._rss_bytes()
        return {
            'pid': os.getpid(),
            'uptime_seconds': round(now - self.started_at, 2),
            'rss_bytes': rss,
            'rss_mb': round(rss / (1024 * 1024), 2) if rss is not None else None,
            'cpu_percent': round(self._last_cpu_percent, 2),
            'gateway_events_total': self.gateway_events,
            'dispatch_events_total': self.dispatch_events,
            'sampled_at': time.time(),
        }
