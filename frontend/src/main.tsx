import React, { lazy, Suspense, useState } from "react";
import { QueryClientProvider, useQuery } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  Link,
  Route,
  Routes,
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  ConfigProvider,
  DatePicker,
  Empty,
  Form,
  Input,
  Row,
  Skeleton,
  Space,
  Switch,
  Tabs,
  Typography,
} from "antd";
import zhCN from "antd/locale/zh_CN";
import dayjs from "dayjs";
import "dayjs/locale/zh-cn";
import "./style.css";
import { api, ApiError } from "./api";
import { apiQuery, clearSession, queryClient } from "./queries";
import { useTurnstile } from "./turnstile";
import {
  ChangeEmail,
  ConfirmEmail,
  ForgotPassword,
  ResetPassword,
  VerifyEmail,
  VerificationNotice,
} from "./accounts";

const Admin = lazy(() =>
  import("./admin").then((module) => ({ default: module.Admin })),
);
const IssueFiles = lazy(() =>
  import("./admin").then((module) => ({ default: module.IssueFiles })),
);

dayjs.locale("zh-cn");

const { Title, Text } = Typography;
type User = {
  email: string;
  nickname: string | null;
  is_admin: boolean;
  email_subscribed: boolean;
  email_verified: boolean;
};
type Issue = { date: string; page_count: number; has_pdf: boolean };
type Detail = Issue & {
  public_pdf: boolean;
  html_url: string;
  digest: {
    highlights: {
      title: string;
      paragraphs: string[];
      sources: { title: string; url: string }[];
    }[];
    commentary: { title: string; point: string; url: string }[];
  } | null;
  pages: {
    page_number: number;
    title: string;
    articles: { id: number; title: string; html_url: string }[];
  }[];
};

function Archive() {
  const [search, setSearch] = useSearchParams();
  const [monthPickerOpen, setMonthPickerOpen] = useState(false);
  const today = new Date().toLocaleDateString("sv-SE", {
    timeZone: "Asia/Shanghai",
  });
  const currentMonth = today.slice(0, 7);
  const requested = search.get("month") ?? currentMonth;
  const month = /^[1-9]\d{3}-(0[1-9]|1[0-2])$/.test(requested)
    ? requested
    : currentMonth;
  const first = dayjs(`${month}-01`);
  const end = first.endOf("month").format("YYYY-MM-DD");
  const offset = (first.day() + 6) % 7;
  const days = first.daysInMonth();
  const cells = Math.ceil((offset + days) / 7) * 7;
  const { data, error } = useQuery({
    ...apiQuery<{ total: number; items: Issue[] }>(
      `/issues?start=${month}-01&end=${end}&limit=31`,
    ),
    staleTime: 10 * 60_000,
  });
  const issues = new Map(data?.items.map((issue) => [issue.date, issue]));
  function changeMonth(amount: number) {
    setSearch({ month: first.add(amount, "month").format("YYYY-MM") });
  }
  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">人民日报电子版</span>
          <Title level={1}>每日报纸 · 持续存档</Title>
          <Text>按日期查阅人民日报版面与文章目录</Text>
        </div>
      </div>
      <section className="archive-calendar" aria-label="报纸存档日历">
        <div className="calendar-toolbar">
          <div>
            <Title level={2}>
              {month.slice(0, 4)}年{Number(month.slice(5))}月
            </Title>
          </div>
          <div className="calendar-controls">
            <Button onClick={() => changeMonth(-1)}>上一月</Button>
            <DatePicker
              picker="month"
              open={monthPickerOpen}
              onOpenChange={setMonthPickerOpen}
              aria-label="选择月份"
              value={dayjs(`${month}-01`)}
              format="YYYY年MM月"
              allowClear={false}
              inputReadOnly
              renderExtraFooter={() => (
                <Button
                  type="link"
                  block
                  onClick={() => {
                    setSearch({ month: currentMonth });
                    setMonthPickerOpen(false);
                  }}
                >
                  本月
                </Button>
              )}
              onChange={(value) => {
                if (value) setSearch({ month: value.format("YYYY-MM") });
              }}
            />
            <Button
              onClick={() => changeMonth(1)}
              disabled={month >= currentMonth}
            >
              下一月
            </Button>
          </div>
        </div>
        {error ? (
          <Alert type="error" title={error.message} showIcon />
        ) : !data ? (
          <Skeleton active />
        ) : (
          <>
            <div className="calendar-weekdays" aria-hidden="true">
              {["一", "二", "三", "四", "五", "六", "日"].map((day) => (
                <span key={day}>周{day}</span>
              ))}
            </div>
            <ol className="calendar-grid">
              {Array.from({ length: cells }, (_, index) => {
                const day = index - offset + 1;
                if (day < 1 || day > days) {
                  return <li key={index} aria-hidden="true" />;
                }
                const date = `${month}-${String(day).padStart(2, "0")}`;
                const issue = issues.get(date);
                const future = date > today;
                const className =
                  "calendar-day" +
                  (issue ? " available" : " unavailable") +
                  (date === today ? " today" : "");
                const content = (
                  <>
                    <span className="calendar-date">{day}</span>
                    <span className="calendar-status">
                      {issue ? `${issue.page_count} 版` : future ? "—" : "暂无"}
                    </span>
                  </>
                );
                return (
                  <li key={index}>
                    {issue ? (
                      <Link
                        to={`/archive/${date}`}
                        className={className}
                        aria-label={`${date}，${issue.page_count} 版，${issue.has_pdf ? "PDF 已存档" : "目录已存档"}，查看当期`}
                        aria-current={date === today ? "date" : undefined}
                      >
                        {content}
                      </Link>
                    ) : (
                      <div
                        className={className}
                        aria-label={`${date}，${future ? "未来日期" : "暂无存档"}`}
                      >
                        {content}
                      </div>
                    )}
                  </li>
                );
              })}
            </ol>
          </>
        )}
      </section>
    </>
  );
}

function IssuePage({ user }: { user: User | null }) {
  const { date } = useParams();
  const issue = useQuery({
    ...apiQuery<Detail>(`/issues/${date}`),
    staleTime: 10 * 60_000,
  });
  const pictures = useQuery({
    ...apiQuery<string[]>(`/issues/${date}/images`),
    staleTime: 10 * 60_000,
  });
  const data = issue.data;
  const images = pictures.data ?? [];
  const error = issue.error || pictures.error;
  if (error) return <Alert type="error" title={error.message} showIcon />;
  if (!data) return <Skeleton active />;
  return (
    <>
      <Link to={`/?month=${data.date.slice(0, 7)}`}>← 返回存档</Link>
      <div className="page-heading">
        <div>
          <Title level={1}>{data.date}</Title>
          <Text>人民日报 · 今日 {data.page_count} 版</Text>
        </div>
        <a href={data.html_url} target="_blank" rel="noreferrer">
          来源网页 ↗
        </a>
      </div>
      <Tabs
        defaultActiveKey="toc"
        items={[
          {
            key: "toc",
            label: "版面目录",
            children: (
              <div className="toc">
                {data.pages.map((page) => (
                  <section key={page.page_number}>
                    <Title level={4}>
                      第{String(page.page_number).padStart(2, "0")}版 ·{" "}
                      {page.title.replace(/^第\s*\d+\s*版\s*[:：]\s*/, "")}
                    </Title>
                    {!page.articles.length && (
                      <Text type="secondary">暂无文章目录</Text>
                    )}
                    {page.articles.map((article) => (
                      <a
                        key={article.id}
                        href={article.html_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        {article.title || "无标题条目"}
                        <span>↗</span>
                      </a>
                    ))}
                  </section>
                ))}
              </div>
            ),
          },
          ...(data.digest
            ? [
                {
                  key: "digest",
                  label: "完整摘要",
                  children: (
                    <div className="digest-content">
                      <Title level={3}>今日要点</Title>
                      {data.digest.highlights.map((item, index) => (
                        <section key={index}>
                          <Title level={4}>{item.title}</Title>
                          {item.paragraphs.map((paragraph, i) => (
                            <p key={i}>{paragraph}</p>
                          ))}
                          <Space wrap>
                            {item.sources.map((source) => (
                              <a
                                key={source.url}
                                href={source.url}
                                target="_blank"
                                rel="noreferrer"
                              >
                                {source.title} ↗
                              </a>
                            ))}
                          </Space>
                        </section>
                      ))}
                      {data.digest.commentary.length > 0 && (
                        <Title level={3}>评论风向</Title>
                      )}
                      {data.digest.commentary.map((item, index) => (
                        <section key={index}>
                          <Title level={4}>
                            <a href={item.url} target="_blank" rel="noreferrer">
                              {item.title} ↗
                            </a>
                          </Title>
                          <p>{item.point}</p>
                        </section>
                      ))}
                    </div>
                  ),
                },
              ]
            : []),
          ...(data.has_pdf
            ? [
                {
                  key: "pdf",
                  label: "报纸阅读",
                  children:
                    user || data.public_pdf ? (
                      <iframe
                        className="pdf-viewer"
                        title={`${data.date} 人民日报`}
                        src={`/api/issues/${date}/pdf`}
                      />
                    ) : (
                      <Alert
                        type="info"
                        title="登录后可阅读全部历史 PDF"
                        action={
                          <Link to={`/login?next=/archive/${date}`}>
                            前往登录
                          </Link>
                        }
                      />
                    ),
                },
              ]
            : []),
          ...(user?.is_admin && date
            ? [
                {
                  key: "files",
                  label: "存档文件",
                  children: (
                    <Suspense fallback={<Skeleton active />}>
                      <IssueFiles date={date} />
                    </Suspense>
                  ),
                },
              ]
            : []),
          ...(images.length
            ? [
                {
                  key: "images",
                  label: "图片",
                  children: (
                    <div className="images">
                      {images.map((name) => (
                        <img
                          key={name}
                          alt={
                            (
                              {
                                frontpage: "头版",
                                highlights: "要点",
                                commentary: "评论",
                              } as Record<string, string>
                            )[name] ?? name
                          }
                          src={`/api/issues/${date}/images/${name}`}
                        />
                      ))}
                    </div>
                  ),
                },
              ]
            : []),
        ]}
      />
    </>
  );
}

function LoginPage({ setUser }: { setUser: (user: User | null) => void }) {
  const { message } = App.useApp();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const challenge = useTurnstile("login");
  const location = useLocation();
  const next = new URLSearchParams(location.search).get("next") ?? "";
  const destination =
    next === "/profile/unsubscribe" ||
    /^\/archive\/\d{4}-\d{2}-\d{2}(?:\/pdf)?$/.test(next)
      ? next
      : "/profile";
  return (
    <Card className="account-card">
      <Title level={2}>登录账号</Title>
      <Text>管理个人资料和邮件订阅</Text>
      <Form
        layout="vertical"
        onFinish={async (values) => {
          if (!challenge.ready) return;
          setBusy(true);
          try {
            const user = await api<User>("/auth/login", {
              method: "POST",
              body: JSON.stringify({
                ...values,
                turnstile_token: challenge.token,
              }),
            });
            await clearSession();
            setUser(user);
            if (destination.endsWith("/pdf")) {
              window.location.replace(destination);
            } else {
              navigate(destination, { replace: true });
            }
          } catch (e) {
            message.error((e as Error).message);
          } finally {
            challenge.reset();
            setBusy(false);
          }
        }}
      >
        <Form.Item
          label="邮箱"
          name="email"
          rules={[{ required: true, type: "email" }]}
        >
          <Input autoComplete="username" />
        </Form.Item>
        <Form.Item label="密码" name="password" rules={[{ required: true }]}>
          <Input.Password autoComplete="current-password" />
        </Form.Item>
        {challenge.widget}
        <Button
          type="primary"
          htmlType="submit"
          loading={busy}
          disabled={!challenge.ready}
          block
        >
          登录
        </Button>
      </Form>
      <Space direction="vertical">
        <Link to="/register">还没有账号？注册账号</Link>
        <Link to="/forgot-password">忘记密码？</Link>
      </Space>
    </Card>
  );
}

function RegisterPage() {
  const { message } = App.useApp();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const challenge = useTurnstile("register");
  return (
    <Card className="account-card">
      <Title level={2}>注册账号</Title>
      <Text>创建账号，管理个人资料和邮件订阅</Text>
      <Form
        layout="vertical"
        onFinish={async ({ email, password }) => {
          if (!challenge.ready) return;
          setBusy(true);
          try {
            await api("/auth/register", {
              method: "POST",
              body: JSON.stringify({
                email,
                password,
                turnstile_token: challenge.token,
              }),
            });
            message.success("注册成功，请在邮箱中完成验证");
            navigate("/login");
          } catch (e) {
            message.error((e as Error).message);
          } finally {
            challenge.reset();
            setBusy(false);
          }
        }}
      >
        <Form.Item
          label="邮箱"
          name="email"
          rules={[{ required: true, type: "email" }]}
        >
          <Input maxLength={320} autoComplete="username" />
        </Form.Item>
        <Form.Item
          label="密码"
          name="password"
          rules={[
            { required: true, message: "请输入密码" },
            { min: 15, message: "密码至少需要 15 个字符" },
            { max: 256, message: "密码不能超过 256 个字符" },
          ]}
        >
          <Input.Password maxLength={256} autoComplete="new-password" />
        </Form.Item>
        <Form.Item
          label="确认密码"
          name="confirm_password"
          dependencies={["password"]}
          rules={[
            { required: true, message: "请再次输入密码" },
            ({ getFieldValue }) => ({
              validator(_, value) {
                return !value || value === getFieldValue("password")
                  ? Promise.resolve()
                  : Promise.reject(new Error("两次输入的密码不一致"));
              },
            }),
          ]}
        >
          <Input.Password maxLength={256} autoComplete="new-password" />
        </Form.Item>
        {challenge.widget}
        <Button
          type="primary"
          htmlType="submit"
          loading={busy}
          disabled={!challenge.ready}
          block
        >
          注册
        </Button>
      </Form>
      <Link to="/login">已有账号？前往登录</Link>
    </Card>
  );
}

function ProfilePage({
  user,
  setUser,
}: {
  user: User | null;
  setUser: (user: User | null) => void;
}) {
  const { message } = App.useApp();
  const navigate = useNavigate();
  if (!user)
    return (
      <Empty description="请先登录">
        <Link to="/login">前往登录</Link>
      </Empty>
    );
  return (
    <>
      <Title level={1}>个人页面</Title>
      {!user.email_verified && <VerificationNotice email={user.email} />}
      <Row gutter={[24, 24]}>
        <Col xs={24} lg={12}>
          <Card title="账号资料与订阅">
            <Text>登录邮箱：{user.email}</Text>
            <Form
              name="profile"
              layout="vertical"
              initialValues={user}
              onFinish={async (values) => {
                try {
                  const updated = await api<User>("/me", {
                    method: "PATCH",
                    body: JSON.stringify(values),
                  });
                  await queryClient.cancelQueries({ queryKey: ["/me"] });
                  setUser(updated);
                  void queryClient.invalidateQueries({
                    predicate: (query) =>
                      ["/admin/users", "/admin/dashboard"].includes(
                        String(query.queryKey[0]),
                      ),
                  });
                  message.success("已保存");
                } catch (e) {
                  message.error((e as Error).message);
                }
              }}
            >
              <Form.Item label="昵称" name="nickname">
                <Input maxLength={80} autoComplete="nickname" />
              </Form.Item>
              <Form.Item
                label="接收每日邮件"
                name="email_subscribed"
                valuePropName="checked"
              >
                <Switch
                  disabled={!user.email_verified && !user.email_subscribed}
                />
              </Form.Item>
              <Button htmlType="submit" type="primary">
                保存设置
              </Button>
            </Form>
          </Card>
        </Col>
        <Col xs={24} lg={12}>
          <Card title="修改密码">
            <Form
              name="change-password"
              layout="vertical"
              onFinish={async (values) => {
                try {
                  await api("/me/password", {
                    method: "POST",
                    body: JSON.stringify({
                      current_password: values.current_password,
                      new_password: values.new_password,
                    }),
                  });
                  await clearSession();
                  message.success("密码已更新，请重新登录");
                  navigate("/login");
                } catch (e) {
                  message.error((e as Error).message);
                }
              }}
            >
              <Form.Item
                label="当前密码"
                name="current_password"
                rules={[{ required: true }]}
              >
                <Input.Password autoComplete="current-password" />
              </Form.Item>
              <Form.Item
                label="新密码"
                name="new_password"
                rules={[
                  { required: true, message: "请输入新密码" },
                  { min: 15, message: "新密码至少需要 15 个字符" },
                  { max: 256, message: "新密码不能超过 256 个字符" },
                ]}
              >
                <Input.Password maxLength={256} autoComplete="new-password" />
              </Form.Item>
              <Form.Item
                label="确认新密码"
                name="confirm_password"
                dependencies={["new_password"]}
                rules={[
                  { required: true, message: "请再次输入新密码" },
                  ({ getFieldValue }) => ({
                    validator(_, value) {
                      return !value || value === getFieldValue("new_password")
                        ? Promise.resolve()
                        : Promise.reject(new Error("两次输入的密码不一致"));
                    },
                  }),
                ]}
              >
                <Input.Password maxLength={256} autoComplete="new-password" />
              </Form.Item>
              <Button htmlType="submit">更新密码</Button>
            </Form>
          </Card>
        </Col>
      </Row>
      <ChangeEmail />
    </>
  );
}

function UnsubscribePage({
  user,
  setUser,
}: {
  user: User | null;
  setUser: (user: User | null) => void;
}) {
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  return (
    <Card className="account-card">
      <Title level={2}>退订每日邮件</Title>
      {!user ? (
        <>
          <Typography.Paragraph>
            请先登录账号，再确认退订人民日报每日邮件。
          </Typography.Paragraph>
          <Link to="/login?next=/profile/unsubscribe">登录后退订</Link>
        </>
      ) : (
        <>
          <Typography.Paragraph>当前账号：{user.email}</Typography.Paragraph>
          {user.email_subscribed ? (
            <>
              <Typography.Paragraph>
                退订后将不再接收人民日报每日邮件，您仍可使用账号浏览存档。
              </Typography.Paragraph>
              <Space>
                <Button
                  type="primary"
                  loading={busy}
                  onClick={async () => {
                    setBusy(true);
                    try {
                      const updated = await api<User>("/me/unsubscribe", {
                        method: "POST",
                      });
                      await queryClient.cancelQueries({ queryKey: ["/me"] });
                      setUser(updated);
                      void queryClient.invalidateQueries({
                        predicate: (query) =>
                          ["/admin/users", "/admin/dashboard"].includes(
                            String(query.queryKey[0]),
                          ),
                      });
                      message.success("已退订每日邮件");
                    } catch (error) {
                      if (error instanceof ApiError && error.status === 401) {
                        await clearSession();
                      }
                      message.error((error as Error).message);
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  确认退订
                </Button>
                <Link to="/profile">返回个人页面</Link>
              </Space>
            </>
          ) : (
            <>
              <Alert type="success" title="当前未订阅每日邮件" showIcon />
              <Typography.Paragraph>
                如需重新订阅，可在<Link to="/profile">个人页面</Link>开启。
              </Typography.Paragraph>
            </>
          )}
        </>
      )}
    </Card>
  );
}

function Shell() {
  const { data: user, isPending } = useQuery({
    ...apiQuery<User | null>("/me"),
    queryFn: async ({ signal }) => {
      try {
        return await api<User>("/me", { signal });
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null;
        throw error;
      }
    },
  });
  const setUser = (user: User | null) =>
    queryClient.setQueryData(["/me"], user);
  return (
    <>
      <header>
        <Link className="brand" to="/">
          人民日报<span>数字存档</span>
        </Link>
        <nav>
          <Link to="/">存档阅读</Link>
          {user ? (
            <>
              {user.is_admin && <Link to="/admin">管理后台</Link>}
              <Link to="/profile">{user.nickname || "个人页面"}</Link>
              <Button
                type="text"
                onClick={async () => {
                  await api("/auth/logout", { method: "POST" });
                  await clearSession();
                }}
              >
                退出
              </Button>
            </>
          ) : (
            <Link to="/login">登录</Link>
          )}
        </nav>
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Archive />} />
          <Route
            path="/archive/:date"
            element={<IssuePage user={user ?? null} />}
          />
          <Route path="/login" element={<LoginPage setUser={setUser} />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          <Route path="/confirm-email" element={<ConfirmEmail />} />
          <Route path="/verify-email" element={<VerifyEmail />} />
          <Route
            path="/admin/*"
            element={
              isPending ? (
                <Skeleton active />
              ) : user?.is_admin ? (
                <Suspense fallback={<Skeleton active />}>
                  <Admin />
                </Suspense>
              ) : (
                <Empty description="需要管理员登录" />
              )
            }
          />
          <Route
            path="/profile/unsubscribe"
            element={
              isPending ? (
                <Skeleton active />
              ) : (
                <UnsubscribePage user={user ?? null} setUser={setUser} />
              )
            }
          />
          <Route
            path="/profile"
            element={<ProfilePage user={user ?? null} setUser={setUser} />}
          />
          <Route
            path="*"
            element={
              <Empty description="页面不存在">
                <Link to="/">返回首页</Link>
              </Empty>
            }
          />
        </Routes>
      </main>
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <ConfigProvider
        locale={zhCN}
        theme={{
          token: {
            colorPrimary: "#B91C1C",
            colorLink: "#B91C1C",
            colorBorder: "#8C8C8C",
            controlHeight: 44,
            colorText: "#262626",
            colorTextSecondary: "#666666",
            colorBgLayout: "#FAF8F5",
            borderRadius: 6,
            fontFamily:
              '"Noto Sans CJK SC", "Source Han Sans SC", "PingFang SC", sans-serif',
          },
        }}
      >
        <App>
          <BrowserRouter>
            <Shell />
          </BrowserRouter>
        </App>
      </ConfigProvider>
    </QueryClientProvider>
  </React.StrictMode>,
);
