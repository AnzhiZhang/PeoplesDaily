# People's Daily

> 每日自动获取人民日报电子版

提供 PDF 存档、文章目录、摘要和图片，支持邮件、Telegram、X 发布，以及网页阅读、个人订阅和任务管理。

## 启动服务

复制 [.env.example](.env.example) 为 `.env`，填写 PostgreSQL 数据库和所需服务配置。

```bash
pip install -r requirements.txt
cp .env.example .env
```

初始化数据库，创建管理员并启动后端：

```bash
alembic upgrade head
python -m backend create-user reader@example.com --admin
python -m backend serve
```

本地开发时，在 `.env` 中设置 `CRON_ENABLED=false`，另开终端启动前端：

```bash
npm --prefix frontend ci
npm --prefix frontend run dev
```

访问 `http://localhost:5173`。前端请求会代理到 `127.0.0.1:8000`。

## 配置与任务

配置统一放在 `.env`，系统环境变量优先。摘要、图片、OSS 和发布渠道分别开启，具体配置项见示例文件。

服务默认每天北京时间 06:00 获取报纸，并通过已开启的渠道发布。设置 `CRON_ENABLED=false` 可关闭每日计划，管理页面仍可提交手动任务、查看日志和处理重试。

邮件收件人与订阅在数据库中管理。用户可通过个人页面修改账号资料和订阅；注册验证和重置密码使用 SMTP，不受日报邮件开关影响。

报纸和任务记录保存在 PostgreSQL，PDF、ZIP、生成图片及 X 授权缓存保存在 `data/`，开启 OSS 后上传报纸与图片。

## Docker 部署

通过 Compose 部署。先填写 `.env` 中的正式站点地址、数据库和各服务配置。首次部署到空数据库时，初始化数据库并创建管理员：

```bash
docker compose pull
docker compose run --rm peoplesdaily alembic upgrade head
docker compose run --rm peoplesdaily python -m backend create-user reader@example.com --admin
docker compose up -d
```

前端包含在镜像中，由后端统一提供服务。Compose 从 `.env` 注入配置，挂载 `data/`，默认监听宿主机 `127.0.0.1:8000`，可通过 `HTTP_PORT` 调整宿主机端口。

Docker Hub 镜像名为 `zhanganzhi/peoplesdaily`，也可以直接拉取并运行：

```bash
docker pull zhanganzhi/peoplesdaily
docker run -d \
  --env-file /path/to/local/.env \
  -p 127.0.0.1:8000:8000 \
  -v /path/to/local/data:/peoplesdaily/data \
  --name peoplesdaily \
  zhanganzhi/peoplesdaily
```

日常更新：

```bash
docker compose pull
docker compose up -d
```

仅当新版本包含尚未应用的数据库迁移时，才需要在启动前执行 `docker compose run --rm peoplesdaily alembic upgrade head`。数据库结构已是最新版本时无需执行，也无需重复创建管理员。

## 命令行

单次执行前先停止常驻服务。指定日期获取报纸，或同时发布到选定渠道：

```bash
python -m backend run 2026-11-10
python -m backend run 2026-11-10 --publish email telegram x
```

命令行默认不发布，文件保存在 `data/`。服务运行期间可直接通过管理页面执行任务。

本地开发、历史导入和备份恢复见 [开发文档](docs/development.md)，模块分工见 [架构说明](docs/architecture.md)，业务与数据库设计见 [设计文档](docs/2026-11-10-digital-archive-design.md)。
