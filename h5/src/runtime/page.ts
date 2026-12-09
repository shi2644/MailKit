import {
  defineComponent,
  nextTick,
  onMounted,
  onUnmounted,
  reactive,
} from "vue";
import { useRoute } from "vue-router";
import { getTabBar } from "./tabbar";
import { getCurrentPages, navigateBack, navigateTo, reLaunch } from "./nav";
import { installPullDownRefresh } from "./pull";

type AnyRecord = Record<string, any>;
type PageOptions = AnyRecord;

function domDataset(element: HTMLElement | null): Record<string, unknown> {
  if (!element) return {};
  const typed = (element as unknown as { __wxDataset?: Record<string, unknown> })
    .__wxDataset;
  if (typed) return typed;
  const result: Record<string, unknown> = {};
  Object.entries(element.dataset || {}).forEach(([key, value]) => {
    result[key] = value;
  });
  return result;
}

function makeEvent(native: Event, detail: Record<string, unknown> = {}): AnyRecord {
  const current = native.currentTarget as HTMLElement | null;
  const target = native.target as HTMLElement | null;
  const touchEvent = native as TouchEvent;
  return {
    type: native.type,
    timeStamp: native.timeStamp,
    target: {
      id: target?.id || "",
      dataset: domDataset(target),
    },
    currentTarget: {
      id: current?.id || "",
      dataset: domDataset(current),
    },
    detail,
    touches: touchEvent.touches,
    changedTouches: touchEvent.changedTouches,
  };
}

function valueFromEvent(native: Event): unknown {
  const custom = native as unknown as { detail?: { value?: unknown } };
  if (custom.detail && custom.detail.value !== undefined) {
    return custom.detail.value;
  }
  const target = native.target as HTMLInputElement | HTMLTextAreaElement | null;
  if (!target) return "";
  if (target.type === "checkbox") return target.checked;
  return target.value;
}

/** 支持小程序 setData 的 "emails[0].offsetX" 路径写法。 */
function setByPath(target: AnyRecord, path: string, value: unknown): void {
  const segments = path
    .replace(/\[(\d+)\]/g, ".$1")
    .split(".")
    .filter((segment) => segment !== "");
  if (segments.length === 0) return;
  let cursor: AnyRecord = target;
  for (let index = 0; index < segments.length - 1; index += 1) {
    const key = segments[index];
    const next = segments[index + 1];
    if (cursor[key] === undefined || cursor[key] === null) {
      cursor[key] = /^\d+$/.test(next) ? [] : {};
    }
    cursor = cursor[key] as AnyRecord;
  }
  cursor[segments[segments.length - 1]] = value;
}

export function createMiniPage(
  pageKey: string,
  options: PageOptions,
  compiledTemplate: string,
  identifiers: string[]
) {
  return defineComponent({
    name: `MiniPage_${pageKey.replace(/[^\w]/g, "_")}`,
    template: compiledTemplate,
    setup() {
      const route = useRoute();
      const state = reactive<AnyRecord>({ ...(options.data || {}) });
      const page: AnyRecord = {};
      const scope: AnyRecord = {};
      const defined = new Set<string>();

      const defineGetter = (key: string, getter: () => unknown) => {
        if (defined.has(key)) return;
        defined.add(key);
        Object.defineProperty(scope, key, {
          enumerable: true,
          configurable: true,
          get: getter,
        });
      };

      // 页面实例（this）上的方法统一绑定到 page 对象，保留 this.data / this.setData 语义。
      Object.entries(options).forEach(([key, value]) => {
        if (key === "data") return;
        if (typeof value === "function") {
          page[key] = value.bind(page);
        } else {
          page[key] = value;
        }
      });

      page.data = state;
      page.setData = (patch: AnyRecord, callback?: () => void) => {
        if (!patch) return;
        Object.keys(patch).forEach((key) => {
          setByPath(state, key, patch[key]);
          if (!/[.[]/.test(key)) {
            defineGetter(key, () => state[key]);
          }
        });
        void nextTick(() => callback?.());
      };
      page.getTabBar = () => getTabBar();
      page.selectComponent = () => null;
      page.createSelectorQuery = () => ({
        select: () => ({ boundingClientRect: () => ({ exec: () => {} }) }),
        selectViewport: () => ({ boundingClientRect: () => ({ exec: () => {} }) }),
        exec: () => {},
      });

      const call = (method: string, event: AnyRecord) => {
        const fn = page[method];
        if (typeof fn === "function") {
          try {
            const result = fn(event);
            if (result && typeof result.catch === "function") {
              result.catch((error: unknown) => console.error(`[page:${method}]`, error));
            }
          } catch (error) {
            console.error(`[page:${method}]`, error);
          }
        } else {
          console.warn(`[page:${pageKey}] missing method: ${method}`);
        }
      };

      const helpers = {
        wxEvt(method: string, native: Event) {
          const current = native.currentTarget as HTMLElement | null;
          if (current && (current as AnyRecord).__longFired) {
            (current as AnyRecord).__longFired = false;
            return;
          }
          call(method, makeEvent(native));
        },
        wxInput(method: string, native: Event) {
          call(method, makeEvent(native, { value: valueFromEvent(native) }));
        },
        wxChange(method: string, native: Event) {
          call(method, makeEvent(native, { value: valueFromEvent(native) }));
        },
        wxFocus(method: string, native: Event) {
          call(method, makeEvent(native, { value: valueFromEvent(native) }));
        },
        wxBlur(method: string, native: Event) {
          call(method, makeEvent(native, { value: valueFromEvent(native) }));
        },
        wxConfirm(method: string, native: Event) {
          call(method, makeEvent(native, { value: valueFromEvent(native) }));
        },
        wxLongStart(method: string, native: Event) {
          const element = native.currentTarget as HTMLElement | null;
          if (!element) return;
          const pointer = native as PointerEvent;
          const snapshot = makeEvent(native);
          (element as AnyRecord).__longStartX = pointer.clientX || 0;
          (element as AnyRecord).__longStartY = pointer.clientY || 0;
          const timer = window.setTimeout(() => {
            (element as AnyRecord).__longFired = true;
            (element as AnyRecord).__longTimer = null;
            call(method, snapshot);
          }, 480);
          (element as AnyRecord).__longTimer = timer;
        },
        wxLongMove(native: Event) {
          const element = native.currentTarget as HTMLElement | null;
          if (!element) return;
          const timer = (element as AnyRecord).__longTimer;
          if (!timer) return;
          const pointer = native as PointerEvent;
          const deltaX = (pointer.clientX || 0) - Number((element as AnyRecord).__longStartX || 0);
          const deltaY = (pointer.clientY || 0) - Number((element as AnyRecord).__longStartY || 0);
          if (Math.hypot(deltaX, deltaY) > 10) {
            window.clearTimeout(timer);
            (element as AnyRecord).__longTimer = null;
          }
        },
        wxLongEnd(native: Event) {
          const element = native.currentTarget as HTMLElement | null;
          const timer = (element as AnyRecord | null)?.__longTimer;
          if (timer) window.clearTimeout(timer);
          if (element) {
            (element as AnyRecord).__longTimer = null;
            if ((element as AnyRecord).__longFired) {
              window.setTimeout(() => {
                (element as AnyRecord).__longFired = false;
              }, 450);
            }
          }
        },
        wxDatasetOf: domDataset,
        h5Back() {
          if (getCurrentPages().length > 1) {
            navigateBack(1);
            return;
          }
          reLaunch("/");
        },
      };

      Object.entries(helpers).forEach(([key, value]) => {
        scope[key] = value;
        defined.add(key);
      });

      // 数据键：保持响应式读取。
      Object.keys(state).forEach((key) => {
        defineGetter(key, () => state[key]);
      });

      // 页面实例上的自定义属性（如 this.emailId）也允许在模板里读取。
      identifiers.forEach((key) => {
        if (key === "item" || key === "index") return;
        defineGetter(key, () => {
          if (key in state) return state[key];
          if (key in page) return page[key];
          return undefined;
        });
      });

      // 方法也可以被模板直接引用（当前 WXML 未使用，但保持兼容）。
      Object.keys(page).forEach((key) => {
        if (typeof page[key] === "function" && key !== "setData") {
          defineGetter(key, () => page[key]);
        }
      });

      const query: Record<string, string> = {};
      Object.entries(route.query).forEach(([key, value]) => {
        query[key] = Array.isArray(value) ? String(value[0] ?? "") : String(value ?? "");
      });

      let reachBottomFired = false;
      let stopPullDown: (() => void) | null = null;
      const onScroll = () => {
        const scrollTop = window.scrollY || document.documentElement.scrollTop;
        if (typeof page.onPageScroll === "function") {
          page.onPageScroll({ scrollTop });
        }
        const distance =
          document.documentElement.scrollHeight - window.innerHeight - scrollTop;
        if (distance < 80) {
          if (!reachBottomFired && typeof page.onReachBottom === "function") {
            reachBottomFired = true;
            page.onReachBottom();
            window.setTimeout(() => {
              reachBottomFired = false;
            }, 300);
          }
        }
      };

      onMounted(() => {
        if (typeof page.onLoad === "function") page.onLoad(query);
        if (typeof page.onShow === "function") page.onShow();
        stopPullDown = installPullDownRefresh(page, pageKey);
        void nextTick(() => {
          if (typeof page.onReady === "function") page.onReady();
          onScroll();
          if (pageKey === "welcome") {
            const footer = document.querySelector(".welcome__footer");
            if (footer && !footer.querySelector(".h5-attribution")) {
              const note = document.createElement("div");
              note.className = "h5-attribution";
              note.innerHTML =
                "<b>2026 AI Vibe Coding 大赛</b>" +
                "<span>主办单位｜香港中文大学（深圳）人文社科学院跨文化交流学科部</span>" +
                "<span>2026 AI Vibe Coding Competition</span>" +
                "<span>Presented by the Division of Intercultural Communication</span>" +
                "<span>School of Humanities and Social Science</span>" +
                "<span>The Chinese University of Hong Kong, Shenzhen</span>" +
                '<span class="h5-attribution__link">关于 / About ›</span>';
              note.addEventListener("click", () => navigateTo("/about"));
              footer.appendChild(note);
            }
          }
          if (pageKey === "inbox") {
            const head = document.querySelector(".screen-head");
            if (head && !head.querySelector(".h5-about-link")) {
              const link = document.createElement("span");
              link.className = "h5-about-link";
              link.textContent = "关于 / About";
              link.addEventListener("click", () => navigateTo("/about"));
              head.appendChild(link);
            }
          }
          if (pageKey === "login") {
            const desc = document.querySelector(".auth__desc");
            if (desc) desc.textContent = "使用注册邮箱与验证码登录。";
            document.querySelectorAll(".auth__divider").forEach((node) => {
              (node as HTMLElement).style.display = "none";
            });
          }
          if (pageKey === "wechat-bind") {
            const title = document.querySelector(".bind-title");
            if (title) title.textContent = "把服务号与 MailKit 账号连起来";
            const desc = document.querySelector(".bind-desc");
            if (desc) {
              desc.textContent =
                "在微信服务号里发送「绑定」，会收到一个 6 位码；在下面输入即可。" +
                "未绑定也可以直接在服务号使用助手。绑定后会把服务号访客聊天迁入当前账号；当前账号已有聊天记录或画像时不能绑定。发送「解绑」可随时解除。";
            }
          }
          if (pageKey === "me") {
            const card = document.querySelector(".menu-card");
            if (card) {
              const row = document.createElement("div");
              row.className = "menu-row";
              row.innerHTML =
                '<span>分享二维码</span><div class="menu-row__tail"><span class="menu-row__hint">扫码在手机打开</span><div class="menu-row__chevron"></div></div>';
              row.addEventListener("click", () => {
                const url = `${window.location.origin}/`;
                navigateTo(`/qr?url=${encodeURIComponent(url)}`);
              });
              card.appendChild(row);
              const about = document.createElement("div");
              about.className = "menu-row";
              about.innerHTML =
                '<span>关于 MailKit</span><div class="menu-row__tail"><span class="menu-row__hint">统一署名与项目信息</span><div class="menu-row__chevron"></div></div>';
              about.addEventListener("click", () => navigateTo("/about"));
              card.appendChild(about);
            }
          }
        });
        window.addEventListener("scroll", onScroll, { passive: true });
      });

      onUnmounted(() => {
        window.removeEventListener("scroll", onScroll);
        stopPullDown?.();
        if (typeof page.onHide === "function") page.onHide();
        if (typeof page.onUnload === "function") page.onUnload();
      });

      return scope;
    },
  });
}
