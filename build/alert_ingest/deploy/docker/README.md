# alert_ingest Docker 部署（推荐）

把接收端封装为 Docker 容器，便于后续把其他进程也纳入同一套 compose 管理。

## 为什么推荐 Docker

- 目标机是 CentOS 7（systemd 219），老 systemd 不支持 `ReadWritePaths` 等新指令，且 ExecStart 必须绝对路径——systemd 方案需额外适配。
- Docker 屏蔽了 python 路径、依赖、用户权限差异；后续新增进程只需往同一个 compose 加 service，统一启停/日志/网络。

## 前置

镜像只包含 `alert_ingest/` 自身（6 个 py 文件，纯标准库、零外部依赖），不打包 rca-platform 的 core/adapters/tests/cases。本 compose 的 `context` 设为 `../../../`（即 `rca-platform/`），`dockerfile` 指定为 `alert_ingest/deploy/docker/Dockerfile`；Dockerfile 里 `COPY alert_ingest/ /opt/alert_ingest/`。在 `deploy/docker/` 目录执行 `docker-compose up -d --build` 即可构建最小镜像。

## 部署步骤（在目标机，代码已同步到某目录）

```bash
cd <代码目录>/rca-platform/alert_ingest/deploy/docker

# 1. 生成 token 并写 env 文件
cp alert-ingest.env.example alert-ingest.env
TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
sed -i "s|REPLACE_WITH_REAL_TOKEN|${TOKEN}|g" alert-ingest.env
chmod 600 alert-ingest.env
echo "生成的 token（同时填到夜莺渠道 header）：$TOKEN"

# 2. 构建并启动
docker-compose up -d --build

# 3. 验证
docker-compose ps
curl -s http://127.0.0.1:5000/healthz    # {"ok":true,...}
docker-compose logs -f alert-ingest
```

## 夜莺侧对接

把第 1 步的 TOKEN 填到夜莺导入 JSON 的 header：
```json
"X-Ops-Webhook-Token": "<TOKEN>"
```
URL：`http://<目标机IP>:5000/webhook/n9e`。

## 后续扩展多进程

在 `docker-compose.yml` 里新增 service 即可，例如：
```yaml
  some-worker:
    image: aiops/alert-ingest:latest   # 复用同一镜像
    container_name: some-worker
    restart: unless-stopped
    env_file:
      - ./alert-ingest.env
    command: ["python3", "-m", "some_module.worker"]   # 换成实际入口
    volumes:
      - alert-data:/var/lib/alert-ingest
    depends_on:
      - alert-ingest
```
共用同一个镜像/env/volume/network，统一 `docker-compose up -d` 管理。

## 运维

```bash
docker-compose restart alert-ingest
docker-compose down          # 停止（volume 保留）
docker-compose logs --tail=100 alert-ingest
# 改 env 后：
docker-compose up -d --force-recreate
```

## 注意

- 落库在 named volume `alert-data`（`/var/lib/alert-ingest`），容器重建不丢；按 1 年保留策略在宿主机侧做备份/轮转。
- 基础镜像默认 `python:3.11-slim`（受支持、安全更新持续）；接收端代码本身兼容到 3.6，若目标机极老且必须用 3.6.8，可把 Dockerfile 的 FROM 改为 `python:3.6-slim`（已 EOL，仅应急）再 build。
- 端口 5000 映射到宿主机，确保夜莺服务端能访问 `目标机IP:5000`，并用防火墙限制来源 IP。
