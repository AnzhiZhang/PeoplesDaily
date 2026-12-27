export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

const errorMessages: Record<string, string> = {
  "Invalid request origin": "请求来源无效，请刷新页面后重试",
  "Not Found": "请求的内容不存在",
  Unauthorized: "请先登录",
  Forbidden: "没有访问权限",
  "Internal Server Error": "服务暂时不可用，请稍后重试",
};

export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  let response: Response;
  try {
    response = await fetch("/api" + path, {
      ...options,
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-Archive-Request": "1",
        ...options.headers,
      },
    });
  } catch (error) {
    if ((error as Error)?.name === "AbortError") throw error;
    throw new Error("无法连接服务器，请检查网络后重试");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(
      typeof body.detail === "string"
        ? errorMessages[body.detail] || body.detail
        : "请求失败，请稍后再试",
      response.status,
    );
  }
  return response.json();
}
