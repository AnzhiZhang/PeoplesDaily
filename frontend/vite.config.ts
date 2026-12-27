import { defineConfig } from "vite";

export default defineConfig({
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "^/archive/\\d{4}-\\d{2}-\\d{2}/pdf(?:[/?]|$)": "http://127.0.0.1:8000",
    },
  },
});
