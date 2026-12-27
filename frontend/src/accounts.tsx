import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Alert, App, Button, Card, Form, Input, Typography } from "antd";
import { api } from "./api";
import { clearSession, queryClient } from "./queries";
import { useTurnstile } from "./turnstile";

const passwordRules = [
  { required: true, message: "请输入新密码" },
  { min: 15, message: "新密码至少需要 15 个字符" },
  { max: 256, message: "新密码不能超过 256 个字符" },
];

export function ForgotPassword() {
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  const challenge = useTurnstile("password_reset");
  return (
    <Card className="account-card">
      <Typography.Title level={2}>忘记密码</Typography.Title>
      <Form
        layout="vertical"
        onFinish={async (values) => {
          if (!challenge.ready) return;
          setBusy(true);
          try {
            await api("/auth/password-reset", {
              method: "POST",
              body: JSON.stringify({
                ...values,
                turnstile_token: challenge.token,
              }),
            });
            message.success("如果该邮箱已注册，将收到重置密码邮件");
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
          <Input autoComplete="email" maxLength={320} />
        </Form.Item>
        {challenge.widget}
        <Button
          htmlType="submit"
          type="primary"
          loading={busy}
          disabled={!challenge.ready}
        >
          发送重置邮件
        </Button>
      </Form>
      <Link to="/login">返回登录</Link>
    </Card>
  );
}

export function ResetPassword() {
  const { message } = App.useApp();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
  return (
    <Card className="account-card">
      <Typography.Title level={2}>重置密码</Typography.Title>
      <Form
        layout="vertical"
        onFinish={async ({ new_password }) => {
          setBusy(true);
          try {
            await api("/auth/password-reset/confirm", {
              method: "POST",
              body: JSON.stringify({ token, new_password }),
            });
            await clearSession();
            message.success("密码已重置，请重新登录");
            window.history.replaceState(null, "", "/reset-password");
            navigate("/login");
          } catch (e) {
            message.error((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <Form.Item label="新密码" name="new_password" rules={passwordRules}>
          <Input.Password autoComplete="new-password" maxLength={256} />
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
          <Input.Password autoComplete="new-password" maxLength={256} />
        </Form.Item>
        <Button
          htmlType="submit"
          type="primary"
          loading={busy}
          disabled={!token}
        >
          重置密码
        </Button>
      </Form>
    </Card>
  );
}

export function ChangeEmail() {
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  return (
    <Card title="修改邮箱" className="admin-section">
      <Form
        name="change-email"
        layout="vertical"
        onFinish={async (values) => {
          setBusy(true);
          try {
            await api("/auth/email-change", {
              method: "POST",
              body: JSON.stringify(values),
            });
            message.success("确认邮件已发送，请在新邮箱中完成验证");
          } catch (e) {
            message.error((e as Error).message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <Form.Item
          label="新邮箱"
          name="email"
          rules={[{ required: true, type: "email" }]}
        >
          <Input autoComplete="email" maxLength={320} />
        </Form.Item>
        <Form.Item
          label="当前密码"
          name="current_password"
          rules={[{ required: true }]}
        >
          <Input.Password autoComplete="current-password" />
        </Form.Item>
        <Button htmlType="submit" loading={busy}>
          验证新邮箱
        </Button>
      </Form>
    </Card>
  );
}

export function ConfirmEmail() {
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
  return (
    <Card className="account-card">
      <Typography.Title level={2}>确认修改邮箱</Typography.Title>
      {done ? (
        <>
          <Typography.Paragraph>
            邮箱已更新，请用新邮箱重新登录。
          </Typography.Paragraph>
          <a href="/login">前往登录</a>
        </>
      ) : (
        <Button
          type="primary"
          loading={busy}
          disabled={!token}
          onClick={async () => {
            setBusy(true);
            try {
              await api("/auth/email-change/confirm", {
                method: "POST",
                body: JSON.stringify({ token }),
              });
              await clearSession();
              window.history.replaceState(null, "", "/confirm-email");
              setDone(true);
            } catch (e) {
              message.error((e as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          确认使用新邮箱
        </Button>
      )}
    </Card>
  );
}

export function VerificationNotice({ email }: { email: string }) {
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  const challenge = useTurnstile("resend_verification");
  return (
    <Alert
      type="info"
      showIcon
      title="请验证邮箱后开启邮件订阅"
      className="verification-notice"
      description={challenge.widget}
      action={
        <Button
          loading={busy}
          disabled={!challenge.ready}
          onClick={async () => {
            if (!challenge.ready) return;
            setBusy(true);
            try {
              await api("/auth/resend-verification", {
                method: "POST",
                body: JSON.stringify({
                  email,
                  turnstile_token: challenge.token,
                }),
              });
              message.success("验证邮件已安排发送，请检查收件箱");
            } catch (e) {
              message.error((e as Error).message);
            } finally {
              challenge.reset();
              setBusy(false);
            }
          }}
        >
          重新发送验证邮件
        </Button>
      }
    />
  );
}

export function VerifyEmail() {
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
  return (
    <Card className="account-card">
      <Typography.Title level={2}>验证邮箱</Typography.Title>
      {done ? (
        <>
          <Typography.Paragraph>
            邮箱验证完成，可以登录管理订阅。
          </Typography.Paragraph>
          <a href="/profile">前往个人页面</a>
        </>
      ) : (
        <Button
          type="primary"
          loading={busy}
          disabled={!token}
          onClick={async () => {
            setBusy(true);
            try {
              await api("/auth/verify-email", {
                method: "POST",
                body: JSON.stringify({ token }),
              });
              await queryClient.invalidateQueries({ queryKey: ["/me"] });
              window.history.replaceState(null, "", "/verify-email");
              setDone(true);
            } catch (e) {
              message.error((e as Error).message);
            } finally {
              setBusy(false);
            }
          }}
        >
          确认验证邮箱
        </Button>
      )}
    </Card>
  );
}
