# alert_ingest systemd 部署

用 systemd 常驻运行告警接收端（替代手工 `python -m`）。

> **提示**：目标机若为 CentOS 7（systemd 219），建议优先用 [Docker 部署](docker/README.md)，便于后续多进程统一管理。本 systemd 方案已针对 219 适配：ExecStart 用绝对路径（默认 `/usr/bin/python3`）、去掉了 219 不支持的 `ReadWritePaths/ProtectSystem`。若 `python3` 不在 `/usr/bin`，用 `which python3` 确认后改 unit 里 ExecStart 的绝对路径。

## 环境要求

- **Python 3.6.8+**：`alert_ingest` 已兼容到 Python 3.6（不用 dataclasses / `from __future__ annotations`，事件 ID 内联生成，不依赖需要 3.11 的 RCA Core）。仅用标准库，无需 pip 安装任何依赖。
- 解释器命令为 **`python3`**（unit 通过 PATH 查找，不硬编码 `/usr/bin/python3`）；若你的 python3 在非常规目录，确认 systemd 的 PATH 能找到它，或在 unit 的 `[Service]` 加一行 `Environment=PATH=<python所在目录>:/usr/bin:/bin`。
- 前置检查（部署机上执行）：
  ```bash
  which python3            # 确认命令名与路径
  python3 --version        # 需 >= 3.6
  ```

## 部署路径约定

| 项 | 路径 |
|---|---|
| 代码 | `/opt/rca-platform/`（含 `alert_ingest/`） |
| 运行用户 | `aiops` |
| 环境文件 | `/etc/alert-ingest/alert-ingest.env`（权限 600） |
| 落库目录 | `/var/lib/alert-ingest/`（aiops 可写） |
| unit 文件 | `/etc/systemd/system/alert-ingest.service` |
| 端口 | 5000（可在 env/unit 调整） |

## 部署步骤（在接收端机器上，root 执行）

```bash
# 1. 建用户与目录
useradd -r -s /usr/sbin/nologin aiops 2>/dev/null || true
mkdir -p /etc/alert-ingest /var/lib/alert-ingest
chown aiops:aiops /var/lib/alert-ingest
chmod 700 /etc/alert-ingest

# 2. 放置代码（把仓库的 rca-platform 同步到 /opt/rca-platform）
#    例如：rsync -a rca-platform/ /opt/rca-platform/
chown -R aiops:aiops /opt/rca-platform

# 3. 生成 token 并写环境文件
TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
cat > /etc/alert-ingest/alert-ingest.env <<EOF
OPS_WEBHOOK_TOKEN=${TOKEN}
N9E_DOMAIN=https://monitor.example.com
EOF
chown root:aiops /etc/alert-ingest/alert-ingest.env
chmod 640 /etc/alert-ingest/alert-ingest.env
echo "生成的 token（同时填到夜莺渠道 header）：$TOKEN"

# 4. 安装 unit
cp alert-ingest.service /etc/systemd/system/alert-ingest.service
systemctl daemon-reload
systemctl enable --now alert-ingest

# 5. 验证
systemctl status alert-ingest
curl -s http://127.0.0.1:5000/healthz    # 应返回 {"ok":true,...}
journalctl -u alert-ingest -f
```

## 与夜莺对接

把第 3 步生成的 token 填到夜莺渠道导入 JSON 的 header：
```json
"X-Ops-Webhook-Token": "<上一步输出的 TOKEN>"
```
URL 填 `http://<接收端IP>:5000/webhook/n9e`。

## 运维常用

```bash
systemctl restart alert-ingest
systemctl stop alert-ingest
journalctl -u alert-ingest --since "10 min ago"
# 改 env 后：
systemctl restart alert-ingest
```

## 注意

- unit 用 `EnvironmentFile` 读 token，ExecStart 里用 `${OPS_WEBHOOK_TOKEN}` 展开，token 不进命令行、不进 `ps`。
- `ProtectSystem=full` + `ReadWritePaths=/var/lib/alert-ingest` 限制写范围；unit 已设 `PYTHONDONTWRITEBYTECODE=1`（Python 3.6+ 均支持），避免 Python 在只读的 /opt 下反复尝试写 pyc。未用 `PYTHONPYCACHEPREFIX`，因为那是 3.8+ 才引入的。
- 版本升级：替换 `/opt/rca-platform` 代码后 `systemctl restart alert-ingest`。
- 落库文件 `/var/lib/alert-ingest/events.jsonl` 会增长，需配 logrotate（按 1 年保留策略）。
