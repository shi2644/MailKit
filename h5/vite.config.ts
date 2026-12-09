import { fileURLToPath, URL } from "node:url";
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

const H5_DIR = fileURLToPath(new URL(".", import.meta.url));
const REPO_DIR = fileURLToPath(new URL("..", import.meta.url));

/**
 * 小程序页面均以 `Page({ ... })` 声明。这里只在构建期把页面模块改成
 * `export default ({ ... })`，源码本身保持只读，不做任何改动。
 */
function miniPageModule() {
  return {
    name: "mini-page-module",
    enforce: "pre" as const,
    transform(code: string, id: string) {
      if (!id.includes("/miniprogram/pages/") || !id.endsWith("/index.ts")) {
        return null;
      }
      return code.replace(/^Page\s*\(/m, "export default (");
    },
  };
}

/** 把小程序 config.ts 指向 H5 的同源 /api。 */
function miniConfigShim() {
  return {
    name: "mini-config-shim",
    enforce: "pre" as const,
    load(id: string) {
      if (id.replace(/\\/g, "/").endsWith("/miniprogram/config.ts")) {
        return [
          'export const BASE_URL = "/api";',
          "export const REQUEST_TIMEOUT_MS = 20000;",
          "export const WEBVIEW_WHITELIST_HOSTS = [];",
        ].join("\n");
      }
      return null;
    },
  };
}

export default defineConfig({
  root: H5_DIR,
  plugins: [miniPageModule(), miniConfigShim(), vue()],
  resolve: {
    alias: {
      vue: "vue/dist/vue.esm-bundler.js",
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  server: {
    port: 5173,
    host: "0.0.0.0",
    fs: { allow: [REPO_DIR] },
    proxy: {
      "/api": {
        target: process.env.H5_API_TARGET || "http://127.0.0.1:8000",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    sourcemap: false,
  },
});
