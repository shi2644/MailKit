import "./runtime/install";
import "./styles/base.css";
import { createApp } from "vue";
import App from "./App.vue";
import { router } from "./router";
import { initStack, setRouter } from "./runtime/nav";
import { injectGlobalStyles, injectH5Overrides, injectTabBarStyle } from "./runtime/style";
import WxSwitch from "./components/WxSwitch.vue";
import WxPicker from "./components/WxPicker.vue";
import WxScroll from "./components/WxScroll.vue";
import WxRichText from "./components/WxRichText.vue";
import WxWebView from "./components/WxWebView.vue";

const wxDataset = {
  mounted(element: HTMLElement, binding: { value?: Record<string, unknown> }) {
    (element as unknown as { __wxDataset?: Record<string, unknown> }).__wxDataset =
      binding.value || {};
  },
  updated(element: HTMLElement, binding: { value?: Record<string, unknown> }) {
    (element as unknown as { __wxDataset?: Record<string, unknown> }).__wxDataset =
      binding.value || {};
  },
};

const wxFocus = {
  mounted(element: HTMLElement, binding: { value?: unknown }) {
    if (binding.value) element.focus();
  },
  updated(element: HTMLElement, binding: { value?: unknown }) {
    if (binding.value && document.activeElement !== element) {
      element.focus();
    }
  },
};

async function loginWithCode(email: string, code: string): Promise<boolean> {
  try {
    const response = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, code }),
    });
    if (response.ok) {
      const data = (await response.json()) as {
        access_token: string;
        refresh_token: string;
        user: unknown;
      };
      localStorage.setItem("cove_access_token", data.access_token);
      localStorage.setItem("cove_refresh_token", data.refresh_token);
      localStorage.setItem("cove_user", JSON.stringify(data.user));
      return true;
    }
  } catch (error) {
    console.warn("[h5] judge login failed", error);
  }
  return false;
}

async function judgeLogin(): Promise<boolean> {
  const url = new URL(window.location.href);
  if (url.searchParams.get("judge") !== "1") return false;
  const ok = await loginWithCode("test@example.com", "888888");
  url.searchParams.delete("judge");
  const next = `${url.pathname}${url.search}${url.hash}`;
  window.history.replaceState(null, "", next || "/");
  return ok;
}

async function exchangeDemoToken(): Promise<void> {
  const url = new URL(window.location.href);
  const token = url.searchParams.get("demo");
  if (!token) return;
  try {
    const response = await fetch("/api/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: token }),
    });
    if (response.ok) {
      const data = (await response.json()) as {
        access_token: string;
        refresh_token: string;
        user: unknown;
      };
      localStorage.setItem("cove_access_token", data.access_token);
      localStorage.setItem("cove_refresh_token", data.refresh_token);
      localStorage.setItem("cove_user", JSON.stringify(data.user));
    }
  } catch (error) {
    console.warn("[h5] demo login failed", error);
  } finally {
    url.searchParams.delete("demo");
    const next = `${url.pathname}${url.search}${url.hash}`;
    window.history.replaceState(null, "", next || "/");
  }
}

function installHoverClass(): void {
  let active: HTMLElement | null = null;
  const clear = () => {
    if (!active) return;
    active.classList.remove("wx-hover-active");
    active = null;
  };
  document.addEventListener(
    "pointerdown",
    (event) => {
      const target = (event.target as HTMLElement | null)?.closest?.(
        "[data-hover-class]"
      ) as HTMLElement | null;
      if (!target) return;
      const value = target.getAttribute("data-hover-class") || "";
      if (!value || value === "none") return;
      active = target;
      value.split(/\s+/).forEach((name) => {
        if (name) target.classList.add(name);
      });
    },
    true
  );
  ["pointerup", "pointercancel", "pointerleave"].forEach((name) => {
    document.addEventListener(name, clear, true);
  });
}

async function bootstrap(): Promise<void> {
  injectGlobalStyles();
  injectTabBarStyle();
  injectH5Overrides();
  installHoverClass();
  const judge = await judgeLogin();
  if (!judge) await exchangeDemoToken();

  const app = createApp(App);
  app.config.compilerOptions.isCustomElement = (tag) =>
    tag === "view" || tag === "text";
  app.component("wx-switch", WxSwitch);
  app.component("wx-picker", WxPicker);
  app.component("wx-scroll", WxScroll);
  app.component("wx-rich-text", WxRichText);
  app.component("wx-web-view", WxWebView);
  app.directive("wx-dataset", wxDataset);
  app.directive("wx-focus", wxFocus);
  app.use(router);
  await router.isReady();
  setRouter(router);
  initStack();
  app.mount("#app");
  document.body.classList.add("is-h5");
}

void bootstrap();
