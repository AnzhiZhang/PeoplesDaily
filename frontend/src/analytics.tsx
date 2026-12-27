import { useState } from "react";
import { Link } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Column, Line, Pie } from "@ant-design/charts";
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Empty,
  Form,
  Input,
  InputNumber,
  Progress,
  Row,
  Select,
  Skeleton,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import { apiQuery } from "./queries";
import {
  channelNames,
  stepNames,
  statusNames,
  statusTag,
  storageName,
} from "./admin-format";

const { Title, Text } = Typography;
const GIB = 1024 ** 3;
const colors = ["#B91C1C", "#B88945", "#526D82", "#56836A"];
const dateAxis = {
  x: {
    labelFormatter: (value: string) => value.slice(5),
    labelAutoRotate: false,
    labelAutoHide: true,
  },
};
const dateTime = (value: string | null) =>
  value
    ? new Date(value).toLocaleString("zh-CN", {
        timeZone: "Asia/Shanghai",
        hour12: false,
      })
    : "未记录";
const bytes = (value: number) =>
  value >= GIB
    ? `${(value / GIB).toFixed(2)} GiB`
    : value >= 1024 ** 2
      ? `${(value / 1024 ** 2).toFixed(2)} MiB`
      : `${(value / 1024).toFixed(2)} KiB`;
const seconds = (value: number | null) =>
  value === null
    ? "—"
    : value >= 60
      ? `${Math.floor(value / 60)}分${Math.round(value % 60)}秒`
      : `${value.toFixed(1)}秒`;
const money = (value: number, digits = 2) => `¥${value.toFixed(digits)}`;
const percent = (value: number | null) =>
  value === null ? "—" : `${value.toFixed(1)}%`;

type Costs = {
  package_gb: number;
  package_yearly_price: number;
  free_standard_gb: number;
  free_outbound_gb: number;
};
const emptyCosts: Costs = {
  package_gb: 0,
  package_yearly_price: 0,
  free_standard_gb: 0,
  free_outbound_gb: 0,
};
function useCosts() {
  const [costs, setCosts] = useState<Costs>(() => {
    try {
      const saved = JSON.parse(
        localStorage.getItem("oss-cost-scenario") ?? "{}",
      );
      return Object.fromEntries(
        Object.entries(emptyCosts).map(([key, fallback]) => [
          key,
          typeof saved[key] === "number" &&
          Number.isFinite(saved[key]) &&
          saved[key] >= 0 &&
          saved[key] <= 1_000_000
            ? saved[key]
            : fallback,
        ]),
      ) as Costs;
    } catch {
      return emptyCosts;
    }
  });
  const save = (value: Costs) => {
    setCosts(value);
    try {
      localStorage.setItem("oss-cost-scenario", JSON.stringify(value));
    } catch {
      /* Optional browser preference. */
    }
  };
  return [costs, save] as const;
}
const costParams = (costs: Costs) =>
  new URLSearchParams(
    Object.entries(costs).map(([key, value]) => [key, String(value)]),
  ).toString();

type RunSummary = {
  id: number;
  date: string;
  status: string;
  trigger_type: string;
  attempts: number;
  started_at: string | null;
  finished_at: string | null;
  seconds: number | null;
  error: string | null;
};
type Timing = {
  samples: number;
  average_seconds: number | null;
  median_seconds: number | null;
  p95_seconds: number | null;
};
type Summary = {
  generated_at: string;
  period_start: string;
  period_end: string;
  days: number;
  issues: number;
  pages: number;
  articles: number;
  digests: number;
  images: number;
  files: number;
  users: number;
  subscribers: number;
  capacity_bytes: number;
  first_date: string | null;
  last_date: string | null;
  requests: number;
  file_views: number;
  head_requests: number;
  unique_ips: number;
  logged_in_visitors: number;
  get_bytes_estimate: number;
  unpriced_get_bytes: number;
  period_issues: number;
  period_added_bytes: number;
  daily_growth_bytes: number;
  growth_samples: number;
  runs: Record<string, number>;
  active_runs: Record<string, number>;
  storage: {
    storage_class: string;
    bytes: number;
    billable_bytes: number;
    files: number;
    unit_price: number;
    capacity_cost: number;
    after_free_cost: number;
    after_package_cost: number;
  }[];
  file_types: { type: string; bytes: number; files: number }[];
  years: { year: string; issues: number; pages: number; bytes: number }[];
  storage_trend: {
    date: string;
    capacity_bytes: number;
    added_bytes: number;
    files: number;
  }[];
  trend: {
    date: string;
    requests: number;
    views: number;
    unique_ips: number;
    get_bytes: number;
  }[];
  popular: { date: string; requests: number; get_bytes: number }[];
  browsers: { browser: string; requests: number }[];
  readers: {
    email: string | null;
    nickname: string | null;
    requests: number;
  }[];
  access_types: { type: string; requests: number; get_bytes: number }[];
  access_months: {
    month: string;
    requests: number;
    get_bytes: number;
    outbound_cost: number;
    retrieval_cost: number;
    request_cost: number;
  }[];
  delivery: {
    channel: string;
    total: number;
    sent: number;
    failed: number;
    pending: number;
    unknown: number;
    success_rate: number | null;
    last_sent_at: string | null;
  }[];
  email_recipients: Record<string, number>;
  delivery_trend: {
    date: string;
    email: number;
    telegram: number;
    x: number;
  }[];
  recent_issues: {
    date: string;
    page_count: number;
    bytes: number;
    complete: boolean;
    missing: number;
    images_enabled: boolean;
    publications: Record<string, string>;
  }[];
  execution: Timing & {
    total: number;
    completed: number;
    failed: number;
    retried: number;
    success_rate: number | null;
    triggers: Record<string, number>;
    latest_download: {
      date: string;
      run_id: number;
      started_at: string;
      finished_at: string;
      seconds: number | null;
    } | null;
    steps: (Timing & { name: string; failed: number })[];
    trend: {
      date: string;
      completed: number;
      failed: number;
      other: number;
      average_seconds: number | null;
    }[];
    recent: RunSummary[];
  };
  cost_estimate: {
    capacity_per_month: number;
    capacity_with_package_per_month: number;
    package_purchase_per_month: number;
    package_covered_gib: number;
    package_unused_gib: number;
    package_usage_percent: number | null;
    package_capacity_saved_per_month: number;
    package_remaining_days: number | null;
    retrieval_in_period: number;
    requests_in_period: number;
    outbound_in_period: number;
  };
};

function Metric({
  title,
  value,
  note,
}: {
  title: string;
  value: string | number;
  note?: string;
}) {
  return (
    <Card size="small" className="metric-card">
      <Statistic title={title} value={value} />
      {note && (
        <Text type="secondary" className="metric-note">
          {note}
        </Text>
      )}
    </Card>
  );
}
function CapacityChart({
  data,
  height = 220,
}: {
  data: Summary;
  height?: number;
}) {
  return (
    <Line
      data={data.storage_trend.map((row) => ({
        ...row,
        gib: row.capacity_bytes / GIB,
      }))}
      xField="date"
      axis={dateAxis}
      yField="gib"
      tooltip={{
        items: [
          {
            field: "gib",
            name: "容量（GiB）",
            valueFormatter: (value: number) => value.toFixed(2),
          },
        ],
      }}
      height={height}
      colorField={() => "容量（GiB）"}
      scale={{ color: { range: [colors[0]] }, y: { zero: false } }}
    />
  );
}
function TaskChart({ data }: { data: Summary }) {
  const rows = data.execution.trend.flatMap((row) => [
    { date: row.date, status: "成功", count: row.completed },
    { date: row.date, status: "失败", count: row.failed },
    { date: row.date, status: "其他", count: row.other },
  ]);
  return (
    <Column
      data={rows}
      xField="date"
      axis={dateAxis}
      yField="count"
      colorField="status"
      tooltip={{
        items: [
          (row: { status: string; count: number }) => ({
            name: row.status,
            value: `${row.count} 次`,
          }),
        ],
      }}
      stack
      height={220}
      scale={{
        color: {
          domain: ["成功", "失败", "其他"],
          range: ["#56836A", "#B91C1C", "#B88945"],
        },
      }}
    />
  );
}
function DeliveryTable({
  data,
  detailed = false,
}: {
  data: Summary;
  detailed?: boolean;
}) {
  return (
    <Table
      size="small"
      rowKey="channel"
      dataSource={data.delivery}
      pagination={false}
      scroll={{ x: detailed ? 660 : 360 }}
      columns={[
        {
          title: "渠道",
          dataIndex: "channel",
          render: (v: string) => channelNames[v] ?? v,
        },
        { title: "成功", dataIndex: "sent" },
        { title: "失败", dataIndex: "failed" },
        { title: "待核对", dataIndex: "unknown" },
        ...(detailed
          ? [
              { title: "待发送", dataIndex: "pending" },
              { title: "成功占比", dataIndex: "success_rate", render: percent },
              {
                title: "最后发送",
                dataIndex: "last_sent_at",
                render: dateTime,
              },
            ]
          : []),
      ]}
    />
  );
}

export function Dashboard() {
  const [costs] = useCosts();
  const { data, error, refetch, isFetching } = useQuery({
    ...apiQuery<Summary>(`/admin/dashboard?${costParams(costs)}`),
    refetchInterval: 30_000,
  });
  const schedule = useQuery(
    apiQuery<{ schedule_enabled: boolean }>("/admin/scheduler"),
  );
  if (error) return <Alert type="error" title={error.message} />;
  if (!data) return <Skeleton active />;
  const active = Object.values(data.active_runs).reduce((a, b) => a + b, 0);
  const latest = data.execution.latest_download;
  const waiting = data.delivery.reduce((sum, row) => sum + row.unknown, 0);
  return (
    <div className="insights">
      <div className="insights-heading">
        <div>
          <Title level={2}>概览</Title>
          <Text type="secondary">
            统计于 {dateTime(data.generated_at)} · 北京时间
          </Text>
        </div>
        <Space wrap>
          <Tag color={active ? "processing" : "default"}>
            {active ? `${active} 个任务处理中` : "当前无活动任务"}
          </Tag>
          <Tag>
            {schedule.data?.schedule_enabled
              ? "每日 06:00 自动执行"
              : "自动计划未启用"}
          </Tag>
          <Button loading={isFetching} onClick={() => void refetch()}>
            刷新
          </Button>
        </Space>
      </div>
      {waiting > 0 && (
        <Alert
          showIcon
          type="warning"
          title={`${waiting} 条渠道结果待核对`}
          action={<Link to="/admin/scheduler">前往处理</Link>}
        />
      )}
      <Row gutter={[12, 12]}>
        <Col xs={12} lg={6}>
          <Metric
            title="存档期数"
            value={data.issues.toLocaleString()}
            note={`${data.pages.toLocaleString()} 版 · ${data.articles.toLocaleString()} 篇文章`}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="存档文件容量"
            value={bytes(data.capacity_bytes)}
            note={`${data.files.toLocaleString()} 个文件 · ${data.images} 期图片`}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="最新报纸"
            value={data.last_date ?? "—"}
            note={`${data.recent_issues[0]?.page_count ?? 0} 版 · ${data.digests} 期摘要`}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="邮件订阅"
            value={data.subscribers}
            note={`共 ${data.users} 个账号`}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="近30天文件访问"
            value={data.file_views}
            note={`${data.unique_ips} 个独立 IP · ${data.head_requests} 次 HEAD`}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="近30天任务成功率"
            value={percent(data.execution.success_rate)}
            note={`${data.execution.completed}/${data.execution.completed + data.execution.failed} 个成功/失败任务 · 重试任务 ${data.execution.retried} 个`}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="下载步骤平均耗时"
            value={seconds(
              data.execution.steps.find((row) => row.name === "download")
                ?.average_seconds ?? null,
            )}
            note={`最近完成：${latest?.date ?? "暂无记录"}`}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="当前容量估算／月"
            value={money(data.cost_estimate.capacity_per_month)}
            note={
              costs.package_gb
                ? `含资源包摊销 ${money(data.cost_estimate.capacity_with_package_per_month)}/月`
                : "按量目录价，未配置资源包"
            }
          />
        </Col>
      </Row>
      <Row gutter={[12, 12]}>
        <Col xs={24} lg={14}>
          <Card
            size="small"
            title="近30天存档容量（GiB）"
            extra={<Link to="/admin/analytics">详细分析 →</Link>}
          >
            <CapacityChart data={data} />
          </Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card size="small" title="近30天任务执行">
            <TaskChart data={data} />
          </Card>
        </Col>
      </Row>
      <Row gutter={[12, 12]}>
        <Col xs={24} lg={10}>
          <Card size="small" title="存储类型分布">
            <Pie
              data={data.storage.map((row) => ({
                name: storageName(row.storage_class),
                gib: row.bytes / GIB,
              }))}
              angleField="gib"
              colorField="name"
              tooltip={{
                title: () => "存储类型",
                items: [
                  (row: { name: string; gib: number }) => ({
                    name: row.name,
                    value: `${row.gib.toFixed(2)} GiB`,
                  }),
                ],
              }}
              innerRadius={0.65}
              height={200}
              label={false}
              scale={{ color: { range: colors } }}
            />
            <div className="storage-totals">
              {data.storage.map((row) => (
                <span key={row.storage_class}>
                  {storageName(row.storage_class)}{" "}
                  <strong>{bytes(row.bytes)}</strong>
                </span>
              ))}
            </div>
          </Card>
        </Col>
        <Col xs={24} lg={14}>
          <Card size="small" title="近30天渠道发布">
            <DeliveryTable data={data} />
            <div className="inline-metrics">
              <span>
                邮件收件人提交成功{" "}
                <strong>{data.email_recipients.sent ?? 0}</strong>
              </span>
              <span>
                失败 <strong>{data.email_recipients.failed ?? 0}</strong>
              </span>
              <span>
                待核对 <strong>{data.email_recipients.unknown ?? 0}</strong>
              </span>
            </div>
            {latest && (
              <div className="latest-download">
                <Text type="secondary">最近下载完成</Text>
                <br />
                {dateTime(latest.finished_at)} · {seconds(latest.seconds)}
              </div>
            )}
          </Card>
        </Col>
      </Row>
      <Row gutter={[12, 12]}>
        <Col xs={24} xl={14}>
          <Card size="small" title="最近存档">
            <Table
              size="small"
              rowKey="date"
              dataSource={data.recent_issues}
              pagination={false}
              scroll={{ x: 600 }}
              columns={[
                {
                  title: "报纸日期",
                  dataIndex: "date",
                  render: (date: string) => (
                    <Link to={`/archive/${date}`}>{date}</Link>
                  ),
                },
                { title: "版数", dataIndex: "page_count", width: 55 },
                { title: "大小", dataIndex: "bytes", render: bytes },
                {
                  title: "文件",
                  render: (_, row) => (
                    <Tag color={row.complete ? "green" : "orange"}>
                      {row.complete ? "完整" : `缺 ${row.missing}`}
                    </Tag>
                  ),
                },
                {
                  title: "渠道",
                  render: (_, row) => (
                    <Space size={0}>
                      {Object.entries(row.publications).map(
                        ([name, status]) => (
                          <Tooltip
                            title={statusNames[status] ?? status}
                            key={name}
                          >
                            <Tag
                              color={
                                status === "sent"
                                  ? "green"
                                  : status === "failed"
                                    ? "red"
                                    : "orange"
                              }
                            >
                              {channelNames[name]}
                            </Tag>
                          </Tooltip>
                        ),
                      )}
                    </Space>
                  ),
                },
              ]}
            />
          </Card>
        </Col>
        <Col xs={24} xl={10}>
          <Card
            size="small"
            title="最近执行"
            extra={<Link to="/admin/scheduler">任务管理 →</Link>}
          >
            <Table
              size="small"
              rowKey="id"
              dataSource={data.execution.recent}
              pagination={false}
              scroll={{ x: 400 }}
              columns={[
                { title: "报纸日期", dataIndex: "date" },
                { title: "状态", dataIndex: "status", render: statusTag },
                { title: "耗时", dataIndex: "seconds", render: seconds },
                { title: "尝试", dataIndex: "attempts", width: 50 },
              ]}
            />
          </Card>
        </Col>
      </Row>
    </div>
  );
}

export function Analytics() {
  const [days, setDays] = useState(30);
  const [tab, setTab] = useState("storage");
  const [costs, saveCosts] = useCosts();
  const { data, error, refetch, isFetching } = useQuery({
    ...apiQuery<Summary>(`/admin/analytics?days=${days}&${costParams(costs)}`),
    placeholderData: keepPreviousData,
  });
  return (
    <div className="insights">
      <div className="insights-heading">
        <div>
          <Title level={2}>统计分析</Title>
          <Text type="secondary">
            {data
              ? `${data.period_start} 至 ${data.period_end} · 统计于 ${dateTime(data.generated_at)}`
              : "正在读取统计"}
          </Text>
        </div>
        <Space>
          <Select
            aria-label="统计期间"
            value={days}
            onChange={setDays}
            options={[7, 30, 90, 365].map((value) => ({
              value,
              label: `最近 ${value} 天`,
            }))}
          />
          <Button loading={isFetching} onClick={() => void refetch()}>
            刷新
          </Button>
        </Space>
      </div>
      {error ? (
        <Alert type="error" title={error.message} />
      ) : !data ? (
        <Skeleton active />
      ) : (
        <>
          <Row gutter={[12, 12]}>
            <Col xs={12} lg={6}>
              <Metric
                title="当前存档容量"
                value={bytes(data.capacity_bytes)}
                note={`${data.files} 个文件`}
              />
            </Col>
            <Col xs={12} lg={6}>
              <Metric
                title="期间报纸文件容量"
                value={bytes(data.period_added_bytes)}
                note={`${data.period_issues} 期 · 按报纸日期`}
              />
            </Col>
            <Col xs={12} lg={6}>
              <Metric
                title="文件访问 GET"
                value={data.file_views}
                note={`${data.unique_ips} 个独立 IP · ${data.logged_in_visitors} 个登录账号`}
              />
            </Col>
            <Col xs={12} lg={6}>
              <Metric
                title="任务成功率"
                value={percent(data.execution.success_rate)}
                note={`${data.execution.total} 个任务 · ${data.execution.failed} 个失败`}
              />
            </Col>
          </Row>
          <Tabs
            className="analysis-tabs"
            destroyOnHidden
            activeKey={tab}
            onChange={setTab}
            items={[
              {
                key: "storage",
                label: "存储容量",
                children: <StorageAnalysis data={data} />,
              },
              {
                key: "execution",
                label: "执行与投递",
                children: <ExecutionAnalysis data={data} />,
              },
              {
                key: "access",
                label: "访问统计",
                children: <AccessAnalysis data={data} />,
              },
              {
                key: "cost",
                label: "费用估算",
                children: (
                  <CostAnalysis
                    data={data}
                    costs={costs}
                    onSave={saveCosts}
                    loading={isFetching}
                  />
                ),
              },
            ]}
          />
        </>
      )}
    </div>
  );
}

function StorageAnalysis({ data }: { data: Summary }) {
  return (
    <div className="insights">
      <Row gutter={[12, 12]}>
        <Col xs={24} lg={14}>
          <Card size="small" title="累计存档容量（GiB）">
            <CapacityChart data={data} height={250} />
          </Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card size="small" title="每日报纸文件大小（MiB）">
            <Column
              data={data.storage_trend.map((row) => ({
                date: row.date,
                mib: row.added_bytes / 1024 ** 2,
              }))}
              xField="date"
              axis={dateAxis}
              yField="mib"
              tooltip={{
                items: [
                  {
                    field: "mib",
                    name: "每日文件（MiB）",
                    valueFormatter: (value: number) => value.toFixed(2),
                  },
                ],
              }}
              height={250}
              colorField={() => "每日文件（MiB）"}
              scale={{ color: { range: [colors[0]] } }}
            />
          </Card>
        </Col>
      </Row>
      <Row gutter={[12, 12]}>
        <Col xs={24} lg={12}>
          <Card size="small" title="存储类型">
            <Table
              size="small"
              rowKey="storage_class"
              dataSource={data.storage}
              pagination={false}
              columns={[
                {
                  title: "类型",
                  dataIndex: "storage_class",
                  render: storageName,
                },
                { title: "文件", dataIndex: "files" },
                { title: "实际大小", dataIndex: "bytes", render: bytes },
                {
                  title: "计费大小",
                  dataIndex: "billable_bytes",
                  render: bytes,
                },
              ]}
            />
          </Card>
        </Col>
        <Col xs={24} lg={12}>
          <Card size="small" title="文件类型构成">
            <Table
              size="small"
              rowKey="type"
              dataSource={data.file_types}
              pagination={false}
              columns={[
                { title: "类型", dataIndex: "type" },
                { title: "文件", dataIndex: "files" },
                { title: "容量", dataIndex: "bytes", render: bytes },
                {
                  title: "占比",
                  render: (_, row) =>
                    percent(
                      data.capacity_bytes
                        ? (row.bytes / data.capacity_bytes) * 100
                        : null,
                    ),
                },
              ]}
            />
          </Card>
        </Col>
      </Row>
      <Card
        size="small"
        title="按报纸年份汇总"
        extra={<Link to="/">存档阅读 →</Link>}
      >
        <Table
          size="small"
          rowKey="year"
          dataSource={data.years}
          pagination={false}
          columns={[
            { title: "年份", dataIndex: "year" },
            { title: "期数", dataIndex: "issues" },
            { title: "版数", dataIndex: "pages" },
            { title: "容量", dataIndex: "bytes", render: bytes },
          ]}
        />
      </Card>
      <Card size="small" title="容量增长估算">
        <Row gutter={[16, 16]}>
          <Col xs={24} md={8}>
            <Statistic
              title={`近 ${data.growth_samples} 期平均大小`}
              value={bytes(data.daily_growth_bytes)}
            />
          </Col>
          {[1, 3].map((year) => (
            <Col xs={12} md={8} key={year}>
              <Statistic
                title={`${year} 年后预计容量`}
                value={bytes(
                  data.capacity_bytes + data.daily_growth_bytes * 365 * year,
                )}
              />
            </Col>
          ))}
        </Row>
      </Card>
    </div>
  );
}

function ExecutionAnalysis({ data }: { data: Summary }) {
  const execution = data.execution;
  const recipientStates = Object.entries(data.email_recipients);
  return (
    <div className="insights">
      <Row gutter={[12, 12]}>
        <Col xs={12} lg={6}>
          <Metric
            title="平均任务耗时"
            value={seconds(execution.average_seconds)}
            note={`${execution.samples} 个有效样本`}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="P95 任务耗时"
            value={seconds(execution.p95_seconds)}
            note={`中位数 ${seconds(execution.median_seconds)}`}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="发生重试的任务"
            value={execution.retried}
            note={`自动 ${execution.triggers.scheduled ?? 0} · 手动 ${execution.triggers.manual ?? 0}`}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="最近下载完成"
            value={execution.latest_download?.date ?? "—"}
            note={dateTime(execution.latest_download?.finished_at ?? null)}
          />
        </Col>
      </Row>
      <Row gutter={[12, 12]}>
        <Col xs={24} lg={12}>
          <Card size="small" title="每日任务执行">
            <TaskChart data={data} />
          </Card>
        </Col>
        <Col xs={24} lg={12}>
          <Card
            size="small"
            title="步骤耗时与失败"
            extra={<Link to="/admin/scheduler">执行明细 →</Link>}
          >
            <Table
              size="small"
              rowKey="name"
              dataSource={execution.steps}
              pagination={false}
              scroll={{ x: 480 }}
              columns={[
                {
                  title: "步骤",
                  dataIndex: "name",
                  render: (name: string) => stepNames[name] ?? name,
                },
                { title: "样本", dataIndex: "samples" },
                {
                  title: "平均",
                  dataIndex: "average_seconds",
                  render: seconds,
                },
                { title: "P95", dataIndex: "p95_seconds", render: seconds },
                { title: "失败", dataIndex: "failed" },
              ]}
            />
          </Card>
        </Col>
      </Row>
      <Card size="small" title="渠道发布记录">
        <DeliveryTable data={data} detailed />
      </Card>
      <Row gutter={[12, 12]}>
        <Col xs={24} lg={14}>
          <Card size="small" title="每日发布成功期数">
            <Line
              data={data.delivery_trend.flatMap((row) =>
                Object.keys(channelNames).map((channel) => ({
                  date: row.date,
                  channel: channelNames[channel],
                  count: row[channel as "email" | "telegram" | "x"],
                })),
              )}
              xField="date"
              axis={dateAxis}
              yField="count"
              colorField="channel"
              tooltip={{
                items: [
                  (row: { channel: string; count: number }) => ({
                    name: row.channel,
                    value: `${row.count} 期`,
                  }),
                ],
              }}
              height={230}
              scale={{ color: { range: colors } }}
            />
          </Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card size="small" title="邮件收件人状态">
            {recipientStates.length ? (
              <div className="recipient-states">
                {recipientStates.map(([state, count]) => (
                  <div key={state}>
                    {statusTag(state)}
                    <strong>{count}</strong>
                  </div>
                ))}
              </div>
            ) : (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="暂无收件人级记录"
              />
            )}
          </Card>
        </Col>
      </Row>
    </div>
  );
}

function AccessAnalysis({ data }: { data: Summary }) {
  return (
    <div className="insights">
      <Row gutter={[12, 12]}>
        <Col xs={24} lg={14}>
          <Card size="small" title="文件访问趋势">
            <Line
              data={data.trend.flatMap((row) => [
                { date: row.date, metric: "GET 访问", count: row.views },
                { date: row.date, metric: "独立 IP", count: row.unique_ips },
              ])}
              xField="date"
              axis={dateAxis}
              yField="count"
              colorField="metric"
              tooltip={{
                items: [
                  (row: { metric: string; count: number }) => ({
                    name: row.metric,
                    value: `${row.count} ${row.metric === "独立 IP" ? "个" : "次"}`,
                  }),
                ],
              }}
              height={240}
              scale={{ color: { range: colors } }}
            />
          </Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card size="small" title="浏览器分布">
            {data.browsers.length ? (
              <Pie
                data={data.browsers}
                angleField="requests"
                colorField="browser"
                tooltip={{
                  title: () => "浏览器",
                  items: [
                    (row: { browser: string; requests: number }) => ({
                      name: row.browser,
                      value: `${row.requests} 次`,
                    }),
                  ],
                }}
                innerRadius={0.6}
                label={false}
                height={240}
                scale={{ color: { range: colors } }}
              />
            ) : (
              <Empty
                image={Empty.PRESENTED_IMAGE_SIMPLE}
                description="暂无访问记录"
              />
            )}
          </Card>
        </Col>
      </Row>
      <Row gutter={[12, 12]}>
        <Col xs={24} lg={14}>
          <Card size="small" title="热门报纸（GET）">
            <Table
              size="small"
              rowKey="date"
              dataSource={data.popular}
              pagination={false}
              columns={[
                {
                  title: "报纸日期",
                  dataIndex: "date",
                  render: (date: string) => (
                    <Link to={`/archive/${date}`}>{date}</Link>
                  ),
                },
                { title: "访问", dataIndex: "requests" },
                {
                  title: "整文件读取估算",
                  dataIndex: "get_bytes",
                  render: bytes,
                },
              ]}
            />
          </Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card size="small" title="活跃账号">
            <Table
              size="small"
              rowKey={(row) => row.email ?? "anonymous"}
              dataSource={data.readers}
              pagination={false}
              columns={[
                {
                  title: "账号",
                  render: (_, row) => (
                    <Tooltip title={row.email}>
                      <span>{row.nickname || row.email || "访客（合计）"}</span>
                    </Tooltip>
                  ),
                  ellipsis: true,
                },
                { title: "访问", dataIndex: "requests", width: 70 },
              ]}
            />
          </Card>
        </Col>
      </Row>
      <Card size="small" title="访问资源类型">
        <Table
          size="small"
          rowKey="type"
          dataSource={data.access_types}
          pagination={false}
          columns={[
            { title: "类型", dataIndex: "type" },
            { title: "GET 次数", dataIndex: "requests" },
            { title: "整文件读取估算", dataIndex: "get_bytes", render: bytes },
          ]}
        />
      </Card>
      <AccessLogs
        key={`${data.period_start}/${data.period_end}`}
        start={data.period_start}
        end={data.period_end}
      />
    </div>
  );
}

function CostAnalysis({
  data,
  costs,
  onSave,
  loading,
}: {
  data: Summary;
  costs: Costs;
  onSave: (value: Costs) => void;
  loading: boolean;
}) {
  const estimate = data.cost_estimate;
  return (
    <div className="insights">
      <Card size="small" title="估算参数">
        <Text type="secondary">
          填写实际资源包和可用免费额度；默认为 0，不预设您拥有哪种方案。
        </Text>
        <Form
          layout="vertical"
          initialValues={costs}
          onFinish={(values) =>
            onSave(
              Object.fromEntries(
                Object.keys(emptyCosts).map((key) => [key, values[key] ?? 0]),
              ) as Costs,
            )
          }
        >
          <Row gutter={16}>
            {[
              ["package_gb", "标准存储资源包（GiB）"],
              ["package_yearly_price", "资源包年费用（元）"],
              ["free_standard_gb", "标准存储免费额度（GiB）"],
              ["free_outbound_gb", "每月公网流出免费额度（GiB）"],
            ].map(([name, label]) => (
              <Col xs={24} sm={12} xl={6} key={name}>
                <Form.Item name={name} label={label}>
                  <InputNumber
                    min={0}
                    max={1_000_000}
                    aria-label={label}
                    style={{ width: "100%" }}
                  />
                </Form.Item>
              </Col>
            ))}
          </Row>
          <Button htmlType="submit" type="primary" loading={loading}>
            应用估算参数
          </Button>
        </Form>
      </Card>
      <Row gutter={[12, 12]}>
        <Col xs={12} lg={6}>
          <Metric
            title="容量／月（免费额度后）"
            value={money(estimate.capacity_per_month)}
            note="当前文件清单折算月费"
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="资源包方案／月"
            value={money(estimate.capacity_with_package_per_month)}
            note={`含 ${money(estimate.package_purchase_per_month)} 资源包摊销`}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="期间取回费估算"
            value={money(estimate.retrieval_in_period, 4)}
            note="GET 整文件大小 · 非实测流量"
          />
        </Col>
        <Col xs={12} lg={6}>
          <Metric
            title="期间公网流出估算"
            value={money(estimate.outbound_in_period, 4)}
            note={`读取请求费 ${money(estimate.requests_in_period, 4)}`}
          />
        </Col>
      </Row>
      {costs.package_gb > 0 && (
        <Card size="small" title="标准资源包使用估算">
          <Progress
            percent={Number((estimate.package_usage_percent ?? 0).toFixed(1))}
            strokeColor={colors[0]}
          />
          <div className="inline-metrics">
            <span>抵扣 {estimate.package_covered_gib.toFixed(2)} GiB</span>
            <span>剩余 {estimate.package_unused_gib.toFixed(2)} GiB</span>
            <span>
              容量抵扣 {money(estimate.package_capacity_saved_per_month)}/月
            </span>
            <span>
              按近期均值约可新增 {estimate.package_remaining_days ?? "—"} 天
            </span>
          </div>
        </Card>
      )}
      <Card size="small" title="当前容量费明细（元／月）">
        <Table
          size="small"
          rowKey="storage_class"
          dataSource={data.storage}
          pagination={false}
          scroll={{ x: 720 }}
          columns={[
            {
              title: "存储类型",
              dataIndex: "storage_class",
              render: storageName,
            },
            { title: "计费容量", dataIndex: "billable_bytes", render: bytes },
            {
              title: "单价／GiB／月",
              dataIndex: "unit_price",
              render: (v: number) => money(v, 3),
            },
            {
              title: "目录原价",
              dataIndex: "capacity_cost",
              render: (v: number) => money(v, 4),
            },
            {
              title: "免费额度后",
              dataIndex: "after_free_cost",
              render: (v: number) => money(v, 4),
            },
            {
              title: "资源包抵扣后",
              dataIndex: "after_package_cost",
              render: (v: number) => money(v, 4),
            },
          ]}
        />
      </Card>
      <Card size="small" title="所选期间访问费估算（按自然月分组）">
        <Table
          size="small"
          rowKey="month"
          dataSource={data.access_months}
          pagination={false}
          scroll={{ x: 600 }}
          columns={[
            { title: "月份", dataIndex: "month" },
            { title: "请求", dataIndex: "requests" },
            { title: "整文件读取估算", dataIndex: "get_bytes", render: bytes },
            {
              title: "取回",
              dataIndex: "retrieval_cost",
              render: (v: number) => money(v, 4),
            },
            {
              title: "公网流出",
              dataIndex: "outbound_cost",
              render: (v: number) => money(v, 4),
            },
            {
              title: "读取请求",
              dataIndex: "request_cost",
              render: (v: number) => money(v, 4),
            },
          ]}
        />
        {data.unpriced_get_bytes > 0 && (
          <Alert
            type="warning"
            title={`${bytes(data.unpriced_get_bytes)} 的读取尚无适用取回单价，未包含在取回估算中。`}
          />
        )}
      </Card>
    </div>
  );
}

type LogFilters = {
  start: string;
  end: string;
  issue_date?: string;
  search?: string;
  method?: string;
  storage_class?: string;
};
function AccessLogs({ start, end }: { start: string; end: string }) {
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState<LogFilters>({ start, end });
  const [form] = Form.useForm();
  const params = new URLSearchParams({
    offset: String((page - 1) * 8),
    limit: "8",
  });
  Object.entries(filters).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  const { data, error } = useQuery(
    apiQuery<{
      total: number;
      items: {
        id: number;
        accessed_at: string;
        date: string;
        object_key: string;
        size_bytes: number;
        email: string | null;
        ip_address: string;
        method: string;
        storage_class: string;
        user_agent: string | null;
        referer: string | null;
      }[];
    }>(`/admin/access-logs?${params}`),
  );
  return (
    <Card
      size="small"
      title="访问明细"
      extra={<Text type="secondary">共 {data?.total ?? 0} 条</Text>}
    >
      <Form
        form={form}
        layout="inline"
        initialValues={{ start, end }}
        className="log-filters"
        onFinish={(values) => {
          setPage(1);
          setFilters(values);
        }}
      >
        <Form.Item name="start">
          <Input type="date" aria-label="访问开始日期" />
        </Form.Item>
        <Form.Item name="end">
          <Input type="date" aria-label="访问结束日期" />
        </Form.Item>
        <Form.Item name="issue_date">
          <Input type="date" aria-label="报纸日期筛选" />
        </Form.Item>
        <Form.Item name="search">
          <Input placeholder="邮箱或 IP" aria-label="邮箱或 IP" allowClear />
        </Form.Item>
        <Form.Item name="method">
          <Select
            placeholder="请求方式"
            aria-label="请求方式"
            allowClear
            style={{ width: 120 }}
            options={["GET", "HEAD"].map((value) => ({ value, label: value }))}
          />
        </Form.Item>
        <Form.Item name="storage_class">
          <Select
            placeholder="存储类型"
            aria-label="存储类型"
            allowClear
            style={{ width: 140 }}
            options={["Standard", "IA", "Archive", "ColdArchive"].map(
              (value) => ({ value, label: storageName(value) }),
            )}
          />
        </Form.Item>
        <Form.Item>
          <Space>
            <Button htmlType="submit" type="primary">
              筛选
            </Button>
            <Button
              onClick={() => {
                form.resetFields();
                setFilters({ start, end });
                setPage(1);
              }}
            >
              重置
            </Button>
          </Space>
        </Form.Item>
      </Form>
      {error && <Alert type="error" title={error.message} />}
      <Table
        size="small"
        rowKey="id"
        loading={!data && !error}
        dataSource={data?.items}
        scroll={{ x: 850 }}
        pagination={{
          current: page,
          pageSize: 8,
          total: data?.total,
          showSizeChanger: false,
          onChange: setPage,
        }}
        expandable={{
          expandedRowRender: (row) => (
            <Descriptions
              size="small"
              column={1}
              items={[
                {
                  key: "file",
                  label: "文件路径",
                  children: row.object_key,
                },
                {
                  key: "size",
                  label: "文件大小",
                  children: bytes(row.size_bytes),
                },
                {
                  key: "agent",
                  label: "浏览器标识",
                  children: row.user_agent || "未记录",
                },
                {
                  key: "referer",
                  label: "来源页面",
                  children: row.referer || "未记录",
                },
              ]}
            />
          ),
        }}
        columns={[
          {
            title: "访问时间（北京时间）",
            dataIndex: "accessed_at",
            render: dateTime,
          },
          {
            title: "报纸日期",
            dataIndex: "date",
            render: (date: string) => (
              <Link to={`/archive/${date}`}>{date}</Link>
            ),
          },
          {
            title: "访问文件",
            dataIndex: "object_key",
            render: (key: string) => {
              const filename = key.split("/").pop() ?? key;
              const imageNames: Record<string, string> = {
                "01-frontpage.png": "首页图",
                "02-highlights.png": "要点图",
                "03-commentary.png": "评论图",
              };
              const label = key.endsWith(".pdf")
                ? "PDF"
                : key.endsWith(".zip")
                  ? "ZIP"
                  : (imageNames[filename] ?? filename);
              return <Tooltip title={key}>{label}</Tooltip>;
            },
          },
          {
            title: "账号",
            dataIndex: "email",
            render: (v: string | null) => v || "访客",
            ellipsis: true,
          },
          { title: "IP", dataIndex: "ip_address" },
          { title: "方式", dataIndex: "method" },
          {
            title: "存储类型",
            dataIndex: "storage_class",
            render: storageName,
          },
        ]}
      />
    </Card>
  );
}
