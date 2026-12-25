# 开发与部署

项目结构见 [架构说明](architecture.md)，业务和数据库字段见 [设计文档](2026-11-10-digital-archive-design.md)。

## 本地开发

使用 Python 3.12 或更新版本，前端构建环境参考 Dockerfile 中的 Node.js 22。

```bash
pip install -r requirements.txt
cp .env.example .env
```

填写数据库与所需服务配置。本地开发使用以下站点和调度设置：

```dotenv
SITE_ORIGIN=http://localhost:5173
CRON_ENABLED=false
```

初始化数据库，创建管理员并启动后端：

```bash
alembic upgrade head
python -m backend create-user reader@example.com --admin
python -m backend serve
```

管理员命令会交互式询问密码。另开终端启动前端：

```bash
npm --prefix frontend ci
npm --prefix frontend run dev
```

访问 `http://localhost:5173`。Vite 将 API 请求代理到 `127.0.0.1:8000`，`SITE_ORIGIN` 需与浏览器实际访问的协议、域名和端口一致。

## 配置与账号

后端、数据库迁移和 CLI 自动加载根目录 `.env`，系统环境变量优先。配置项按功能分组，完整列表见 [配置示例](../.env.example)。修改配置后重启服务；Compose 通过 `env_file` 注入配置。

`DATABASE_URL` 使用 PostgreSQL 连接地址，支持普通 URL 和带 psycopg 驱动名的 URL。使用 Neon 时，普通请求保留池化连接，数据库迁移、备份和执行器会话锁自动使用直连。

摘要、图片和渠道开关在配置加载时校验依赖：图片生成需要摘要，Telegram 和 X 需要图片生成。公开文件地址使用 `OSS_PRETTY_ENDPOINT`。

注册验证、重置密码和修改邮箱需要 SMTP，`EMAIL_ENABLED` 只控制日报邮件。用户验证邮箱后可开启订阅；CLI 创建账号视为管理员已核验邮箱。现有收件人通过历史导入创建账号和订阅，不保存在环境变量中。

注册、登录、申请重置密码邮件和重发验证邮件接入 Turnstile。填写 `TURNSTILE_SITE_KEY` 和 `TURNSTILE_SECRET_KEY` 后启用，在 Cloudflare 控制台选择 Managed 模式并添加站点域名，与 `SITE_ORIGIN` 一致。后端校验 token、域名和操作类型；验证失败或服务不可用时拒绝请求。两项留空时不启用，适合本地开发；正式部署应填写真实密钥，Secret Key 仅在后端使用。

## 任务与发布

执行器随服务启动，`CRON_ENABLED` 仅控制每日北京时间 06:00 的自动任务。关闭每日计划后，手动任务和失败重试仍会处理。调度允许迟到 15 分钟，并合并积压触发。

服务运行时，通过任务管理页面提交任务、查看步骤日志、取消或重试。手动任务默认不发布，可选择生成内容和发布渠道；覆盖、重新生成或重新发布需要明确确认。发送结果不明时，先核对平台实际结果，再更新发布进度。

手动任务可选择摘要、图片和 OSS 上传，抓取报纸始终执行。管理页面默认只选择已启用的 OSS 上传，不生成摘要或图片，也不发布。生成图片需同时选择摘要；重新生成的内容必须包含在所选步骤中。

`POST /api/admin/runs` 的 `steps` 控制后续步骤：`["oss"]` 仅抓取并归档，`[]` 仅抓取，不传或传 `null` 时沿用全局配置。`publish` 独立选择发布渠道，默认 `[]`。例如补抓：

```json
{"date": "2023-01-01", "steps": ["oss"], "publish": []}
```

校验模式不允许选择生成、上传或发布；任务重试保留步骤选择。按日期顺序补抓时，等当前日期完成后再提交下一日，失败先处理当前任务。

CLI 单次执行前需停止常驻服务，避免同时运行两个执行器：

```bash
python -m backend run 2026-11-10
python -m backend run 2023-01-01 --steps oss
python -m backend run 2026-11-10 --publish email telegram x
python -m backend run 2026-11-10 --replace --confirm
```

运行时使用一个服务实例和一个 Uvicorn worker。不同日期串行，同一期内的独立步骤并行，执行和发布进度保存在数据库中。

`LOCAL_RETENTION_DAYS=0` 表示不清理本地文件。启用清理后，只删除已远端存档且没有活动任务日期的可重建 PDF、ZIP 和图片缓存；X 授权缓存仍需持久化保存。

## Docker 部署

配置正式 HTTPS 站点地址、数据库和外部服务，并完成历史数据导入后启动：

```bash
docker compose build
docker compose run --rm peoplesdaily alembic upgrade head
docker compose run --rm peoplesdaily python -m backend create-user reader@example.com --admin
docker compose up -d
```

前端构建进镜像，由 FastAPI 提供页面与 API，运行时不需要 Node.js。Compose 挂载 `data/`，监听宿主机 `127.0.0.1:${HTTP_PORT}`，端口默认 8000，可在 `.env` 中修改 `HTTP_PORT`，修改后执行 `docker compose up -d`。容器内部保持 8000，通过 HTTPS 反向代理对外提供服务。生产环境保持 `CRON_ENABLED=true`。

反向代理部署时，在 `FORWARDED_ALLOW_IPS` 中填写可信代理 IP，确保访问日志记录正确的客户端地址。本地配置、数据、备份和依赖缓存排除在镜像构建上下文外。

## 历史数据导入

历史存档、现有收件人账号及订阅通过现场编写的一次性脚本和手工操作导入。**导入前先下载服务器上 2026-11-09 起的 data.json、status.json，以及尚未上传的图片。**

读取实际 OSS 文件、服务器数据及历史 Release 资料，核对日期、文件引用、发布进度和订阅状态。没有摘要或图片的历史期刊不创建对应记录，也不补造执行记录。账号通知单独执行，原始资料在验收前保留。

切换前停止旧服务，补齐最后增量，并核对历史 CDN 缓存。具体导入范围与待核对日期见设计文档。

正式站点和收件人账号、订阅核验完成后，单独发送变更通知，说明原邮件订阅继续保留，并附每人独立的一次性设置密码链接。复用现有重置密码流程，发送时生成链接并记录发送结果；链接失效后，收件人可通过“忘记密码”重新申请。

## 数据库备份与恢复

备份按需手动执行，不包含定时备份。运行环境需要安装与服务器版本匹配的 PostgreSQL 客户端。

```bash
python -m backend backup backups/peoplesdaily.dump
```

备份包含 public schema 的结构和数据，文件权限为 `0600`；OSS 文件、`.env` 和 X 授权缓存另行保留。恢复前停止服务，将 `DATABASE_URL` 指向独立空数据库：

```bash
python -m backend restore backups/peoplesdaily.dump --confirm
```

恢复会拒绝非空数据库，并在单个事务中执行。完成后核对迁移版本、账号、存档文件引用和发布进度，再启动服务。

## 验证

```bash
python -B -m unittest discover -s tests
npm --prefix frontend run build
```

后端测试使用临时数据库和模拟渠道，隔离实际配置，不发送真实内容。部署验收还需核对实际 OSS/CDN、邮件、Telegram/X 和历史导入数据。
