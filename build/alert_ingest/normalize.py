"""夜莺 AlertCurEvent -> RCAEventV1 标准化（纯函数，不联网）。

输入是夜莺通知渠道 body = `{{ jsonMarshal $events }}` 渲染出的事件对象
（AlertCurEvent 的 JSON 序列化）。夜莺 Go 结构体字段首字母大写，但 json
tag 为小写下划线（见 n9e models/alert_cur_event.go），实际 payload 两种
形态都可能出现，这里做兼容映射。

RCAEventV1 契约见 ../rca/schemas/RCAEventV1.json。本模块只产出符合该
schema 的 dict，不写库、不发请求。
"""
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

CST = timezone(timedelta(hours=8))

# 夜莺 severity(1/2/3) -> RCAEventV1 severity 枚举
SEVERITY_MAP = {1: "critical", 2: "error", 3: "warning", 0: "unknown"}
# 夜莺 status: is_recovered=1 -> resolved；其余 firing
SOURCE = "nightingale"


def _get(event: Dict[str, Any], *keys: str, default=None):
    """按多个候选键取值（兼容 Go 字段名与 json tag）。"""
    for k in keys:
        if k in event and event[k] is not None:
            return event[k]
    return default


def _iso(ts: Any) -> Optional[str]:
    """Unix 秒（int/str）或 ISO 字符串 -> ISO8601(+08:00)。无法解析返回 None。"""
    if ts is None or ts == "" or ts == 0 or ts == "0":
        return None
    if isinstance(ts, (int, float)):
        try:
            return datetime.fromtimestamp(float(ts), CST).isoformat(timespec="seconds")
        except (ValueError, OSError, OverflowError):
            return None
    if isinstance(ts, str):
        s = ts.strip()
        if s.isdigit():
            return _iso(int(s))
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=CST)
            return dt.astimezone(CST).isoformat(timespec="seconds")
        except ValueError:
            return None
    return None


def _tags_to_map(tags: Any) -> Dict[str, str]:
    """夜莺 tags：['k=v', ...] 或 TagsJSON，或已解析的 dict -> dict。"""
    out: Dict[str, str] = {}
    if isinstance(tags, dict):
        for k, v in tags.items():
            out[str(k)] = str(v)
        return out
    if isinstance(tags, (list, tuple)):
        for item in tags:
            if not isinstance(item, str):
                continue
            if "=" in item:
                k, _, v = item.partition("=")
                out[k] = v
    return out


def _annotations(event: Dict[str, Any]) -> Dict[str, str]:
    ann = _get(event, "AnnotationsJSON", "annotationsJSON", "annotations", default={})
    if isinstance(ann, str):
        import json
        try:
            ann = json.loads(ann)
        except (ValueError, TypeError):
            ann = {}
    if not isinstance(ann, dict):
        return {}
    return {str(k): str(v) for k, v in ann.items()}


def fingerprint_of(event: Dict[str, Any]) -> str:
    """直接复用夜莺事件 hash 作为统一指纹；缺失时按规则+标签兜底计算。

    夜莺 hash = MD5(ruleId + labels + datasourceId + severity + query)，
    是双端同源的稳定标识。只有在 payload 缺 hash 时才本地兜底，避免
    Agent 自行重算导致与夜莺侧不一致。
    """
    import hashlib
    h = _get(event, "hash", "Hash", default=None)
    if h:
        return str(h)
    parts = [
        str(_get(event, "rule_id", "RuleId", default="")),
        ",".join(f"{k}={v}" for k, v in
                 sorted(_tags_to_map(_get(event, "tags", "TagsJSON", "Tags", default=[])).items())),
        str(_get(event, "datasource_id", "DatasourceId", default="")),
        str(_get(event, "severity", "Severity", default="")),
        str(_get(event, "prom_ql", "PromQl", default="")),
    ]
    return hashlib.md5("_".join(parts).encode("utf-8")).hexdigest()


def source_url_of(event: Dict[str, Any], domain: str = "") -> Optional[str]:
    """构造夜莺告警详情链接。事件自带 source_url 优先，其次用 domain+id。"""
    own = _get(event, "source_url", default=None)
    if own:
        return str(own)
    eid = _get(event, "id", "Id", default=0)
    try:
        eid = int(eid)
    except (ValueError, TypeError):
        eid = 0
    if domain and eid > 0:
        return f"{domain.rstrip('/')}/share/alert-his-events/{eid}"
    return None


def normalize_event(event: Dict[str, Any], *, event_id: str,
                    domain: str = "") -> Dict[str, Any]:
    """把一条夜莺完整事件转成符合 RCAEventV1 的 dict。

    event_id 由调用方（落库层）按 evt-YYYYMMDD-NNN 规则分配，保证唯一。
    """
    if not isinstance(event, dict):
        raise TypeError("event must be a dict")

    tags = _tags_to_map(_get(event, "tags", "TagsJSON", "Tags", default=[]))
    ann = _annotations(event)
    sev_raw = _get(event, "severity", "Severity", default=0)
    try:
        sev_raw = int(sev_raw)
    except (ValueError, TypeError):
        sev_raw = 0

    first = _get(event, "first_trigger_time", "FirstTriggerTime",
                 "trigger_time", "TriggerTime", default=None)
    last = _get(event, "last_eval_time", "LastEvalTime",
                "trigger_time", "TriggerTime", default=None)
    recovered = _get(event, "is_recovered", "IsRecovered", default=False)
    if isinstance(recovered, str):
        recovered = recovered.lower() in ("1", "true", "yes")

    rule_name = _get(event, "rule_name", "RuleName", default="") or ""

    return {
        "event_id": event_id,
        "fingerprint": fingerprint_of(event),
        "source": SOURCE,
        "status": "resolved" if recovered else "firing",
        "severity": SEVERITY_MAP.get(sev_raw, "unknown"),
        "first_seen": _iso(first),
        "last_seen": _iso(last),
        "environment": _get(event, "cluster", "Cluster", default=None) or None,
        "service": tags.get("service") or tags.get("rulename") or rule_name or None,
        "cluster": _get(event, "cluster", "Cluster", default=None) or None,
        "namespace": None,
        "instance": tags.get("instance") or tags.get("address") or None,
        "host": _get(event, "target_ident", "TargetIdent", default=None) or tags.get("ident") or None,
        "pod": None,
        "container": tags.get("container") or None,
        "signal": {
            "name": rule_name or tags.get("__name__", ""),
            "value": _get(event, "trigger_value", "TriggerValue", default=None),
            "threshold": None,
            "unit": None,
        },
        "labels": tags,
        "annotations": ann,
        "source_url": source_url_of(event, domain),
    }


def normalize_batch(events: List[Dict[str, Any]], *, id_factory,
                    domain: str = "") -> List[Dict[str, Any]]:
    """批量转换；id_factory() 每调用一次返回一个新的事件 ID。"""
    return [normalize_event(e, event_id=id_factory(), domain=domain) for e in events]
