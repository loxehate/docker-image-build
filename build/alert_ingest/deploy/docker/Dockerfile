# alert_ingest 接收端镜像（Python 3.11）
# 接收端代码兼容到 3.6，但容器默认用 3.11-slim（受支持、安全更新持续）；
# 如需贴合极老的部署机，可改回 python:3.6-slim（已 EOL，仅应急）。
FROM python:3.11-slim

# 只拷贝接收端自身代码（6 个 py 文件，纯标准库、零外部依赖），
# 不拷贝 core/adapters/tests/cases 等 rca-platform 其余目录——接收端用不到。
# build context 为 rca-platform/（见 docker-compose.yml），故源路径是 alert_ingest/。
WORKDIR /opt
COPY alert_ingest/ /opt/alert_ingest/

# 运行用户
RUN useradd -r -s /usr/sbin/nologin aiops \
    && mkdir -p /var/lib/alert-ingest \
    && chown -R aiops:aiops /var/lib/alert-ingest /opt/alert_ingest

USER aiops

# 环境变量由 env_file / -e 注入：
#   OPS_WEBHOOK_TOKEN  必填，webhook 鉴权 token
#   N9E_DOMAIN         可选，告警详情跳转域名
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

EXPOSE 5000

# 从 /opt 以包方式启动 alert_ingest.server（包内相对 import 正常）
CMD ["python3", "-m", "alert_ingest.server", "--host", "0.0.0.0", "--port", "5000", "--store", "/var/lib/alert-ingest/events.jsonl"]
