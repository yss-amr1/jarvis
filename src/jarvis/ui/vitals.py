"""PC vitals for the dashboard (psutil)."""
from __future__ import annotations

import time

import psutil


class VitalsSampler:
    def __init__(self) -> None:
        psutil.cpu_percent(None)
        self._net = psutil.net_io_counters()
        self._t = time.monotonic()
        self._procs: dict[int, psutil.Process] = {}

    def _top(self, n: int = 5) -> list[dict]:
        out, seen = [], {}
        cores = psutil.cpu_count() or 1
        for p in psutil.process_iter(["pid", "name", "memory_info"]):
            proc = seen[p.pid] = self._procs.get(p.pid, p)
            try:
                cpu = proc.cpu_percent(None) / cores
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            mem = p.info["memory_info"].rss if p.info["memory_info"] else 0
            if p.info["name"] not in ("System Idle Process", "Idle"):
                out.append({"name": p.info["name"], "cpu": round(cpu, 1), "mem_mb": round(mem / 1e6)})
        self._procs = seen  # forget exited processes
        return sorted(out, key=lambda x: -x["cpu"])[:n]

    def sample(self) -> dict:
        now = time.monotonic()
        net = psutil.net_io_counters()
        dt = max(0.001, now - self._t)
        up, down = (net.bytes_sent - self._net.bytes_sent) / dt, (net.bytes_recv - self._net.bytes_recv) / dt
        self._net, self._t = net, now
        vm = psutil.virtual_memory()
        disk = psutil.disk_usage("C:\\")
        bat = psutil.sensors_battery()
        return {"cpu": psutil.cpu_percent(None), "cpu_per_core": psutil.cpu_percent(None, percpu=True),
                "ram_used": vm.used, "ram_total": vm.total, "disk_used": disk.used, "disk_total": disk.total,
                "battery": bat.percent if bat else None, "plugged": bat.power_plugged if bat else True,
                "net_up_bps": max(0.0, up), "net_down_bps": max(0.0, down), "top": self._top(), "temp": None,
                "ts": time.time()}
