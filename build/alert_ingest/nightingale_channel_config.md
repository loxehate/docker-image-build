# 夜莺侧新建 webhook 渠道 — 完整配置（指向 alert_ingest 接收端）

> 目标：新建一条通知渠道，把完整告警事件以 JSON POST 到 `alert_ingest` 接收端。
> 依据：夜莺 v9.1.1 源码 `models/notify_channel.go`、`center/router/router_notify_channel.go`、
> `center/router/router.go`、`alert/sender/provider/http_common.go`、`notify-channel-copilot` skill（均已实测/核对）。
> 这是**写操作**，请在夜莺 UI 或经授权的 HTTP API 上操作；本文件只给配置，不代为执行。

---

## 0. 关键结论（先看）

- **入口换代**：旧版「老版本通知设置」（`/help/notification-settings`，源码权限点 `老版本通知设置 - 查看`）已废弃（deprecated）；v9 现行入口是 **通知 → 通知媒介**（`/notification-channels`），配套「通知规则」「消息模板」「事件管道」。本文件两种方式都基于**新入口体系**：UI 用「通知 → 通知媒介」，API 用 `/notify-channel-configs`。
- 渠道类型（Ident）**创建后不可改**，一次选对。
- 用 `request_type=http` + 自定义 ident（如 `aiops-alert-ingest`）即可，夜莺 `Registry.Resolve()` 会按 `request_type=http` 回退到 `callback` provider，**body 用 `{{ jsonMarshal $events }}` 输出完整事件数组**——这是内置 callback 渠道 id=1 已验证的写法。
- body 是 `html/template` 渲染的**字符串**，必须用 `jsonMarshal` 输出对象，不能直接拼 `{...}` 字面量（会被转义/语法冲突）。
- 这条渠道是通知分发阶段的**异步旁路**，不影响告警原有群通知。

> 源码/权限点佐证（实时 `list_operations` + `router.go`）：
> - 新入口权限：`/notification-channels` 及 `/notification-channels/{add,put,del}`、`/notification-rules`、`/notification-templates`、`/event-pipelines`
> - 旧入口权限：`/help/notification-settings`（老版本通知设置 - 查看）、`/help/notification-tpls`（老版本消息模板 - 查看）
> - 新路由：`POST/GET/PUT/DELETE /api/n9e/notify-channel-configs[...]`（源码 `router.go:780-796`）
> - 旧路由：`GET/PUT /api/n9e/notify-channel`、`/notify-config`、`/notify-script`（用 `perm("/help/notification-settings")`）

---

## 1. 参数总表（先定这几个值）

| 项 | 值 | 说明 |
|---|---|---|
| 渠道名称 Name | `AI告警分析-Webhook` | 唯一，不能与已有渠道重名 |
| 媒介类型 Ident | `aiops-alert-ingest` | 自定义；也可直接用内置 `callback` |
| RequestType | `http` | 必须 |
| URL | `http://<接收端IP>:5000/webhook/n9e` | 指向 alert_ingest 服务 |
| Method | `POST` | |
| Header | `Content-Type: application/json`<br>`X-Ops-Webhook-Token: <你设的token>` | token 与接收端 `--token` 一致 |
| Body | 见第 2 节 | 完整事件 JSON |
| Enable | true | |

> 接收端启动示例：
> `python -m alert_ingest.server --host 0.0.0.0 --port 5000 --store /可写路径/events.jsonl --token <你设的token>`
> token 用强随机串；URL 里的接收端 IP 要能被夜莺服务端（center/alert）访问到。

---

## 2. body 模板（HTTP 请求体）

### 2.1 最小版（只要完整事件，推荐起步）

```
{{ jsonMarshal $events }}
```

渲染结果是一个 JSON 数组：`[{完整 AlertCurEvent}, ...]`。接收端 `handler.py` 已兼容数组/单对象/`{events:[...]}` 三种形态。

### 2.2 完整版（事件 + 接收人 + 元信息，便于后续诊断关联）

```
{
  "events": {{ jsonMarshal $events }},
  "sendtos": {{ jsonMarshal $sendtos }},
  "notify_rule_id": {{ $event.NotifyRuleId }},
  "notify_rule_name": {{ jsonMarshal $event.NotifyRuleName }}
}
```

> 说明：默认 callback 模板只输出 `$events`，不含接收人。完整版把 `$sendtos` 也带上，便于后续把"通知给了谁"纳入证据链。`$event.NotifyRuleId`/`NotifyRuleName` 若为空或字段不存在，Go 模板会渲染成 0/空串，不影响使用；如担心字段差异，可只用 2.1 最小版。

---

## 3. 方式 A：UI 创建（新入口，推荐）

路径（v9 现行入口，非废弃的「老版本通知设置」）：**通知 → 通知媒介 → 新增**

逐项填写：
1. **媒介名称**：`AI告警分析-Webhook`
2. **媒介类型**：选择 `Callback`（通用 HTTP 回调）或自定义输入 `aiops-alert-ingest`
   - 若下拉只能选内置类型，选 `Callback`；自定义 ident 只能通过 API（见方式 B）。选 `Callback` 完全够用。
3. **启用**：开
4. **请求配置**：
   - 请求地址：`http://<接收端IP>:5000/webhook/n9e`
   - 请求方法：`POST`
   - 请求头：
     - `Content-Type = application/json`
     - `X-Ops-Webhook-Token = <你设的token>`
   - 请求体：粘贴第 2.1 节最小版 `{{ jsonMarshal $events }}`
   - 超时：`10000`（毫秒，默认 10s）
   - 重试次数：`3`，重试间隔：`100`
5. 保存。

然后在**通知 → 通知规则**里勾选这条渠道（对需要接入告警分析的规则/业务组）。

---

## 4. 方式 B：HTTP API 创建（批量/CI，需授权）

接口（源码 `router.go:780`，实测路由）：
- 创建：`POST /api/n9e/notify-channel-configs`
- 更新：`PUT /api/n9e/notify-channel-config/:id`
- 单查：`GET /api/n9e/notify-channel-config/:id`
- 列表：`GET /api/n9e/notify-channel-configs`
- 测试发送：`POST /api/n9e/notify-channel-config/test`

鉴权：`X-User-Token: <你的 n9e token>`（需要 `/notification-channels/add` 权限）。

**body 是数组**（源码 `notifyChannelsAdd` 绑定 `[]*NotifyChannelConfig`）。可直接用 curl：

```bash
curl -X POST 'http://<n9e-host>:17000/api/n9e/notify-channel-configs' \
  -H 'X-User-Token: <你的 n9e token>' \
  -H 'Content-Type: application/json' \
  -d '[
    {
      "name": "AI告警分析-Webhook",
      "ident": "aiops-alert-ingest",
      "description": "夜莺告警事件推送到 rca-platform alert_ingest 接收端",
      "enable": true,
      "request_type": "http",
      "param_config": {
        "user_info": {"contact_key": ""},
        "custom": {"params": []}
      },
      "request_config": {
        "http_request_config": {
          "url": "http://<接收端IP>:5000/webhook/n9e",
          "method": "POST",
          "headers": {
            "Content-Type": "application/json",
            "X-Ops-Webhook-Token": "<你设的token>"
          },
          "timeout": 10000,
          "concurrency": 5,
          "retry_times": 3,
          "retry_interval": 100,
          "proxy": "",
          "tls": {"enable": false, "skip_verify": false, "cert_file": "", "key_file": "", "ca_file": ""},
          "request": {
            "parameters": {},
            "form": "",
            "body": "{{ jsonMarshal $events }}"
          }
        }
      },
      "weight": 0
    }
  ]'
```

返回：新渠道 id 数组（`ginx.NewRender(c).Data(ids, nil)`）。

> 用内置 `callback` 类型而非自定义 ident：把上面 `"ident": "aiops-alert-ingest"` 改成 `"ident": "callback"` 即可。二者都走 `CallbackProvider`，body 模板相同。

---

## 5. 验证（三步，确认真的通）

1. **接收端先起**：`python -m alert_ingest.server ...`，确认 `GET /healthz` 返回 `{"ok":true}`。
2. **测试发送**：在「通知媒介」页点测试，或调 API `POST /api/n9e/notify-channel-config/test`，后端会真的发一条 mock 事件到接收端；接收端日志/落库应新增一行（`hash` 为 mock 值或测试事件 id）。
   - 若失败：查 `notification_record` 表 `WHERE channel='aiops-alert-ingest'` 的 `status/error_message`；再 `grep 'send_http: failed' n9e-center.log` 看 url + body + error。
3. **真实告警冒烟**：触发一条已知告警（`test-fire` 某规则，或等一次真实告警），确认接收端落库新增、字段完整（`fingerprint/severity/source_url` 非空）。

常见问题：
- 保存自定义 ident 报 `unsupported channel` → `request_type` 必须是 `http`（本配置已满足）。
- 测试能发但真实告警不发 → 通知规则没勾选此渠道，或该规则 `notify_rule_ids` 未包含；检查通知规则配置。
- 接收端 401 → header token 与接收端 `--token` 不一致。
- 接收端 500 → 看接收端报错；若 `Permission denied` 是 `--store` 路径不可写，换可写绝对路径。

---

## 6. 下一步（接入通知规则）

渠道建好后，还需让目标告警走这条渠道——二选一：
- **通知规则**：在「通知 → 通知规则」里勾选该渠道（走 `notify_rule_ids`）。
- **告警规则 callbacks**：直接在告警规则的 `callbacks` 字段填接收 URL（body 由该渠道模板渲染；建议统一用通知规则方式）。

当前现网已有 webhook 渠道 id=21「AI智能分析」指向 `192.168.1.72:5000/webhook/n9e`，但 body 只拼了 5 个字段。新建本渠道后，可逐步把流量从 id=21 切过来，或先并行观察。
