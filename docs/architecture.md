# 项目架构

项目由 Python 后端和 React 前端组成。后端提供公开存档、账号与订阅、任务管理及统计接口，并负责每日报纸的抓取、内容生成和渠道发布。前端开发时通过 Vite 代理访问 API，部署时构建为静态资源，由 FastAPI 提供页面与接口。

## 目录与职责

```text
backend/
  __main__.py         统一 CLI 入口
  app.py              应用创建、生命周期、中间件和静态资源
  config.py           环境配置的加载与校验
  logging.py          项目日志
  exceptions.py       业务异常
  api/                公开存档、账号和管理接口，以及鉴权依赖
  db/                 数据库连接、ORM 模型和共享持久化操作
  services/           报纸抓取、摘要、图片、账号安全和统计
    images/           图片摘要生成与校验、图片渲染
  channels/           Email、Telegram、X 发布及进度管理
  storage/            OSS、本地文件约定、数据库备份与恢复
  tasks/              计划调度、任务执行、重试和恢复
frontend/             React、TypeScript、Vite、Ant Design
migrations/           Alembic 数据库迁移
tests/                按后端模块组织的测试
docs/                 设计、架构和开发文档
```

`api` 负责请求校验、鉴权、轻量查询和业务调用。`services` 实现内容处理与业务能力，`db` 提供模型和共享持久化操作；抓取与外部服务请求由业务、渠道和存储模块处理。`tasks` 组织这些能力的执行顺序，Web 接口与 CLI 共用同一套任务流程。

图片生成分为两部分：`services/images/digest.py` 根据已有摘要生成图片文案，并校验条目和原文依据；`services/images/render.py` 负责头版 PDF 渲染和摘要图片排版。

## 任务执行

服务启动时创建执行器。APScheduler 按北京时间每日 06:00 创建任务，`CRON_ENABLED` 控制是否启用每日计划。管理页面可提交手动任务，CLI 通过 `python -m backend run` 单次执行。

执行器按日期串行处理任务，同一期内部按依赖并行：

1. 抓取或恢复报纸，准备 PDF、ZIP、版面和文章数据。
2. 生成摘要，再根据摘要生成图片；PDF、ZIP 的 OSS 上传独立进行。
3. 邮件等待文件上传步骤结束；Telegram、X 等待图片生成步骤结束。上游失败时仍可尝试投递，图片不可用时使用文字；图片上传则要求图片生成成功。
4. 步骤执行情况写入 `runs`、`run_steps`，渠道发布进度写入 `publications`，供重试和重启后恢复。

各分支分别记录结果，已完成的成果可复用。渠道发送结果不明时保留核对状态，避免自动重复发送。校验、补抓、重新生成和重新发布由任务参数控制。

## 数据与文件

PostgreSQL 保存报纸、版面、文章、摘要、图片文案、文件信息、发布进度、账号与访问记录。`IssueData` 是运行时的内容模型，`DailyIssue` 组织一期报纸及其本地工作路径。

本地 `data/` 保存 PDF、ZIP 和生成图片等处理文件，以及 X 授权缓存。OSS 保存上传的报纸与图片；公开文件通过配置的访问域名提供，ZIP 保持私有。渠道发布使用本地文件。

登录会话和邮箱验证等一次性 token 只在数据库中保存摘要。收件人与订阅来自用户表，服务配置统一从 `.env` 和环境变量加载，环境变量优先；费用估算单价在代码中维护。

数据库结构见 [设计文档](2026-11-10-digital-archive-design.md)，启动、部署和备份操作见 [开发文档](development.md)。
