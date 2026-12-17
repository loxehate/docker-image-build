"""alert_ingest — Nightingale webhook 接收与事件标准化。

路径 A（通知渠道 callback/webhook）的 Agent 侧接收端：
  - normalize: 夜莺完整 AlertCurEvent -> RCAEventV1（纯函数，不联网）
  - dedup:     指纹 + 时间窗去重计数（纯函数）
  - server:    Python 标准库 http.server 接收端，落本地 JSONL

依赖：仅 Python 标准库（3.11+），与 rca-platform 其余模块风格一致。
"""
