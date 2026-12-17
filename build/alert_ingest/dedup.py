"""指纹 + 时间窗去重计数（纯函数，无状态副作用）。

对应需求 FR-A01「同一告警指纹在静默窗口内只计一次」、FR-A09「重复诊断抑制」。
夜莺侧已做指纹去重；这里做 Agent 侧的第二层幂等，防止 webhook 重投 /
轮询与 webhook 双通道导致的重复落库。窗口内重复只累加 count，不新增事件。

兼容 Python 3.6：不使用 dataclasses（3.7+）与 from __future__ annotations。
"""
import time
from typing import Dict, Optional


class DedupRecord(object):
    """去重记录（普通类，替代 dataclass 以兼容 Python 3.6）。"""

    def __init__(self, fingerprint, first_seen, last_seen, count=1,
                 last_severity=None, last_severity_rank=99):
        self.fingerprint = fingerprint
        self.first_seen = first_seen
        self.last_seen = last_seen
        self.count = count
        self.last_severity = last_severity
        # 级别升级（severity 数值变小）时允许重新诊断，见 should_rediagnose
        self.last_severity_rank = last_severity_rank


#  severity 枚举 -> 升级判定用的 rank（越小越严重）
_SEV_RANK = {"critical": 1, "error": 2, "warning": 3, "info": 4, "unknown": 5}


class FingerprintDedup(object):
    """内存指纹去重器（进程内，重启丢失可接受，一期实现）。"""

    def __init__(self, window_seconds=300):
        self.window_seconds = window_seconds
        self._records = {}  # type: Dict[str, DedupRecord]

    def check(self, fingerprint, severity=None, now=None):
        """检查一条指纹是否应作为新事件落库。

        返回 {is_new, duplicate, should_rediagnose, record}：
          - is_new: 窗口内首次出现（或窗口已过期）-> True
          - duplicate: 命中未过期窗口 -> True（仅计数累加）
          - should_rediagnose: 级别升级导致需要重新诊断
        """
        if now is None:
            now = time.time()
        rec = self._records.get(fingerprint)
        rank = _SEV_RANK.get(severity or "", 99)

        if rec is None or (now - rec.first_seen) > self.window_seconds:
            # 窗口外：视为新事件；旧记录被替换
            new = DedupRecord(
                fingerprint=fingerprint,
                first_seen=now,
                last_seen=now,
                count=1,
                last_severity=severity,
                last_severity_rank=rank,
            )
            self._records[fingerprint] = new
            return {"is_new": True, "duplicate": False,
                    "should_rediagnose": False, "record": new}

        # 窗口内重复：计数累加；级别升级用于重诊断判定
        rec.last_seen = now
        upgraded = rank < rec.last_severity_rank
        rec.count += 1
        if upgraded:
            rec.last_severity = severity
            rec.last_severity_rank = rank
        return {"is_new": False, "duplicate": True,
                "should_rediagnose": upgraded, "record": rec}

    def prune(self, now=None, max_age_seconds=None):
        """清理过期记录；max_age_seconds 默认取窗口的 4 倍，防止无限增长。"""
        if now is None:
            now = time.time()
        age = max_age_seconds or self.window_seconds * 4
        expired = [fp for fp, r in self._records.items() if now - r.last_seen > age]
        for fp in expired:
            self._records.pop(fp, None)
        return len(expired)

    def size(self):
        return len(self._records)
