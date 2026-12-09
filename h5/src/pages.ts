import type { Component } from "vue";
import { compileWxml } from "@/runtime/wxml";
import { createMiniPage } from "@/runtime/page";
import { injectGlobalStyles, injectPageStyle } from "@/runtime/style";

injectGlobalStyles();

const pageModules = import.meta.glob("../../miniprogram/pages/*/index.ts", {
  eager: true,
}) as Record<string, any>;

const pageWxml = import.meta.glob("../../miniprogram/pages/*/index.wxml", {
  eager: true,
  query: "?raw",
  import: "default",
}) as Record<string, string>;

const pageJson = import.meta.glob("../../miniprogram/pages/*/index.json", {
  eager: true,
  query: "?raw",
  import: "default",
}) as Record<string, string>;

function keyFromFile(path: string): string {
  const match = /\/pages\/([^/]+)\//.exec(path);
  return match ? match[1] : "";
}

function findEntry<T>(map: Record<string, T>, key: string, suffix: string): T | undefined {
  return Object.entries(map).find(([path]) =>
    path.replace(/\\/g, "/").includes(`/pages/${key}/${suffix}`)
  )?.[1];
}

export function buildPageComponents(): Record<string, Component> {
  const result: Record<string, Component> = {};

  for (const [modulePath, module] of Object.entries(pageModules)) {
    const key = keyFromFile(modulePath);
    if (!key) continue;
    const options = (module as { default?: Record<string, unknown> }).default;
    const wxml = findEntry(pageWxml, key, "index.wxml");
    if (!options || !wxml) {
      console.warn(`[h5] 跳过页面 ${modulePath}（缺少 Page 导出或 WXML）`);
      continue;
    }
    const compiled = compileWxml(wxml);
    const jsonRaw = findEntry(pageJson, key, "index.json");
    let json: Record<string, any> = {};
    if (jsonRaw) {
      try {
        json = JSON.parse(jsonRaw);
      } catch {
        json = {};
      }
    }

    const hasScreenTitle = /class="[^"]*screen-title/.test(wxml);
    const navTitle =
      hasScreenTitle || !json.navigationBarTitleText
        ? ""
        : `<view class="h5-native-nav__title">${escapeHtml(
            String(json.navigationBarTitleText)
          )}</view>`;
    const nativeNav =
      json.navigationStyle === "custom"
        ? ""
        : `<view class="h5-native-nav">
             <button class="h5-native-nav__back" @click="h5Back">
               <view class="h5-native-nav__chevron"></view>
             </button>
             ${navTitle}
           </view>`;

    const template = `<view class="page-root" data-page="${key}">${nativeNav}${compiled.template}</view>`;
    const component = createMiniPage(key, options, template, compiled.identifiers);
    injectPageStyle(key);
    result[`/pages/${key}/index`] = component;
  }

  return result;
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
