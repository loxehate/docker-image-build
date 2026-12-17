"""本地事件落库（JSONL，仅追加）。

一期持久化：落本地 JSONL 文件，供后续 RCA Core 诊断节点读取。
不做数据库、不写夜莺。线程安全由调用方（server 单锁）保证。
"""
import json
import os
from typing import Any, Dict, Iterable


class JsonlEventStore:
    def __init__(self, path: str):
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)

    def append(self, event: Dict[str, Any]) -> None:
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

    def append_many(self, events: Iterable[Dict[str, Any]]) -> int:
        n = 0
        for e in events:
            self.append(e)
            n += 1
        return n

    def read_all(self):
        if not os.path.exists(self.path):
            return []
        out = []
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    out.append(json.loads(line))
        return out
