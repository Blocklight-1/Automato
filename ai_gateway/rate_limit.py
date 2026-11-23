"""Límites de uso del proveedor: peticiones por minuto y por día.

El contador diario se guarda en disco para que reiniciar Automato no lo
ponga a cero. Los límites los fija el usuario en providers.json.
"""
from __future__ import annotations

import json
import time
from collections import deque
from datetime import date
from pathlib import Path


class RateLimiter:
    def __init__(self, state_file: Path, per_minute: int, per_day: int, clock=time.time):
        self.state_file = state_file
        self.per_minute = per_minute
        self.per_day = per_day
        self.clock = clock
        self.recent: deque[float] = deque()

    def _day(self) -> dict:
        today = date.fromtimestamp(self.clock()).isoformat()
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            if data.get("date") == today and isinstance(data.get("count"), int):
                return data
        except (OSError, ValueError):
            pass
        return {"date": today, "count": 0}

    def acquire(self) -> str | None:
        """Registra una petición. Devuelve None si se permite o el código del límite."""
        now = self.clock()
        while self.recent and now - self.recent[0] >= 60:
            self.recent.popleft()
        if len(self.recent) >= self.per_minute:
            return "minute_limit_reached"
        day = self._day()
        if day["count"] >= self.per_day:
            return "daily_limit_reached"
        day["count"] += 1
        self.recent.append(now)
        self.state_file.write_text(json.dumps(day), encoding="utf-8")
        return None

    def usage(self) -> dict:
        return {"today": self._day()["count"], "per_day": self.per_day,
                "per_minute": self.per_minute}
