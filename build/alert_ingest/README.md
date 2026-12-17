# alert_ingest — 告警接收端（路径 A）

夜莺通知渠道 webhook/callback 的 Agent 侧接收端。对应方案 FR-A01。

## 职责

接收夜莺完整告警事件（`{{ jsonMarshal $events }}` 渲染的 payload），做标准化、指纹去重、落本地 JSONL。**只接收，不诊断、不写夜莺**（诊断由后续 RCA Core 接管）。

## 模块

| 文件 | 职责 |
|---|---|
| `normalize.py` | 夜莺 AlertCurEvent（`json` tag 与 Go 字段名两种形态兼容）→ RCAEventV1，纯函数 |
| `dedup.py` | 指纹 + 5min 时间窗去重计数，级别升级触发重诊断 |
| `store.py` | JSONL 仅追加落库 |
| `handler.py` | payload 解析（数组 / 单对象 / `{events:[...]}`）→ 标准化 → 去重 → 落库，与传输解耦 |
| `server.py` | 标准库 `http.server` 接收端，零依赖 |

## 启动

```bash
python -m alert_ingest.server \
  --host 0.0.0.0 --port 5000 \
  --store /path/to/events.jsonl \
  --token <webhook-token> \
  --domain https://monitor.example.com
```

- 路由：`POST /webhook/n9e`、`POST /api/v1/alert/callback`、`GET /healthz`
- 鉴权：配置 `--token` 后请求须带 `X-Ops-Webhook-Token`（或 `?token=`）；未配置 token 时仅允许本机访问。
- `--store` 请用**可写绝对路径**；落库目录需对运行进程可写。
- `--domain` 用于生成 `source_url`（告警详情跳转）。

## 夜莺侧配置（写操作，需审批）

在通知渠道（内置 `callback` 或专用 webhook 渠道）把请求 body 设为：

```
{{ jsonMarshal $events }}
```

`Content-Type: application/json`，URL 指向本服务 `/webhook/n9e`，并在 header 配 `X-Ops-Webhook-Token`。由通知规则引用该渠道即可；这是通知分发阶段的异步旁路，不改告警触发逻辑。

## 落库字段（RCAEventV1）

一条 JSONL = 一个事件对象，关键字段：
- `fingerprint`：直接复用夜莺事件 `hash`（双端同源；缺失时本地兜底计算）
- `event_id`：`evt-YYYYMMDD-NNN`（进程内自增）
- `source`：`nightingale`；`status`：`firing`/`resolved`（由 `is_recovered` 映射）
- `severity`：夜莺 1/2/3 → `critical`/`error`/`warning`
- `first_seen`/`last_seen`：ISO8601 +08:00
- `service`/`host`/`instance`/`cluster`/`labels`/`annotations`/`signal`/`source_url`

## 测试

```bash
python tests/test_alert_ingest.py    # 17 项，全绿
```

覆盖：指纹复用/兜底、severity/status 映射、时间转换、标签/注解解析、schema 形状、窗口去重、过期、级别升级重诊断、批量落库、事件 ID 唯一、鉴权、路由。
