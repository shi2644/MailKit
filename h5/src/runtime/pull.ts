/**
 * H5 下拉刷新。
 *
 * 小程序由微信提供原生下拉刷新；H5 在页面顶部向下拖拽模拟，
 * 调用页面自己的 onPullDownRefresh，避免刷新能力丢失。
 */

type RefreshPage = Record<string, any>;

const THRESHOLD = 70;
const MAX_OFFSET = 88;

export function installPullDownRefresh(
  page: RefreshPage,
  pageKey: string
): () => void {
  const refresh = page.onPullDownRefresh;
  if (typeof refresh !== "function") {
    return () => {};
  }

  let indicator: HTMLElement | null = null;
  let startX = 0;
  let startY = 0;
  let offset = 0;
  let tracking = false;
  let pulling = false;
  let refreshing = false;

  const ensureIndicator = (): HTMLElement => {
    if (indicator) return indicator;
    indicator = document.createElement("div");
    indicator.className = "h5-pull-refresh";
    indicator.setAttribute("data-page", pageKey);
    indicator.innerHTML =
      '<span class="h5-pull-refresh__spinner" aria-hidden="true"></span>' +
      '<span class="h5-pull-refresh__label">下拉刷新</span>';
    document.body.appendChild(indicator);
    return indicator;
  };

  const paint = (value: number, label: string, spinning = false): void => {
    const node = ensureIndicator();
    node.style.transform = `translate(-50%, ${value - 48}px)`;
    node.classList.toggle("is-visible", value > 4 || spinning);
    node.classList.toggle("is-spinning", spinning);
    const text = node.querySelector(".h5-pull-refresh__label");
    if (text) text.textContent = label;
  };

  const reset = (): void => {
    if (!indicator) return;
    indicator.style.transform = "translate(-50%, -48px)";
    indicator.classList.remove("is-visible", "is-spinning");
  };

  const onStart = (event: TouchEvent): void => {
    if (refreshing || event.touches.length !== 1) return;
    if (window.scrollY > 0 || window.pageYOffset > 0) return;
    const target = event.target as HTMLElement | null;
    if (
      target?.closest?.(
        "input, textarea, select, .wx-scroll, .wx-mask, .wx-preview, .tabbar"
      )
    ) {
      return;
    }
    const touch = event.touches[0];
    startX = touch.clientX;
    startY = touch.clientY;
    offset = 0;
    tracking = true;
    pulling = false;
  };

  const onMove = (event: TouchEvent): void => {
    if (!tracking || refreshing) return;
    if (window.scrollY > 0 || window.pageYOffset > 0) {
      tracking = false;
      pulling = false;
      offset = 0;
      reset();
      return;
    }
    const touch = event.touches[0];
    if (!touch) return;
    const deltaX = touch.clientX - startX;
    const deltaY = touch.clientY - startY;
    if (!pulling) {
      if (deltaY <= 0 || Math.abs(deltaX) > Math.abs(deltaY) || deltaY < 10) {
        return;
      }
      pulling = true;
    }
    offset = Math.min(MAX_OFFSET, deltaY * 0.55);
    if (event.cancelable) event.preventDefault();
    paint(
      offset,
      offset >= THRESHOLD ? "松开刷新" : "下拉刷新",
      false
    );
  };

  const finish = (): void => {
    if (!tracking) return;
    tracking = false;
    if (!pulling) return;
    pulling = false;
    if (offset < THRESHOLD) {
      offset = 0;
      reset();
      return;
    }

    refreshing = true;
    paint(56, "刷新中…", true);
    const startedAt = Date.now();
    Promise.resolve()
      .then(() => refresh.call(page))
      .catch((error: unknown) => {
        console.error(`[page:${pageKey}] onPullDownRefresh`, error);
      })
      .finally(() => {
        const wait = Math.max(0, 500 - (Date.now() - startedAt));
        window.setTimeout(() => {
          refreshing = false;
          offset = 0;
          reset();
        }, wait);
      });
  };

  window.addEventListener("touchstart", onStart, { passive: true });
  window.addEventListener("touchmove", onMove, { passive: false });
  window.addEventListener("touchend", finish);
  window.addEventListener("touchcancel", finish);

  return () => {
    window.removeEventListener("touchstart", onStart);
    window.removeEventListener("touchmove", onMove);
    window.removeEventListener("touchend", finish);
    window.removeEventListener("touchcancel", finish);
    indicator?.remove();
    indicator = null;
  };
}
