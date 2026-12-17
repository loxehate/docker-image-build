# alert_ingest 接收端镜像（Python 3.11）
# 接收端代码兼容到 3.6，但容器默认用 3.11-slim（受支持、安全更新持续）；
# 如需贴合极老的部署机，可改回 python:3.6-slim（已 EOL，仅应急）。
FROM python:3.11-slim

# 代码放到 /opt/rca-platform（与 systemd 部署路径一致，便于复用配置）
WORKDIR /opt/rca-platform
COPY rca-platform/ /opt/rca-platform/

# 运行用户
RUN useradd -r -s /usr/sbin/nologin aiops \
    && mkdir -p /var/lib/alert-ingest \
    && chown -R aiops:aiops /var/lib/alert-ingest /opt/rca-platform

USER aiops

# 环境变量由 env_file / -e 注入：
#   OPS_WEBHOOK_TOKEN  必填，webhook 鉴权 token
#   N9E_DOMAIN         可选，告警详情跳转域名
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

EXPOSE 5000

# 无 CMD：由 compose/entrypoint 决定运行哪个进程，便于以后扩展多进程
CMD ["python3", "-m", "alert_ingest.server", "--host", "0.0.0.0", "--port", "5000", "--store", "/var/lib/alert-ingest/events.jsonl"]
