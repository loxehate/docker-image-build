"""Webhook 处理主逻辑：解析夜莺 payload -> 标准化 -> 去重 -> 落库。

与 HTTP 传输解耦，便于单元测试（无需起 server）。
兼容 Python 3.6：不使用 dataclasses 与 from __future__ annotations；
事件 ID 生成内联，不依赖 RCA Core（其基线为 3.11 且使用 dataclass）。
"""
import threading
import time
from typing import Any, Dict, List

from . import normalize
from .dedup import FingerprintDedup
from .store import JsonlEventStore


def _make_event_id(date8, seq, seq_width=3):
    """按 evt-YYYYMMDD-NNN 生成事件 ID（内联自 core.models，避免 3.11 依赖）。"""
    return "evt-{0}-{1:0{2}d}".format(date8, int(seq), seq_width)


class WebhookHandler:
    def __init__(self, store: JsonlEventStore, *,
                 dedup_window: int = 300, domain: str = ""):
        self.store = store
        self.dedup = FingerprintDedup(window_seconds=dedup_window)
        self.domain = domain
        self._lock = threading.Lock()
        self._seq = 0
        self._day = ""

    def _next_event_id(self) -> str:
        """按 evt-YYYYMMDD-NNN 分配，进程内自增。跨进程/重启唯一性一期不保证。"""
        day = time.strftime("%Y%m%d", time.localtime())
        if day != self._day:
            self._day = day
            self._seq = 0
        self._seq += 1
        return _make_event_id(day, self._seq)

    def handle_payload(self, payload: Any) -> dict:
        """处理夜莺 webhook payload。

        夜莺 jsonMarshal $events 产出的是事件数组；这里兼容单对象、数组、
        以及 {'events': [...]} 包装三种形态。
        """
        if isinstance(payload, dict) and "events" in payload and isinstance(payload["events"], list):
            events = payload["events"]
        elif isinstance(payload, list):
            events = payload
        elif isinstance(payload, dict):
            events = [payload]
        else:
            return {"ok": False, "error": "unsupported payload type",
                    "received": 0, "stored": 0, "duplicates": 0}

        stored = 0
        duplicates = 0
        rediagnose: List[str] = []
        normalized_events: List[Dict[str, Any]] = []

        with self._lock:
            for raw in events:
                if not isinstance(raw, dict):
                    continue
                fp = normalize.fingerprint_of(raw)
                sev = normalize.SEVERITY_MAP.get(
                    _to_int(raw.get("severity", raw.get("Severity", 0))), "unknown")
                verdict = self.dedup.check(fp, severity=sev)
                if verdict["duplicate"] and not verdict["should_rediagnose"]:
                    duplicates += 1
                    continue
                if verdict["should_rediagnose"]:
                    rediagnose.append(fp)
                ev = normalize.normalize_event(
                    raw, event_id=self._next_event_id(), domain=self.domain)
                normalized_events.append(ev)
            stored = self.store.append_many(normalized_events)

        return {
            "ok": True,
            "received": len(events),
            "stored": stored,
            "duplicates": duplicates,
            "rediagnose": rediagnose,
        }


def _to_int(v) -> int:
    try:
        return int(v)
    except (ValueError, TypeError):
        return 0
