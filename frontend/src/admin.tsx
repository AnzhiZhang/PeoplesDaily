import { useEffect, useState } from "react";
import { Link, NavLink, Route, Routes } from "react-router-dom";
import {
  Alert,
  App,
  Button,
  Card,
  Checkbox,
  Col,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Row,
  Select,
  Skeleton,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
} from "antd";
import { api } from "./api";
import { Dashboard, Analytics } from "./analytics";
import {
  statusNames,
  statusTag,
  storageName,
  stepNames,
  channelNames,
} from "./admin-format";
import { useQuery } from "@tanstack/react-query";
import { apiQuery, queryClient } from "./queries";

const { Title, Text, Paragraph } = Typography;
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
            data.complete ? "存档文件齐全" : `缺少或异常 ${data.missing} 项`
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
            title: "状态",
            dataIndex: "state",
            render: (state: string) => (
              <Tag color={state === "registered" ? "green" : "orange"}>
                {
                  { registered: "正常", missing: "缺少", invalid: "异常" }[
                    state
                  ]
                }
              </Tag>
            ),
          },
          {
            title: "存储路径",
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
