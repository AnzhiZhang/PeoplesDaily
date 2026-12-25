import { useEffect, useRef, useState } from "react";
import { Alert, Button } from "antd";
import { api } from "./api";

type Turnstile = {
  render: (container: HTMLElement, options: Record<string, unknown>) => string;
  remove: (id: string) => void;
};

declare global {
  interface Window {
    turnstile?: Turnstile;
  }
}

let scriptPromise: Promise<Turnstile> | undefined;

function loadScript(): Promise<Turnstile> {
  if (window.turnstile) return Promise.resolve(window.turnstile);
  if (!scriptPromise) {
    scriptPromise = new Promise<Turnstile>((resolve, reject) => {
      const script = document.createElement("script");
      const timer = window.setTimeout(fail, 30000);
      function fail() {
        window.clearTimeout(timer);
        script.remove();
        scriptPromise = undefined;
        reject(new Error("人机验证加载失败，请重试"));
      }
      script.src =
        "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
      script.async = true;
      script.onerror = fail;
      script.onload = () => {
        if (!window.turnstile) return fail();
        window.clearTimeout(timer);
        resolve(window.turnstile);
      };
      document.head.appendChild(script);
    });
  }
  return scriptPromise;
}

function TurnstileWidget({
  siteKey,
  action,
  onToken,
}: {
  siteKey: string;
  action: string;
  onToken: (token: string) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    let widget: string | undefined;
    let client: Turnstile | undefined;
    setError("");
    loadScript()
      .then((turnstile) => {
        if (cancelled || !container.current) return;
        client = turnstile;
        widget = turnstile.render(container.current, {
          sitekey: siteKey,
          action,
          size: "flexible",
          callback: (token: string) => {
            onToken(token);
            setError("");
          },
          "expired-callback": () => onToken(""),
          "error-callback": () => {
            onToken("");
            setError("人机验证暂时不可用，请重试");
          },
        });
      })
      .catch(() => {
        if (!cancelled) setError("人机验证加载失败，请重试");
      });
    return () => {
      cancelled = true;
      if (widget !== undefined) client?.remove(widget);
    };
  }, [siteKey, action, onToken, attempt]);
  return (
    <div style={{ marginBottom: 16 }}>
      <div ref={container} />
      {error && (
        <Alert
          type="warning"
          title={error}
          action={
            <Button
              size="small"
              onClick={() => setAttempt((value) => value + 1)}
            >
              重试
            </Button>
          }
        />
      )}
    </div>
  );
}

export function useTurnstile(action: string) {
  const [siteKey, setSiteKey] = useState<string>();
  const [error, setError] = useState("");
  const [token, setToken] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [generation, setGeneration] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setError("");
    api<{ site_key: string }>("/auth/turnstile")
      .then((config) => {
        if (!cancelled) setSiteKey(config.site_key);
      })
      .catch((error: Error) => {
        if (!cancelled) setError(error.message);
      });
    return () => {
      cancelled = true;
    };
  }, [attempt]);
  return {
    token,
    ready: siteKey !== undefined && (!siteKey || !!token),
    reset: () => {
      setToken("");
      setGeneration((value) => value + 1);
    },
    widget: error ? (
      <Alert
        type="warning"
        title={error}
        action={
          <Button size="small" onClick={() => setAttempt((value) => value + 1)}>
            重试
          </Button>
        }
      />
    ) : siteKey ? (
      <TurnstileWidget
        key={generation}
        siteKey={siteKey}
        action={action}
        onToken={setToken}
      />
    ) : null,
  };
}
