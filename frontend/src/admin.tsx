import { useEffect, useState } from "react";
import { Link, NavLink, Route, Routes } from "react-router-dom";
import { Column, Line } from "@ant-design/charts";
import {
  Alert,
  App,
  Button,
  Card,
  Checkbox,
  Col,
  Descriptions,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Row,
  Select,
  Skeleton,
  Space,
  Statistic,
  Switch,
  Table,
  Tag,
  Typography,
} from "antd";
import { api } from "./api";
import { useQuery } from "@tanstack/react-query";
import { apiQuery, queryClient } from "./queries";

const { Title, Text, Paragraph } = Typography;
const statusNames: Record<string, string> = {
  queued: "排队中",
  running: "执行中",
  retry_wait: "等待重试",
  completed: "已完成",
  failed: "失败",
  cancelled: "已取消",
  pending: "待发送",
  sending: "发送中",
  sent: "已发送",
  unknown: "待核对",
};
const statusTag = (status: string) => (
  <Tag
    color={
      status === "failed" || status === "unknown"
        ? "red"
        : status === "completed" || status === "sent"
          ? "green"
          : "default"
    }
  >
    {statusNames[status] || status}
  </Tag>
);
const storageNames: Record<string, string> = {
  Standard: "标准存储",
  IA: "低频访问",
  Archive: "归档存储",
  ColdArchive: "冷归档存储",
};
const storageName = (value: string | null) =>
  value ? storageNames[value] || value : "—";
const stepNames: Record<string, string> = {
  download: "下载报纸",
  digest: "生成摘要",
  images: "生成图片",
  oss: "上传报纸",
  oss_images: "上传图片",
  email: "邮件发布",
  telegram: "Telegram 发布",
  x: "X 发布",
};
const channelNames: Record<string, string> = {
  email: "邮件",
  telegram: "Telegram",
  x: "X",
};
const gib = (value: number) => (value / 1024 ** 3).toFixed(2);

type Summary = {
  issues: number;
  recent_issues: {
    date: string;
    page_count: number;
    complete: boolean;
    missing: number;
    images_enabled: boolean;
  }[];
  files: number;
  capacity_bytes: number;
  users: number;
  subscribers: number;
  requests: number;
  get_bytes_estimate: number;
  runs: Record<string, number>;
  days: number;
  storage: { storage_class: string; bytes: number; files: number }[];
  trend: { date: string; requests: number }[];
  popular: { date: string; requests: number }[];
  browsers: { browser: string; requests: number }[];
  projections: { years: number; gib: number }[];
  storage_comparisons: {
    storage_class: string;
    capacity_cost: number;
    minimum_days: number;
    minimum_capacity_cost: number;
    early_delete_cost: number;
    put_cost: number;
  }[];
  cost_estimate: Record<string, number | string>;
  limitations: string[];
};

function Dashboard() {
  const { data, error } = useQuery({
    ...apiQuery<Summary>("/admin/dashboard"),
    refetchInterval: 30_000,
  });
  if (error) return <Alert type="error" title={error.message} />;
  if (!data) return <Skeleton active />;
  return (
    <>
      <Title level={2}>概览</Title>
      <Row gutter={[20, 20]}>
        {[
          ["存档期数", data.issues],
          ["文件容量 GiB", gib(data.capacity_bytes)],
          ["近30天访问", data.requests],
          ["邮件订阅", data.subscribers],
        ].map(([title, value]) => (
          <Col xs={24} sm={12} lg={6} key={title}>
            <Card>
              <Statistic title={title} value={value} />
            </Card>
          </Col>
        ))}
        <Col xs={24} lg={12}>
          <Card title="执行状态">
            {Object.entries(data.runs).length ? (
              Object.entries(data.runs).map(([status, count]) => (
                <Paragraph key={status}>
                  {statusTag(status)} {count}
                </Paragraph>
              ))
            ) : (
              <Text type="secondary">暂无执行记录</Text>
            )}
            <Link to="/admin/scheduler">管理任务 →</Link>
          </Card>
        </Col>
        <Col xs={24} lg={12}>
          <Card title="存储容量">
            <Table
              rowKey="storage_class"
              dataSource={data.storage}
              pagination={false}
              columns={[
                {
                  title: "存储类型",
                  dataIndex: "storage_class",
                  render: storageName,
                },
                { title: "文件数", dataIndex: "files" },
                { title: "容量 GiB", dataIndex: "bytes", render: gib },
              ]}
            />
          </Card>
        </Col>
      </Row>
      <Card title="费用摘要（估算）" className="admin-section">
        <Descriptions
          column={{ xs: 1, sm: 2 }}
          items={[
            {
              key: "capacity",
              label: "按量容量每月成本",
              children: `¥${data.cost_estimate.capacity_per_month}`,
            },
            {
              key: "access",
              label: "近30天访问成本",
              children: `¥${(
                Number(data.cost_estimate.outbound_in_period) +
                Number(data.cost_estimate.retrieval_in_period) +
                Number(data.cost_estimate.requests_in_period)
              ).toFixed(4)}`,
            },
          ]}
        />
        <Link to="/admin/analytics">查看估算范围与存储方案 →</Link>
      </Card>
      <Card title="最近存档" className="admin-section">
        <Table
          rowKey="date"
          dataSource={data.recent_issues}
          pagination={false}
          scroll={{ x: 560 }}
          columns={[
            {
              title: "日期",
              dataIndex: "date",
              render: (date: string) => (
                <Link to={`/archive/${date}`}>{date}</Link>
              ),
            },
            { title: "版数", dataIndex: "page_count" },
            {
              title: "文件登记",
              render: (_, item) => (
                <Tag color={item.complete ? "green" : "orange"}>
                  {item.complete ? "完整" : `缺少或异常 ${item.missing} 项`}
                </Tag>
              ),
            },
            {
              title: "图片",
              dataIndex: "images_enabled",
              render: (enabled: boolean) => (enabled ? "已生成" : "未启用"),
            },
          ]}
        />
        <Text type="secondary">远端文件状态需通过任务管理页面校验。</Text>
      </Card>
      <Card title="近30天访问趋势" className="admin-section">
        {data.trend.length ? (
          <Line
            data={data.trend}
            xField="date"
            yField="requests"
            height={260}
            colorField={() => "访问次数"}
            scale={{ color: { range: ["#B91C1C"] } }}
          />
        ) : (
          <Text type="secondary">暂无访问记录</Text>
        )}
      </Card>
    </>
  );
}

function Analytics() {
  const [days, setDays] = useState(30);
  const [storageDays, setStorageDays] = useState(30);
  const { data, error } = useQuery(
    apiQuery<Summary>(
      `/admin/analytics?days=${days}&storage_days=${storageDays}`,
    ),
  );
  if (error) return <Alert type="error" title={error.message} />;
  return (
    <>
      <div className="page-heading">
        <Title level={2}>统计分析</Title>
        <Select
          value={days}
          onChange={setDays}
          options={[7, 30, 90, 365].map((value) => ({
            value,
            label: `最近 ${value} 天`,
          }))}
        />
      </div>
      {!data ? (
        <Skeleton active />
      ) : (
        <>
          <Card title="访问趋势">
            {data.trend.length ? (
              <Line
                data={data.trend}
                xField="date"
                yField="requests"
                colorField={() => "访问次数"}
                height={280}
              />
            ) : (
              <Text>暂无访问记录</Text>
            )}
          </Card>
          <Row gutter={[20, 20]} className="admin-section">
            <Col xs={24} lg={12}>
              <Card title="热门报纸">
                <Table
                  rowKey="date"
                  dataSource={data.popular}
                  pagination={false}
                  columns={[
                    {
                      title: "日期",
                      dataIndex: "date",
                      render: (date: string) => (
                        <Link to={`/archive/${date}`}>{date}</Link>
                      ),
                    },
                    { title: "访问次数", dataIndex: "requests" },
                  ]}
                />
              </Card>
            </Col>
            <Col xs={24} lg={12}>
              <Card title="容量预测 GiB">
                <Column
                  data={data.projections.map((item) => ({
                    ...item,
                    period: `${item.years} 年后`,
                  }))}
                  xField="period"
                  yField="gib"
                  colorField={() => "存储容量（GiB）"}
                  height={280}
                />
              </Card>
            </Col>
          </Row>
          <Card title="费用估算（人民币）" className="admin-section">
            <Descriptions
              column={{ xs: 1, sm: 2 }}
              items={[
                {
                  key: "capacity",
                  label: "按量容量／月",
                  children: `¥${data.cost_estimate.capacity_per_month}`,
                },
                {
                  key: "package",
                  label:
                    `${data.cost_estimate.standard_package_gb} GB 年包方案` +
                    `（¥${data.cost_estimate.standard_package_price_per_year}/年）`,
                  children:
                    `¥${data.cost_estimate.capacity_with_package_per_month}/月` +
                    "（含资源包摊销及超额容量）",
                },
                {
                  key: "traffic",
                  label: "所选期间公网流出",
                  children: `¥${data.cost_estimate.outbound_in_period}`,
                },
                {
                  key: "retrieval",
                  label: "所选期间数据取回",
                  children: `¥${data.cost_estimate.retrieval_in_period}`,
                },
                {
                  key: "requests",
                  label: "所选期间读取请求",
                  children: `¥${data.cost_estimate.requests_in_period}`,
                },
                {
                  key: "double",
                  label: "访问翻倍时公网流出",
                  children: `¥${data.cost_estimate.double_access_outbound}`,
                },
              ]}
            />
            <Space className="admin-section" wrap>
              <Text>假设全量文件重新存入，存放</Text>
              <InputNumber
                aria-label="方案存放天数"
                min={0}
                max={3650}
                precision={0}
                value={storageDays}
                onChange={(value) => setStorageDays(value ?? 30)}
              />
              <Text>天后删除或转换类型</Text>
            </Space>
            <Table
              rowKey="storage_class"
              pagination={false}
              scroll={{ x: 900 }}
              dataSource={data.storage_comparisons}
              columns={[
                {
                  title: "全量文件存储方案",
                  dataIndex: "storage_class",
                  render: storageName,
                },
                {
                  title: "原价容量成本／月",
                  dataIndex: "capacity_cost",
                  render: (value: number) => `¥${value.toFixed(2)}`,
                },
                { title: "最短存储期（天）", dataIndex: "minimum_days" },
                {
                  title: "最短期容量成本",
                  dataIndex: "minimum_capacity_cost",
                  render: (value: number) => `¥${value.toFixed(2)}`,
                },
                {
                  title: "提前删除补足费用",
                  dataIndex: "early_delete_cost",
                  render: (value: number) => `¥${value.toFixed(2)}`,
                },
                {
                  title: "全量上传请求",
                  dataIndex: "put_cost",
                  render: (value: number) => `¥${value.toFixed(4)}`,
                },
              ]}
            />
            <Alert
              className="admin-section"
              type="info"
              title="估算范围"
              description={data.limitations.map((item) => (
                <Paragraph key={item}>{item}</Paragraph>
              ))}
            />
          </Card>
        </>
      )}
      <AccessLogs />
    </>
  );
}

type Run = {
  id: number;
  date: string;
  status: string;
  mode: string;
  attempts: number;
  max_attempts: number;
  error: string | null;
  options: Record<string, unknown>;
};
type Step = {
  id: number;
  name: string;
  status: string;
  attempt: number;
  error: string | null;
  log: string | null;
};
type RunDetail = Run & { steps: Step[] };

function TaskDetail({ id }: { id: number }) {
  const { data, error } = useQuery({
    ...apiQuery<RunDetail>(`/admin/runs/${id}`),
    refetchInterval: (query) =>
      query.state.data &&
      ["queued", "running", "retry_wait"].includes(query.state.data.status)
        ? 5000
        : false,
  });
  useEffect(() => {
    if (data && ["completed", "failed", "cancelled"].includes(data.status)) {
      void queryClient.invalidateQueries({
        predicate: (query) =>
          String(query.queryKey[0]).startsWith("/issues") ||
          String(query.queryKey[0]).startsWith("/admin/issues") ||
          ["/admin/dashboard", "/admin/analytics"].includes(
            String(query.queryKey[0]),
          ),
      });
    }
  }, [data?.status, data?.date]);
  if (error) return <Alert type="error" title={error.message} />;
  if (!data) return <Skeleton active />;
  return (
    <>
      <Paragraph>
        {data.date} {statusTag(data.status)}
      </Paragraph>
      <Paragraph type="secondary">
        执行步骤：
        {data.mode === "verify"
          ? "校验已有结果"
          : Array.isArray(data.options.steps)
            ? ["download", ...data.options.steps]
                .map((name: string) => stepNames[name] || name)
                .join("、")
            : "按全局配置"}
      </Paragraph>
      {data.error && <Alert type="error" title={data.error} />}
      <Table
        rowKey="id"
        dataSource={data.steps}
        pagination={false}
        columns={[
          {
            title: "步骤",
            dataIndex: "name",
            render: (name: string) => stepNames[name] || name,
          },
          { title: "尝试", dataIndex: "attempt" },
          { title: "状态", dataIndex: "status", render: statusTag },
          { title: "错误", dataIndex: "error" },
        ]}
        expandable={{
          expandedRowRender: (step) => (
            <pre className="task-log">{step.log || "暂无日志"}</pre>
          ),
        }}
      />
    </>
  );
}

function Publications() {
  const { message, modal } = App.useApp();
  const [date, setDate] = useState("");
  const { data: records, refetch } = useQuery({
    ...apiQuery<
      { channel: string; status: string; results: Record<string, unknown> }[]
    >(`/admin/issues/${date}/publications`),
    enabled: false,
  });
  const [edit, setEdit] = useState<string | null>(null);
  const [form] = Form.useForm();
  async function load() {
    try {
      await refetch({ throwOnError: true });
    } catch (e) {
      message.error((e as Error).message);
    }
  }
  return (
    <Card title="发布结果核对" className="admin-section">
      <Space wrap>
        <Input
          type="date"
          value={date}
          onChange={(e) => {
            setDate(e.target.value);
            setEdit(null);
          }}
        />
        <Button disabled={!date} onClick={load}>
          查询
        </Button>
      </Space>
      <Table
        rowKey="channel"
        dataSource={records ?? []}
        pagination={false}
        columns={[
          {
            title: "渠道",
            dataIndex: "channel",
            render: (name: string) => channelNames[name] || name,
          },
          { title: "状态", dataIndex: "status", render: statusTag },
          {
            title: "结果",
            dataIndex: "results",
            render: (value) => (
              <pre className="task-log">{JSON.stringify(value, null, 2)}</pre>
            ),
          },
          {
            title: "操作",
            render: (_, record) => (
              <Button
                onClick={() => {
                  setEdit(record.channel);
                  form.setFieldsValue({
                    status: record.status === "sent" ? "sent" : "pending",
                    results: JSON.stringify(record.results, null, 2),
                  });
                }}
              >
                人工核对
              </Button>
            ),
          },
        ]}
      />
      <Modal
        open={edit !== null}
        title="核对外部发布结果"
        onCancel={() => setEdit(null)}
        onOk={() => form.submit()}
      >
        <Alert
          type="warning"
          title="先在目标平台确认实际结果。标记待发送可能导致重复投递。"
        />
        <Form
          form={form}
          layout="vertical"
          onFinish={(values) => {
            let results: unknown;
            try {
              results = JSON.parse(values.results);
            } catch {
              message.error("结果必须是有效 JSON");
              return;
            }
            modal.confirm({
              title: "已核对目标平台的实际投递结果？",
              onOk: async () => {
                try {
                  await api(
                    `/admin/issues/${date}/publications/${edit}/reconcile`,
                    {
                      method: "POST",
                      body: JSON.stringify({
                        status: values.status,
                        results,
                        confirm: true,
                      }),
                    },
                  );
                  setEdit(null);
                  void queryClient.invalidateQueries({
                    predicate: (query) =>
                      String(query.queryKey[0]).startsWith("/admin/runs"),
                  });
                  await load();
                  message.success("已更新核对结果");
                } catch (e) {
                  message.error((e as Error).message);
                }
              },
            });
          }}
        >
          <Form.Item label="状态" name="status" rules={[{ required: true }]}>
            <Select
              options={[
                { value: "sent", label: "已发送" },
                { value: "pending", label: "待发送／继续" },
              ]}
            />
          </Form.Item>
          <Form.Item
            label="发送进度与平台消息编号"
            name="results"
            rules={[{ required: true }]}
          >
            <Input.TextArea rows={8} />
          </Form.Item>
        </Form>
      </Modal>
    </Card>
  );
}

function Scheduler() {
  const { message, modal } = App.useApp();
  const [page, setPage] = useState(1);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [status, setStatus] = useState<string>();
  const [detail, setDetail] = useState<number | null>(null);
  const { data, error } = useQuery({
    ...apiQuery<{ total: number; items: Run[] }>(
      `/admin/runs?offset=${(page - 1) * 20}&limit=20${start ? `&start=${start}` : ""}${end ? `&end=${end}` : ""}${status ? `&status=${status}` : ""}`,
    ),
    refetchInterval: (query) =>
      query.state.data?.items.some((run) =>
        ["queued", "running", "retry_wait"].includes(run.status),
      )
        ? 5000
        : 30_000,
  });
  const schedule = useQuery(
    apiQuery<{
      schedule_enabled: boolean;
      steps: string[];
      channels: string[];
    }>("/admin/scheduler"),
  );
  const [busy, setBusy] = useState(false);
  const [form] = Form.useForm();
  const mode = Form.useWatch("mode", form) || "missing";
  const selected = (Form.useWatch("steps", form) || []) as string[];
  const verifying = mode === "verify";
  useEffect(() => {
    if (schedule.data && form.getFieldValue("steps") === undefined) {
      form.setFieldsValue({
        steps: schedule.data.steps.includes("oss") ? ["oss"] : [],
      });
    }
  }, [schedule.data, form]);
  async function create(values: Record<string, unknown>) {
    setBusy(true);
    try {
      const result = await api<{ id: number }>("/admin/runs", {
        method: "POST",
        body: JSON.stringify({ ...values, steps: values.steps ?? [] }),
      });
      message.success("任务已加入队列");
      setDetail(result.id);
      await queryClient.invalidateQueries({
        predicate: (query) =>
          String(query.queryKey[0]).startsWith("/admin/runs") ||
          ["/admin/dashboard", "/admin/analytics"].includes(
            String(query.queryKey[0]),
          ),
      });
    } catch (e) {
      message.error((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function action(id: number, name: string) {
    try {
      await api(`/admin/runs/${id}/${name}`, { method: "POST" });
      await queryClient.invalidateQueries({
        predicate: (query) =>
          String(query.queryKey[0]).startsWith("/admin/runs") ||
          ["/admin/dashboard", "/admin/analytics"].includes(
            String(query.queryKey[0]),
          ),
      });
    } catch (e) {
      message.error((e as Error).message);
    }
  }
  return (
    <>
      <Title level={2}>任务管理</Title>
      <Alert
        type={schedule.error ? "error" : "info"}
        title={
          schedule.error?.message ||
          (!schedule.data
            ? "正在读取任务计划"
            : schedule.data.schedule_enabled
              ? "每日 06:00（北京时间）自动执行"
              : "自动计划已关闭，仍可手动执行任务")
        }
      />
      <Card title="手动抓取与补抓" className="admin-section">
        <Form
          form={form}
          layout="vertical"
          initialValues={{
            mode: "missing",
            publish: [],
            regenerate: [],
            max_attempts: 3,
            republish: false,
          }}
          onValuesChange={(changed) => {
            if (changed.mode === "verify") {
              form.setFieldsValue({
                steps: [],
                regenerate: [],
                publish: [],
                republish: false,
              });
            } else if (changed.steps) {
              const steps = (changed.steps as string[]).filter(
                (step) => step !== "images" || changed.steps.includes("digest"),
              );
              form.setFieldsValue({
                steps,
                regenerate: (form.getFieldValue("regenerate") || []).filter(
                  (step: string) => step === "download" || steps.includes(step),
                ),
              });
            }
          }}
          onFinish={(values) => {
            const replacing =
              values.mode === "replace" ||
              values.regenerate.length > 0 ||
              values.republish;
            modal.confirm({
              title: `确认创建 ${values.date} 的任务？`,
              content: replacing
                ? "已成功的结果可能被替换；重新发布可能产生新消息。"
                : values.publish.length
                  ? "任务将按所选步骤执行，并向选中的渠道发布。"
                  : "任务将按所选步骤执行，不发布渠道消息。",
              okText: "确认创建",
              cancelText: "取消",
              onOk: () => create({ ...values, confirm: true }),
            });
          }}
        >
          <Row gutter={20}>
            <Col xs={24} sm={8}>
              <Form.Item
                label="报纸日期"
                name="date"
                rules={[{ required: true }]}
              >
                <Input type="date" />
              </Form.Item>
            </Col>
            <Col xs={24} sm={8}>
              <Form.Item label="处理方式" name="mode">
                <Select
                  options={[
                    { value: "missing", label: "补齐缺失" },
                    { value: "verify", label: "校验已有结果" },
                    { value: "replace", label: "替换存档" },
                  ]}
                />
              </Form.Item>
            </Col>
            <Col xs={24} sm={8}>
              <Form.Item label="最多尝试次数" name="max_attempts">
                <InputNumber min={1} max={10} />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item
            label="执行步骤"
            name="steps"
            extra="始终抓取报纸；未选择的后续步骤不会执行。"
          >
            <Checkbox.Group
              disabled={verifying}
              options={[
                {
                  value: "digest",
                  label: "生成摘要",
                  disabled: !schedule.data?.steps.includes("digest"),
                },
                {
                  value: "images",
                  label: "生成图片",
                  disabled:
                    !schedule.data?.steps.includes("images") ||
                    !selected.includes("digest"),
                },
                {
                  value: "oss",
                  label: "上传 OSS",
                  disabled: !schedule.data?.steps.includes("oss"),
                },
              ]}
            />
          </Form.Item>
          <Form.Item label="重新生成" name="regenerate">
            <Checkbox.Group
              options={[
                { value: "download", label: "重新下载", disabled: verifying },
                {
                  value: "digest",
                  label: "重新生成摘要",
                  disabled: verifying || !selected.includes("digest"),
                },
                {
                  value: "images",
                  label: "重新生成图片",
                  disabled: verifying || !selected.includes("images"),
                },
              ]}
            />
          </Form.Item>
          <Form.Item label="发布渠道" name="publish">
            <Checkbox.Group
              options={[
                {
                  value: "email",
                  label: "邮件",
                  disabled:
                    verifying || !schedule.data?.channels.includes("email"),
                },
                {
                  value: "telegram",
                  label: "Telegram",
                  disabled:
                    verifying || !schedule.data?.channels.includes("telegram"),
                },
                {
                  value: "x",
                  label: "X",
                  disabled: verifying || !schedule.data?.channels.includes("x"),
                },
              ]}
            />
          </Form.Item>
          <Form.Item name="republish" valuePropName="checked">
            <Checkbox disabled={verifying}>重新发布已成功渠道</Checkbox>
          </Form.Item>
          <Button
            type="primary"
            htmlType="submit"
            loading={busy}
            disabled={!schedule.data}
          >
            创建任务
          </Button>
        </Form>
      </Card>
      {error && <Alert type="error" title={error.message} />}
      <Card title="执行记录" className="admin-section">
        <Space wrap className="archive-filter">
          <Input
            type="date"
            aria-label="报纸开始日期"
            value={start}
            onChange={(e) => {
              setPage(1);
              setStart(e.target.value);
            }}
          />
          <Text>至</Text>
          <Input
            type="date"
            aria-label="报纸结束日期"
            value={end}
            onChange={(e) => {
              setPage(1);
              setEnd(e.target.value);
            }}
          />
          <Select
            aria-label="执行状态"
            placeholder="全部状态"
            allowClear
            value={status}
            style={{ minWidth: 140 }}
            options={[
              "queued",
              "running",
              "retry_wait",
              "completed",
              "failed",
              "cancelled",
            ].map((value) => ({ value, label: statusNames[value] }))}
            onChange={(value) => {
              setPage(1);
              setStatus(value);
            }}
          />
          <Button
            onClick={() => {
              setPage(1);
              setStart("");
              setEnd("");
              setStatus(undefined);
            }}
          >
            清除筛选
          </Button>
        </Space>
        <Table
          rowKey="id"
          loading={!data}
          dataSource={data?.items}
          scroll={{ x: 800 }}
          pagination={{
            current: page,
            pageSize: 20,
            showSizeChanger: false,
            total: data?.total,
            onChange: setPage,
          }}
          columns={[
            { title: "日期", dataIndex: "date" },
            { title: "状态", dataIndex: "status", render: statusTag },
            {
              title: "尝试",
              render: (_, run: Run) => `${run.attempts}/${run.max_attempts}`,
            },
            { title: "错误", dataIndex: "error" },
            {
              title: "操作",
              render: (_, run: Run) => (
                <Space>
                  <Button onClick={() => setDetail(run.id)}>详情</Button>
                  {["queued", "running", "retry_wait"].includes(run.status) ? (
                    <Popconfirm
                      title="确认取消此任务？"
                      onConfirm={() => action(run.id, "cancel")}
                      okText="确认取消"
                      cancelText="返回"
                    >
                      <Button>取消</Button>
                    </Popconfirm>
                  ) : ["failed", "cancelled"].includes(run.status) ? (
                    <Popconfirm
                      title="确认重试此任务？"
                      description="将按原任务配置创建新的执行任务。"
                      onConfirm={() => action(run.id, "retry")}
                      okText="确认重试"
                      cancelText="返回"
                    >
                      <Button disabled={!schedule.data}>重试</Button>
                    </Popconfirm>
                  ) : null}
                </Space>
              ),
            },
          ]}
        />
      </Card>
      <Modal
        title="任务详情"
        open={detail !== null}
        onCancel={() => setDetail(null)}
        footer={null}
        width={960}
      >
        {detail !== null && <TaskDetail key={detail} id={detail} />}
      </Modal>
      <Publications />
    </>
  );
}

type Account = {
  id: number;
  email: string;
  nickname: string | null;
  is_admin: boolean;
  is_active: boolean;
  email_subscribed: boolean;
  email_verified: boolean;
};
function Users() {
  const { message } = App.useApp();
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const path = `/admin/users?offset=${(page - 1) * 20}&limit=20&search=${encodeURIComponent(search)}`;
  const { data, error } = useQuery(
    apiQuery<{ total: number; items: Account[] }>(path),
  );
  async function update(account: Account, key: keyof Account, value: boolean) {
    try {
      const changed = await api<Account>(`/admin/users/${account.id}`, {
        method: "PATCH",
        body: JSON.stringify({ ...account, [key]: value }),
      });
      await queryClient.cancelQueries({ queryKey: ["/admin/users"] });
      queryClient.setQueriesData<{ total: number; items: Account[] }>(
        { queryKey: ["/admin/users"] },
        (previous) =>
          previous && {
            ...previous,
            items: previous.items.map((item) =>
              item.id === changed.id ? changed : item,
            ),
          },
      );
      await queryClient.cancelQueries({ queryKey: ["/me"] });
      queryClient.setQueryData<{ id: number } | null>(["/me"], (current) =>
        current?.id === changed.id ? changed : current,
      );
      await queryClient.invalidateQueries({
        predicate: (query) =>
          ["/admin/dashboard", "/admin/analytics"].includes(
            String(query.queryKey[0]),
          ),
      });
    } catch (e) {
      message.error((e as Error).message);
    }
  }
  return (
    <>
      <div className="page-heading">
        <Title level={2}>用户管理</Title>
        <Input.Search
          placeholder="搜索邮箱"
          onSearch={(value) => {
            setPage(1);
            setSearch(value);
          }}
          allowClear
          style={{ maxWidth: 320 }}
        />
      </div>
      {error && <Alert type="error" title={error.message} />}
      <Card>
        <Table
          rowKey="id"
          loading={!data}
          dataSource={data?.items}
          scroll={{ x: 700 }}
          pagination={{
            current: page,
            pageSize: 20,
            total: data?.total,
            onChange: setPage,
          }}
          columns={[
            { title: "邮箱", dataIndex: "email" },
            { title: "昵称", dataIndex: "nickname" },
            {
              title: "邮箱验证",
              dataIndex: "email_verified",
              render: (value: boolean) => (
                <Tag color={value ? "green" : "default"}>
                  {value ? "已验证" : "待验证"}
                </Tag>
              ),
            },
            ...(
              [
                ["is_active", "启用"],
                ["is_admin", "管理员"],
                ["email_subscribed", "邮件订阅"],
              ] as const
            ).map(([key, title]) => ({
              title,
              dataIndex: key,
              render: (value: boolean, account: Account) => (
                <Switch
                  checked={value}
                  onChange={(value) => void update(account, key, value)}
                  aria-label={`${title} ${account.email}`}
                />
              ),
            })),
          ]}
        />
      </Card>
    </>
  );
}

export function Admin() {
  return (
    <>
      <nav className="admin-nav">
        {[
          ["/admin", "概览"],
          ["/admin/analytics", "统计分析"],
          ["/admin/scheduler", "任务管理"],
          ["/admin/users", "用户管理"],
        ].map(([to, label]) => (
          <NavLink key={to} to={to} end={to === "/admin"}>
            {label}
          </NavLink>
        ))}
      </nav>
      <Routes>
        <Route index element={<Dashboard />} />
        <Route path="analytics" element={<Analytics />} />
        <Route path="scheduler" element={<Scheduler />} />
        <Route path="users" element={<Users />} />
        <Route path="*" element={<Alert type="warning" title="页面不存在" />} />
      </Routes>
    </>
  );
}

export function IssueFiles({ date }: { date: string }) {
  const { data, error } = useQuery(
    apiQuery<{
      complete: boolean;
      missing: number;
      images_enabled: boolean;
      unreferenced: { id: number; object_key: string }[];
      items: {
        role: string;
        label: string;
        state: string;
        object_key: string | null;
        size_bytes: number | null;
        storage_class: string | null;
      }[];
    }>(`/admin/issues/${date}/files`),
  );
  if (error) return <Alert type="error" title={error.message} />;
  return (
    <>
      {data && (
        <Alert
          type={data.complete ? "success" : "warning"}
          title={
            data.complete ? "文件登记完整" : `缺少或异常 ${data.missing} 项`
          }
          description={
            "远端完整性可在任务管理页面创建校验任务。" +
            (data.images_enabled ? "" : "本期未启用图片生成。")
          }
        />
      )}
      <Table
        rowKey="role"
        loading={!data}
        dataSource={data?.items || []}
        pagination={false}
        scroll={{ x: 720 }}
        columns={[
          { title: "文件", dataIndex: "label" },
          {
            title: "登记状态",
            dataIndex: "state",
            render: (state: string) => (
              <Tag color={state === "registered" ? "green" : "orange"}>
                {
                  { registered: "已登记", missing: "缺少", invalid: "异常" }[
                    state
                  ]
                }
              </Tag>
            ),
          },
          {
            title: "对象位置",
            dataIndex: "object_key",
            render: (v) => v || "—",
          },
          {
            title: "大小 MiB",
            dataIndex: "size_bytes",
            render: (size: number | null) =>
              size === null ? "—" : (size / 1024 ** 2).toFixed(2),
          },
          {
            title: "存储类型",
            dataIndex: "storage_class",
            render: storageName,
          },
        ]}
      />
      {!!data?.unreferenced.length && (
        <Alert
          type="warning"
          title="存在未引用的文件记录，请核对"
          description={data.unreferenced.map((file) => (
            <Paragraph key={file.id}>{file.object_key}</Paragraph>
          ))}
        />
      )}
    </>
  );
}

function AccessLogs() {
  const [page, setPage] = useState(1);
  const { data, error } = useQuery(
    apiQuery<{
      total: number;
      items: {
        id: number;
        accessed_at: string;
        date: string;
        email: string | null;
        ip_address: string;
        method: string;
        storage_class: string;
        user_agent: string | null;
      }[];
    }>(`/admin/access-logs?offset=${(page - 1) * 20}&limit=20`),
  );
  return (
    <Card title="访问日志" className="admin-section">
      {error && <Alert type="error" title={error.message} />}
      <Table
        rowKey="id"
        loading={!data}
        dataSource={data?.items}
        scroll={{ x: 1000 }}
        pagination={{
          current: page,
          pageSize: 20,
          total: data?.total,
          onChange: setPage,
        }}
        columns={[
          {
            title: "时间",
            dataIndex: "accessed_at",
            render: (value: string) => new Date(value).toLocaleString("zh-CN"),
          },
          { title: "报纸日期", dataIndex: "date" },
          {
            title: "用户",
            dataIndex: "email",
            render: (value: string | null) => value || "访客",
          },
          { title: "IP 地址", dataIndex: "ip_address" },
          { title: "方法", dataIndex: "method" },
          {
            title: "存储类型",
            dataIndex: "storage_class",
            render: storageName,
          },
          { title: "浏览器／客户端", dataIndex: "user_agent", ellipsis: true },
        ]}
      />
    </Card>
  );
}
