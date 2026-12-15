"""Conservative Linux admission gate for bounded engineering work.

This is a scheduling policy, not a new queue. Unknown telemetry defers work.
"""
import math
import shutil
import time
from pathlib import Path


def linux_sample():
    fields = Path('/proc/stat').read_text().splitlines()[0].split()
    if fields[0] != 'cpu' or len(fields) < 9:
        raise ValueError('CPU telemetry unavailable')
    ticks = [int(x) for x in fields[1:9]]  # exclude guest counters already included in user
    memory = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        key, value = line.split(':', 1)
        if key in ('MemTotal', 'MemAvailable'):
            memory[key] = int(value.split()[0]) * 1024
    return (sum(ticks), ticks[3], memory['MemTotal'], memory['MemAvailable'],
            shutil.disk_usage('/var/lib/bean').free)


class EngineeringAdmission:
    """Require two spaced, healthy CPU intervals plus current RAM/disk headroom."""
    def __init__(self, sample=linux_sample, clock=time.monotonic):
        self.sample = sample
        self.clock = clock
        self.baseline = None
        self.healthy = 0
        self.cpu = None

    def check(self):
        def report(reason, allowed=False):
            return {'allowed': allowed, 'reason': reason,
                    'cpu_percent': self.cpu, 'healthy_intervals': self.healthy}
        try:
            total, idle, memory, available, disk = self.sample()
            now = self.clock()
            if (not all(type(x) in (int, float) and math.isfinite(x) and x >= 0
                        for x in (total, idle, memory, available, disk, now))
                    or not memory or idle > total or available > memory):
                raise ValueError('Invalid telemetry')
        except (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError):
            self.baseline = None
            self.healthy = 0
            self.cpu = None
            return report('telemetry_unavailable')
        if available < max(2 * 1024**3, memory * .25) or disk < 5 * 1024**3:
            self.baseline = (now, total, idle)
            self.healthy = 0
            self.cpu = None
            return report('insufficient_memory_or_disk_headroom')
        if self.baseline is None:
            self.baseline = (now, total, idle)
            return report('sampling')
        old_time, old_total, old_idle = self.baseline
        elapsed = now - old_time
        if elapsed < 0 or elapsed > 60:
            self.baseline = (now, total, idle)
            self.healthy = 0
            self.cpu = None
            return report('stale_cpu_sample')
        if elapsed >= 10:
            dt, di = total - old_total, idle - old_idle
            self.baseline = (now, total, idle)
            if dt <= 0 or not 0 <= di <= dt:
                self.healthy = 0
                self.cpu = None
                return report('invalid_cpu_sample')
            self.cpu = 100 * (dt - di) / dt
            self.healthy = min(2, self.healthy + 1) if self.cpu <= 70 else 0
        if self.healthy < 2:
            return report('cpu_busy' if self.cpu is not None and self.cpu > 70 else 'sampling')
        return report('headroom_available', True)
