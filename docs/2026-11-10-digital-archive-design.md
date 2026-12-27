# 人民日报数字存档系统设计

更新：2026-11-10 · 状态：开发与验收

代码组织见 [代码架构](architecture.md)，运行入口统一为 `python -m backend`。

## 1. 目标与范围

提供每日报纸抓取、PDF 合并、摘要、图片生成、渠道发布、公开阅读和管理后台，统一实现调度、订阅、访问统计及费用分析。

- **Neon PostgreSQL** 保存业务数据及运行状态。
- **OSS** 保存 PDF、ZIP 和生成的 PNG；本地文件作为处理与发布缓存。
- **Cloudflare** 使用固定文件地址和缓存。
- 单实例 Docker，管理员和普通用户两类身份。
- 全局配置统一使用 `.env`，系统环境变量优先，价格常量放代码；用户、订阅和运行结果存数据库。

## 2. 架构与页面

```text
React Web UI → FastAPI → Neon
                  ├─ APScheduler → 后台执行器 → OSS
                  └─ 文件访问路由 → 302 → Cloudflare → OSS
```

一个调度器创建持久化任务，一个执行器按日期排队处理；单次处理内部并行执行独立分支。API 创建任务后返回 ID，前端轮询进度，耗时同步函数在后台执行。

| 页面 | 功能 | 权限 |
| --- | --- | --- |
| Archive | 按日期阅读 PDF、查看图片；管理员另见文件完整性 | 公开 / 管理员 |
| Dashboard | 最近存档、执行状态、容量、访问和费用摘要 | 管理员 |
| Analytics | 访问趋势、热门报纸、容量预测及费用比较 | 管理员 |
| Scheduler | 计划、手动抓取、补抓、重试、取消及执行日志 | 管理员 |
| Users | 账号及邮件订阅管理 | 管理员 |
| 个人页面 | 管理昵称、邮箱、密码及邮件订阅 | 登录用户 |

### 技术栈

| 部分 | 方案 |
| --- | --- |
| 前端 | React、TypeScript、Vite、React Router |
| UI / 图表 | Ant Design、Ant Design Charts |
| 后端 / 数据库 | FastAPI、Neon PostgreSQL、SQLAlchemy、Alembic |
| 调度 / 存储 | APScheduler、阿里云 OSS Python SDK |
| 部署 | 单实例 Docker，FastAPI 提供 API 和前端静态资源 |

邮箱密码登录，注册后需验证邮箱才能开启邮件订阅。登录用户通过个人页面管理昵称、邮箱、密码和订阅，管理员另可管理任务、账号和订阅。换邮箱需验证当前身份及新邮箱，并同步登录和订阅地址；改密需验证当前密码，完成后原有会话失效。目录、摘要和图片可直接阅读；游客可阅读北京时间最近 30 天的 PDF，登录用户可阅读全部 PDF；ZIP 仅存储。退订保留账号。前后端分别鉴权，Node.js 用于开发构建，开放普通用户注册。会话使用随机 token，数据库 sessions 仅保存摘要及有效期；邮箱验证、重置密码和修改邮箱使用 email_tokens 的一次性 token。

### 视觉风格

采用现代报刊风格，结合中国党政视觉的庄重感，统一使用朱红、纸白和墨灰，少量哑金点缀。公开阅读页突出报纸、日期和版面层次；管理后台使用同一配色，保持清晰的表格、表单和操作反馈。

| 用途 | 色值 |
| --- | --- |
| 主色：主要操作、当前栏目、重点标识 | `#B91C1C` 朱红 |
| 页面背景 | `#FAF8F5` 纸白 |
| 内容面板 | `#FFFFFF` |
| 正文 / 主要标题 | `#262626` 墨灰 |
| 辅助文字 | `#666666` |
| 选中项浅色背景 | `#FEF2F2` |
| 少量装饰 | `#9A783D` 哑金 |

字体统一使用思源黑体或 Noto Sans CJK SC，以字重区分层级；圆角 4–6px，细分隔线、轻阴影、充足留白。红色集中用于操作及栏目强调，金色仅用于装饰。

白字与主色对比度为 6.47:1，正文及辅助文字与纸白背景分别为 14.28:1、5.42:1。普通文字对比度至少 4.5:1，必要的控件视觉标识至少 3:1；实现时逐项检查悬停、按下和聚焦状态。成功、警告、错误使用独立语义色，并配合文字或图标；选中状态与键盘焦点同时提供线条或形状提示。

## 3. 处理流程

```text
定时 / 手动 → 下载分页 PDF → 校验 → 合并 PDF、打包 ZIP
                                ├─ 上传 PDF/ZIP → 远端存档完成
                                ├─ 邮件（本地 PDF/ZIP）
                                └─ 摘要 → 图片生成 ┬─ Telegram / X（本地图片）
                                                  └─ 上传图片 OSS
```

各分支按配置启用：图片依赖摘要，Telegram/X 使用本地图片，邮件使用本地 PDF/ZIP；渠道发布与 OSS 上传独立执行。

- 上传后登记文件大小、对象位置和存储类型，并回填相应文件 ID；PDF/ZIP 引用齐全表示远端存档完成。PDF/ZIP 与图片独立重试，后续失败不撤销已完成的存档。
- 图片摘要按原顺序保留全部要点和评论，仅压缩文字；来源按位置对应，要点页最多五条。
- 每日生成 2–3 张 PNG，业务顺序固定为头版图 → 要点图 → 评论图；无评论时省略第三张。渲染、发布和网页展示共用这一顺序。上传后存于 `年/月/日/images/`。
- 每张图片上传成功后登记 files 并回填 images 的文件 ID，全部图片完成后标记上传成功。发布使用本地文件；缓存缺失时补齐本地 PDF，并使用已保存的图片内容重渲染。
- 补抓默认仅存档，不发布。重新下载、重新生成和重新发布分别控制；强制替换需确认，准备成功后再切换当前结果。
- Scheduler 按日期记录任务，下载和解析成功后再创建报纸、版面及文章记录。同日禁止冲突执行。源站未发布时有限退避重试；重启后核验已完成成果再恢复任务，取消在安全步骤边界生效。
- 状态：`queued → running → completed / failed / cancelled`；退避等待为 `retry_wait`。发布部分成功时只补失败单元，结果不明时不自动重发。

### 渠道与配置

邮件收件人为 users 中 is_active、email_subscribed 均为 true 且邮箱已验证的用户，邮箱从 users 读取；重试只补失败收件人，发送前检查退订及停用状态。远端下载链接仅在文件已上传时附加，不阻塞本地发送。

publications.results 按渠道保存：email 为收件用户、实际邮箱及发送结果；telegram 为相册、讨论组消息 ID 及回复进度；x 为帖子 ID。普通重跑跳过成功渠道，手动重新发布更新结果。

全局功能开关、调度、模型、服务端点、凭据和保留策略统一使用 `.env`，系统环境变量优先，费用单价及规则在代码中维护。配置加载时校验功能依赖。

### 密码存储

密码使用 **Argon2id**，由 pwdlib 生成随机盐并保存完整编码串，登录时验证并按需升级参数。使用库的推荐参数，并结合部署环境验证性能。[OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)、[FastAPI](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/)

### 文件访问

公开接口提供报纸列表、日期详情、PDF 和图片：

```text
GET /api/issues
GET /api/issues/{date}
GET /api/issues/{date}/pdf
GET /api/issues/{date}/images
GET /api/issues/{date}/images/{frontpage|highlights|commentary}
```

网页通过 issues 和 images 的文件 ID 定位具体文件，按固定业务顺序读取图片；上传使用 SDK 默认设置。文件路由记录访问日志后返回固定 CDN 地址的 302；跳转响应不缓存，文件内容仍缓存。图片列表仅展示当前已上传结果，缺失单图返回 404，不触发生成。日志写入失败不阻断已知文件阅读；直接访问 CDN 不计入应用日志。ZIP 不提供公开路由。后续将 Bucket 统一设为私有，通过网站签名链接提供文件并记录访问量。

## 4. 数据库

共 **13 张表**，保存最新报纸内容、存档文件、发布结果、执行记录及用户订阅。完整摘要和图片内容使用 JSONB。

“非空”表示 NOT NULL，`-` 表示允许 NULL；默认值为“无”时由应用提供。时间存 UTC，日期按北京时间归属。主键自增，外键关联表中指定记录。

枚举字段使用 text，由 Python Enum / Pydantic 校验取值，取值范围见字段说明。

### issues：每日一期

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `date` | date | 非空 | 无 | 唯一，报纸日期 |
| `page_count` | integer | 非空 | 无 | 实际版数 |
| `html_url` | text | 非空 | 无 | 报纸首页地址 |
| `pdf_file_id` | bigint | - | NULL | 外键 files.id，合并 PDF 上传成功后回填 |
| `zip_file_id` | bigint | - | NULL | 外键 files.id，ZIP 上传成功后回填 |
| `created_at` | timestamptz | 非空 | now() | 创建时间 |
| `updated_at` | timestamptz | 非空 | now() | 最近更新时间 |

### pages：版面

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `issue_id` | bigint | 非空 | 无 | 外键 issues.id |
| `page_number` | smallint | 非空 | 无 | 版号；与 issue_id 联合唯一 |
| `title` | text | 非空 | 无 | 版面名称 |
| `html_url` | text | 非空 | 无 | 版面 HTML 地址 |
| `pdf_url` | text | 非空 | 无 | 原始分页 PDF 地址 |
| `created_at` | timestamptz | 非空 | now() | 创建时间 |
| `updated_at` | timestamptz | 非空 | now() | 最近更新时间 |

### articles：文章

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `page_id` | bigint | 非空 | 无 | 外键 pages.id |
| `position` | integer | 非空 | 无 | 版内顺序 |
| `title` | text | 非空 | 无 | 原文标题 |
| `html_url` | text | 非空 | 无 | 文章链接 |
| `content` | text | - | NULL | 按需获取的正文 |
| `content_fetched_at` | timestamptz | - | NULL | 正文获取时间；未获取正文时为空 |
| `created_at` | timestamptz | 非空 | now() | 创建时间 |
| `updated_at` | timestamptz | 非空 | now() | 最近更新时间 |

### digests：完整摘要

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `issue_id` | bigint | 非空 | 无 | 唯一，外键 issues.id |
| `content` | jsonb | 非空 | 无 | 完整摘要 highlights、commentary 及来源文章 ID |
| `created_at` | timestamptz | 非空 | now() | 创建时间 |
| `updated_at` | timestamptz | 非空 | now() | 最近更新时间 |

### images：图片生成内容

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `issue_id` | bigint | 非空 | 无 | 唯一，外键 issues.id |
| `intro` | text | 非空 | 无 | 短导读 |
| `content` | jsonb | 非空 | 无 | 图片要点、评论及强调内容，按完整摘要顺序对应 |
| `frontpage_file_id` | bigint | - | NULL | 外键 files.id，头版图上传后回填 |
| `highlights_file_id` | bigint | - | NULL | 外键 files.id，要点图上传后回填 |
| `commentary_file_id` | bigint | - | NULL | 外键 files.id，评论图上传后回填；无评论时为空 |
| `created_at` | timestamptz | 非空 | now() | 创建时间 |
| `updated_at` | timestamptz | 非空 | now() | 最近更新时间 |

### files：最新存档文件

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `issue_id` | bigint | 非空 | 无 | 外键 issues.id |
| `object_key` | text | 非空 | 无 | 唯一，OSS 对象位置 |
| `size_bytes` | bigint | 非空 | 无 | 文件字节数 |
| `storage_class` | text | 非空 | 无 | Standard、IA、Archive、ColdArchive |
| `signed_url` | text | - | NULL | PDF 或图片的共享签名链接，七天有效 |
| `signed_url_expires_at` | timestamptz | - | NULL | 签名到期时间，剩余不足一小时更新 |
| `created_at` | timestamptz | 非空 | now() | 创建时间 |
| `updated_at` | timestamptz | 非空 | now() | 最近更新时间 |

### publications：每日渠道发布状态

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `issue_id` | bigint | 非空 | 无 | 外键 issues.id |
| `channel` | text | 非空 | 无 | email、telegram、x；与 issue_id 联合唯一 |
| `status` | text | 非空 | pending | pending、sending、sent、failed、unknown |
| `sent_at` | timestamptz | - | NULL | 该渠道完成时间 |
| `results` | jsonb | 非空 | {} | 按渠道保存结果和必要的发送进度 |
| `created_at` | timestamptz | 非空 | now() | 创建时间 |
| `updated_at` | timestamptz | 非空 | now() | 最近更新时间 |

### runs：按日期的抓取执行

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `date` | date | 非空 | 无 | 本次抓取的报纸日期 |
| `trigger_type` | text | 非空 | 无 | scheduled、manual |
| `mode` | text | 非空 | missing | missing、verify、replace |
| `status` | text | 非空 | queued | queued、running、retry_wait、completed、failed、cancelled |
| `options` | jsonb | 非空 | {} | 重新生成步骤、发布渠道及重新发布开关 |
| `attempts` | integer | 非空 | 0 | 实际开始次数 |
| `max_attempts` | integer | 非空 | 无 | 最大执行次数，包含首次 |
| `retry_at` | timestamptz | - | NULL | 下次重试时间 |
| `retry_of_id` | bigint | - | NULL | 外键 runs.id，关联人工重试来源 |
| `cancel_requested_at` | timestamptz | - | NULL | 取消请求时间 |
| `started_at` | timestamptz | - | NULL | 首次开始时间 |
| `heartbeat_at` | timestamptz | - | NULL | 运行心跳 |
| `finished_at` | timestamptz | - | NULL | 最终结束时间 |
| `error` | text | - | NULL | 失败原因 |
| `created_at` | timestamptz | 非空 | now() | 创建时间 |
| `updated_at` | timestamptz | 非空 | now() | 最近更新时间 |

### run_steps：步骤尝试

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `run_id` | bigint | 非空 | 无 | 外键 runs.id |
| `name` | text | 非空 | 无 | download、digest、images、oss、oss_images、email、telegram、x |
| `attempt` | integer | 非空 | 1 | 步骤尝试次数 |
| `status` | text | 非空 | pending | pending、running、completed、failed、skipped、cancelled |
| `started_at` | timestamptz | - | NULL | 开始时间 |
| `finished_at` | timestamptz | - | NULL | 结束时间 |
| `error` | text | - | NULL | 错误摘要 |
| `log` | text | - | NULL | 限长必要日志，完整日志输出进程 |
| `created_at` | timestamptz | 非空 | now() | 创建时间 |
| `updated_at` | timestamptz | 非空 | now() | 最近更新时间 |

### users：账号

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `email` | text | 非空 | 无 | 唯一，登录及订阅邮箱 |
| `nickname` | text | - | NULL | 可选展示昵称，不要求唯一 |
| `email_verified_at` | timestamptz | - | NULL | 邮箱验证时间，未验证时为空 |
| `password_hash` | text | 非空 | 无 | Argon2id 编码哈希，包含算法、参数、随机盐和哈希值 |
| `is_admin` | boolean | 非空 | false | 管理员标记 |
| `is_active` | boolean | 非空 | true | 账号是否可用 |
| `email_subscribed` | boolean | 非空 | false | 是否订阅每日邮件 |
| `created_at` | timestamptz | 非空 | now() | 创建时间 |
| `updated_at` | timestamptz | 非空 | now() | 最近更新时间 |

### sessions：登录会话

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `user_id` | bigint | 非空 | 无 | 外键 users.id |
| `token_hash` | text | 非空 | 无 | 唯一，会话 token 的 SHA-256 摘要 |
| `expires_at` | timestamptz | 非空 | 无 | 7 天后过期 |
| `created_at` | timestamptz | 非空 | now() | 创建时间 |

### email_tokens：一次性邮箱链接

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `user_id` | bigint | 非空 | 无 | 外键 users.id |
| `purpose` | text | 非空 | 无 | verify、reset、email_change |
| `token_hash` | text | 非空 | 无 | 唯一，邮件 token 的 SHA-256 摘要 |
| `email` | text | 非空 | 无 | 此链接验证或重置的目标邮箱 |
| `expires_at` | timestamptz | 非空 | 无 | 注册验证 24 小时，其他用途 30 分钟 |
| `used_at` | timestamptz | - | NULL | 已使用或已撤销的时间 |
| `created_at` | timestamptz | 非空 | now() | 创建时间 |

### access_logs：逐次访问日志

| 字段 | 类型 | 非空 | 默认值 | 含义 / 约束 |
| --- | --- | :---: | --- | --- |
| `id` | bigint | 非空 | 自增 | 主键 |
| `file_id` | bigint | 非空 | 无 | 外键 files.id |
| `user_id` | bigint | - | NULL | 外键 users.id；访客为空 |
| `accessed_at` | timestamptz | 非空 | now() | 访问时间 |
| `method` | text | 非空 | GET | GET 或 HEAD |
| `storage_class` | text | 非空 | 无 | 访问时的 Standard、IA、Archive、ColdArchive |
| `ip_address` | inet | 非空 | 无 | 从可信代理链获得的客户端 IP |
| `user_agent` | text | - | NULL | 浏览器/客户端信息，请求未提供时为空 |
| `referer` | text | - | NULL | 来源地址，请求未提供时为空 |

## 5. 访问、容量和费用

- 访问次数按日志 COUNT；无缓存完整读取量按 GET 日志关联最新文件大小求和，取回费使用访问时的存储类型。结果为估算值。
- 存档容量汇总 files.size_bytes，范围为报纸 PDF/ZIP 和生成图片；非标准类型按适用的最小对象大小计费。
- 访问统计按需查询日志，容量直接汇总文件表。与 OSS 实际用量出现差异时手动排查。
- 上传成功但登记失败时，重试按 Key 核验并补登记。
- Analytics 提供访问排行、1/3/5 年容量预测、访问倍增和存储方案比较；数据不足时标注范围及假设。
- 费用包含容量、取回、公网流量、请求及其他已配置成本，应用免费额度，并比较 40 GB 标准存储年包方案。Cloudflare 回源按 OSS 公网流出建模。
- 区分实际用量、估算及预测；账单/流量 API 未接入、配置缺失时明确标注。
- 存储方案比较支持假设存放天数，计算最短期容量费用及提前删除补足费用。PUT 使用全量文件每文件一次、同一月上传的场景估算，重试、分片和管理请求不包含在内。

### 香港 LRS 原始定价

核价：2026-12-25，[阿里云中国站 OSS 定价](https://www.aliyun.com/price/detail/oss)。官网 GB 为 2³⁰ 字节，以下使用原始计价单位。

| 项目 | 原始价格 |
| --- | --- |
| 标准存储包 40 GB | 4.98 元/半年，9 元/年 |
| 标准容量 | 前 5 GB 免费，超出 0.136 元/GB/月 |
| 低频 / 归档 / 冷归档容量 | 0.07 / 0.031 / 0.014 元/GB/月 |
| 标准 / 低频取回 | 免费 / 0.0325 元/GB |
| 归档解冻 / 归档直读取回 | 0.06 / 0.2 元/GB |
| 标准 PUT / GET | 每月前 500 万 / 2,000 万次免费，超出均为 0.01 元/万次 |
| 低频、归档 PUT / GET | 0.1 / 0.07 元/万次 |
| 公网流出 | 前 5 GB 免费；其后至 10 TB / 50 TB / 150 TB / 以上各阶梯为 0.75 / 0.68 / 0.65 / 0.60 元/GB |

低频/归档/冷归档最短存储期为 30/60/180 天、最小对象大小为 64 KiB。额度按账号实际可用权益计算；标准资源包不抵扣低频、取回或公网流量，购买成本计入资源包方案；该方案不代表账号实际账单或有效期。PNG 在本地渲染。

## 6. 现状与迁移

截至 2026-11-08 盘点：790 期、2,371 个对象、58.628 GiB，其中 PDF/ZIP 各 790 个、历史 JSON 790 个、logo 1 个；之后新增报纸和图片以迁移时盘点为准。

**2024 年 244 个 PDF/ZIP、11.378 GiB 已于 2026-11-10 转为低频，失败 0 个。** 其余约 47.250 GiB 按标准存储，JSON 暂不转换。已有 40 GB 标准包，地域、有效期和购买成本待核对。后续 PDF/ZIP 增长约 27.1 GiB/年，图片样本约 1.3–1.6 GiB/年。

盘点缺失日期，导入时核对补抓：2025-03-28、04-15、04-17、06-11、12-24；2026-06-10、07-06、08-05、11-05。

### 迁移安排

历史数据导入、收件人账号创建、订阅设置和迁移通知，由用户通过现场一次性脚本与手工操作完成，读取实际 OSS 对象、服务器文件，以及历史 Release 的 PDF、ZIP 和 notes。

**执行前必须提醒用户下载服务器数据，尤其是 2026-11-09 起未上传 OSS 的 data.json、status.json，以及尚未上传的图片。**

核对文件配对、必填字段、发布状态、账号及订阅状态后，暂停旧调度、补齐最后增量并切换。账号通知单独执行，导入期间关闭日报发布；核验完成前保留原始文件。

现有邮件收件人导入时将 email_subscribed 设为 true。正式站点可用且账号、订阅核对完成后，单独向现有收件人发送迁移通知，说明网站上线、原邮件订阅继续保留，以及可自行管理账号和订阅。每位收件人附一条独立的一次性设置密码链接，复用重置密码流程，数据库仅保存 token 摘要。链接有效期沿用现有流程，失效后可在“忘记密码”页面重新申请。通知发送时生成链接，记录发送结果以便核对和补发。

历史存档按已有资料创建 issues、pages、articles 和 files 等相关记录；没有摘要、图片或发布结果时不创建对应记录，不补造 runs 或 run_steps。

迁移在应用外完成，正式系统按本文数据库结构运行，数据库升级由 Alembic 管理。

## 7. 交付与待定项

按数据库 → 处理流程 → API/页面 → 统计费用 → 集成验证推进，一次性交付。

验收重点：迁移数据由用户确认，系统按新结构运行；账号权限、个人资料修改与邮件订阅正常、独立分支失败可恢复、2/3 张图片可上传展示、本地缓存缺失可重建、关闭 OSS 仍可发布、同日冲突和重启可处理、访问日志及文件空间统计正确、数据库备份可恢复。强制覆盖需确认，密钥与日志脱敏，保留 CLI 单次执行入口。

待定：部署平台及规格、资源包实际权益和日志备份保留策略。实际账单接入及生命周期优化后续再做；2025 年以后暂保留标准存储。

上线前现场验收：导入历史数据并核对文件引用、CDN 缓存；以测试收件人和账号验证真实投递、回源及故障恢复。
