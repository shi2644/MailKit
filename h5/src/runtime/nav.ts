import type { Router } from "vue-router";

let router: Router | null = null;
const STACK_KEY = "mailkit_h5_page_stack";

function loadStack(): string[] {
  try {
    const raw = sessionStorage.getItem(STACK_KEY);
    const parsed = raw ? (JSON.parse(raw) as string[]) : [];
    return Array.isArray(parsed) && parsed.length > 0 ? parsed : ["/"];
  } catch {
    return ["/"];
  }
}

let stack: string[] = loadStack();

function persist(): void {
  try {
    sessionStorage.setItem(STACK_KEY, JSON.stringify(stack.slice(-10)));
  } catch {
    // ignore
  }
}

export function setRouter(value: Router): void {
  router = value;
}

export function initStack(): void {
  if (!router) return;
  const current = router.currentRoute.value.fullPath;
  if (stack[stack.length - 1] !== current) {
    stack.push(current);
    persist();
  }
}

export function getCurrentPages(): Array<{ route: string }> {
  return stack.map((route) => ({ route }));
}

function normalize(url: string): { path: string; fullPath: string } {
  const fullPath = url.startsWith("/") ? url : `/${url}`;
  const path = fullPath.split("?")[0];
  return { path, fullPath };
}

export function navigateTo(url: string): void {
  if (!router) return;
  const { fullPath } = normalize(url);
  // H5 里网页链接直接开新标签，比小程序 web-view 更自然。
  if (fullPath.startsWith("/pages/webview/index?url=")) {
    const raw = fullPath.slice("/pages/webview/index?url=".length);
    try {
      const target = decodeURIComponent(raw);
      if (/^https?:\/\//i.test(target)) {
        const opened = window.open(target, "_blank", "noopener,noreferrer");
        if (opened) return;
      }
    } catch {
      // fall through to the webview page
    }
  }
  stack.push(fullPath);
  if (stack.length > 10) stack = stack.slice(-10);
  persist();
  void router.push(fullPath);
}

export function redirectTo(url: string): void {
  if (!router) return;
  const { fullPath } = normalize(url);
  stack[stack.length - 1] = fullPath;
  persist();
  void router.replace(fullPath);
}

export function reLaunch(url: string): void {
  if (!router) return;
  const { fullPath } = normalize(url);
  stack = [fullPath];
  persist();
  void router.replace(fullPath);
}

export function switchTab(url: string): void {
  reLaunch(url);
}

export function navigateBack(delta = 1): void {
  if (!router) return;
  const steps = Math.max(1, Math.min(delta, stack.length - 1));
  for (let i = 0; i < steps; i += 1) {
    if (stack.length > 1) stack.pop();
  }
  persist();
  if (steps <= 1) {
    router.back();
  } else {
    window.history.go(-steps);
  }
}

window.addEventListener("popstate", () => {
  if (stack.length > 1) {
    stack.pop();
    persist();
  }
});
