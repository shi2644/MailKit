const appWxss = import.meta.glob("../../../miniprogram/app.wxss", {
  eager: true,
  query: "?raw",
  import: "default",
}) as Record<string, string>;

const variablesWxss = import.meta.glob("../../../miniprogram/styles/variables.wxss", {
  eager: true,
  query: "?raw",
  import: "default",
}) as Record<string, string>;

const pageWxss = import.meta.glob("../../../miniprogram/pages/*/index.wxss", {
  eager: true,
  query: "?raw",
  import: "default",
}) as Record<string, string>;

export function pageKeyFromPath(path: string): string {
  const match = /\/pages\/([^/]+)\//.exec(path);
  return match ? match[1] : path.replace(/[^\w]/g, "_");
}

function firstValue(map: Record<string, string>): string {
  return Object.values(map)[0] || "";
}

function rpxToRem(css: string): string {
  return css.replace(/(-?\d*\.?\d+)rpx/g, (_match, value: string) => {
    const number = Number(value);
    if (!Number.isFinite(number)) return _match;
    return `${Math.round((number / 100) * 10000) / 10000}rem`;
  });
}

function convertPageSelector(css: string, replacement: string): string {
  return css.replace(/(^|[\s,>])page(?=\s*\{)/g, `$1${replacement}`);
}

export function convertWxss(css: string, mode: "global" | "page", key = ""): string {
  let result = css.replace(/@import\s+[^;]+;/g, "");
  result = rpxToRem(result);
  if (mode === "global") {
    result = convertPageSelector(result, "body");
  } else {
    result = convertPageSelector(
      result,
      `.page-root[data-page="${key.replace(/"/g, "")}"]`
    );
  }
  return result;
}

export function pageStyleFor(key: string): string {
  const entry = Object.entries(pageWxss).find(([path]) =>
    path.includes(`/pages/${key}/index.wxss`)
  );
  return entry ? convertWxss(entry[1], "page", key) : "";
}

let injected = false;

export function injectGlobalStyles(): void {
  if (injected) return;
  injected = true;
  const css = [
    convertWxss(firstValue(variablesWxss), "global"),
    convertWxss(firstValue(appWxss), "global"),
  ].join("\n");
  const style = document.createElement("style");
  style.setAttribute("data-mailkit", "global-wxss");
  style.textContent = css;
  document.head.appendChild(style);
}

export function injectPageStyle(key: string): void {
  const id = `wxss-${key}`;
  if (document.getElementById(id)) return;
  const css = pageStyleFor(key);
  if (!css) return;
  const style = document.createElement("style");
  style.id = id;
  style.setAttribute("data-mailkit", `page-${key}`);
  style.textContent = css;
  document.head.appendChild(style);
}

export function injectTabBarStyle(): void {
  const css = `
.tabbar {
  position: fixed;
  left: 50%;
  right: auto;
  bottom: calc(20rpx + env(safe-area-inset-bottom));
  width: min(calc(100% - 56rpx), 424px);
  transform: translateX(-50%);
  height: 128rpx;
  display: flex;
  align-items: center;
  padding: 12rpx;
  box-sizing: border-box;
  border-radius: 64rpx;
  background: rgba(255, 255, 255, 0.94);
  box-shadow: 0 20rpx 50rpx -20rpx rgba(23, 40, 33, 0.35);
  backdrop-filter: blur(20px);
  z-index: 50;
  transition: transform 0.28s cubic-bezier(0.22, 0.9, 0.3, 1),
    opacity 0.22s ease;
}
.tabbar--hidden {
  transform: translate(-50%, calc(100% + 40rpx));
  opacity: 0;
  pointer-events: none;
}
.tabbar__item {
  flex: 1;
  height: 104rpx;
  border-radius: 52rpx;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4rpx;
  color: #8a8f98;
  transition: background 0.28s cubic-bezier(0.22, 0.9, 0.3, 1),
    color 0.24s ease, transform 0.18s ease;
}
.tabbar__item--active {
  color: #ffffff;
  background: linear-gradient(135deg, #1d6b56 0%, #14523f 100%);
  box-shadow: 0 14rpx 28rpx -12rpx rgba(15, 74, 60, 0.55);
}
.tabbar__label { font-size: 21rpx; line-height: 1; }
.tabbar__icon { position: relative; width: 44rpx; height: 42rpx; color: currentColor; }
.tabbar__icon--inbox::before {
  content: ""; position: absolute; top: 2rpx; left: 2rpx; right: 2rpx; bottom: 4rpx;
  border: 3rpx solid currentColor; border-radius: 10rpx;
}
.tabbar__icon--inbox::after {
  content: ""; position: absolute; left: 10rpx; right: 10rpx; bottom: 14rpx;
  height: 3rpx; background: currentColor; opacity: 0.9;
}
.tabbar__icon--calendar::before {
  content: ""; position: absolute; top: 4rpx; left: 2rpx; right: 2rpx; bottom: 2rpx;
  border: 3rpx solid currentColor; border-radius: 10rpx;
}
.tabbar__icon--calendar::after {
  content: ""; position: absolute; left: 8rpx; right: 8rpx; top: 14rpx;
  height: 3rpx; background: currentColor; opacity: 0.9;
}
.tabbar__icon--assistant {
  background: radial-gradient(circle at 50% 48%, currentColor 0 4rpx, transparent 4.5rpx);
}
.tabbar__icon--assistant::before {
  content: ""; position: absolute; left: 2rpx; top: 3rpx; width: 40rpx; height: 30rpx;
  border: 3rpx solid currentColor; border-radius: 14rpx; box-sizing: border-box;
}
.tabbar__icon--assistant::after {
  content: ""; position: absolute; left: 11rpx; bottom: 3rpx; width: 12rpx; height: 8rpx;
  border-left: 3rpx solid currentColor; border-bottom: 3rpx solid currentColor;
  border-radius: 0 0 0 4rpx; transform: skew(-18deg);
}
.tabbar__icon--me::before {
  content: ""; position: absolute; top: 0; left: 13rpx; width: 18rpx; height: 18rpx;
  border: 3rpx solid currentColor; border-radius: 50%;
}
.tabbar__icon--me::after {
  content: ""; position: absolute; bottom: 2rpx; left: 5rpx; width: 34rpx; height: 16rpx;
  border: 3rpx solid currentColor; border-bottom: none;
  border-radius: 18rpx 18rpx 0 0;
}
`;
  const style = document.createElement("style");
  style.id = "wxss-tabbar";
  style.textContent = rpxToRem(css);
  document.head.appendChild(style);
}

export function injectH5Overrides(): void {
  const style = document.createElement("style");
  style.id = "h5-overrides";
  style.textContent = `
.page, .welcome, .auth {
  min-height: 100vh !important;
  min-height: 100dvh !important;
}
.sheet {
  left: 0 !important;
  right: 0 !important;
  width: 100% !important;
  max-width: var(--h5-max-width) !important;
  margin-left: auto !important;
  margin-right: auto !important;
  transform: none !important;
  animation: h5SheetUp 0.24s cubic-bezier(0.22, 0.9, 0.3, 1) both !important;
}
@keyframes h5SheetUp {
  from { transform: translateY(100%); }
  to { transform: translateY(0); }
}
`;
  document.head.appendChild(style);
}
