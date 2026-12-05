import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// 开发时把 /api 代理到后端，浏览器只和 Vite 同源通信，不需要配置 CORS。
// 后端地址可用 VITE_BACKEND_URL 覆盖（默认 http://localhost:8000）。
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  const backend = env.VITE_BACKEND_URL || "http://localhost:8000";
  return {
    plugins: [react()],
    server: {
      port: 5173,
      host: true,
      proxy: {
        "/api": { target: backend, changeOrigin: true },
      },
    },
    preview: {
      port: 4173,
      proxy: {
        "/api": { target: backend, changeOrigin: true },
      },
    },
  };
});
