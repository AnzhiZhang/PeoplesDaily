import { Tag } from "antd";

export const statusNames: Record<string, string> = {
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
export const statusTag = (status: string) => (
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
export const storageNames: Record<string, string> = {
  Standard: "标准存储",
  IA: "低频访问",
  Archive: "归档存储",
  ColdArchive: "冷归档存储",
};
export const storageName = (value: string | null) =>
  value ? storageNames[value] || value : "—";
export const stepNames: Record<string, string> = {
  download: "下载报纸",
  digest: "生成摘要",
  images: "生成图片",
  oss: "上传报纸",
  oss_images: "上传图片",
  email: "邮件发布",
  telegram: "Telegram 发布",
  x: "X 发布",
};
export const channelNames: Record<string, string> = {
  email: "邮件",
  telegram: "Telegram",
  x: "X",
};
