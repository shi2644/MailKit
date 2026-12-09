import {
  cancelSheet,
  hideLoading,
  previewImage,
  resolveModal,
  showActionSheet,
  showLoading,
  showModal,
  showToast,
  ui,
} from "./ui";
import {
  getCurrentPages,
  navigateBack,
  navigateTo,
  reLaunch,
  redirectTo,
  switchTab,
} from "./nav";

type AnyRecord = Record<string, any>;
type Success = (result: AnyRecord) => void;
type Fail = (error: AnyRecord) => void;

const blobRegistry = new Map<string, { blob: Blob; name?: string }>();
const STORAGE_JSON_PREFIX = "__mailkit_json__:";

function parseJsonOrText(text: string): unknown {
  if (!text) return "";
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

function buildQuery(url: string, data: AnyRecord | undefined): string {
  if (!data) return url;
  const params = new URLSearchParams();
  Object.entries(data).forEach(([key, value]) => {
    if (value === undefined || value === null) return;
    params.append(key, String(value));
  });
  const query = params.toString();
  if (!query) return url;
  return `${url}${url.includes("?") ? "&" : "?"}${query}`;
}

async function fetchWithTimeout(
  url: string,
  init: RequestInit,
  timeoutMs: number
): Promise<Response> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } finally {
    window.clearTimeout(timer);
  }
}

function copyText(text: string): Promise<void> {
  if (navigator.clipboard && window.isSecureContext) {
    return navigator.clipboard.writeText(text);
  }
  return new Promise((resolve, reject) => {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.left = "-9999px";
    document.body.appendChild(area);
    area.select();
    try {
      document.execCommand("copy");
      resolve();
    } catch (error) {
      reject(error);
    } finally {
      document.body.removeChild(area);
    }
  });
}

function downloadBlob(blob: Blob, fileName: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = fileName;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

function pad(value: number): string {
  return String(value).padStart(2, "0");
}

function icsDate(timestamp: number): string {
  const date = new Date(timestamp);
  return (
    `${date.getUTCFullYear()}${pad(date.getUTCMonth() + 1)}${pad(date.getUTCDate())}` +
    `T${pad(date.getUTCHours())}${pad(date.getUTCMinutes())}${pad(date.getUTCSeconds())}Z`
  );
}

function icsEscape(value: string): string {
  return String(value || "")
    .replace(/\\/g, "\\\\")
    .replace(/\n/g, "\\n")
    .replace(/,/g, "\\,")
    .replace(/;/g, "\\;");
}

function calendarEventLines(options: AnyRecord): string[] {
  const start = Number(options.startTime || 0);
  const end = Number(options.endTime || 0);
  const title = String(options.title || "MailKit 日程");
  const allDay = Boolean(options.allDay);
  const uid = `${Date.now()}-${Math.random().toString(36).slice(2)}@mailkit`;
  const lines = [
    "BEGIN:VEVENT",
    `UID:${uid}`,
    `DTSTAMP:${icsDate(Date.now())}`,
    allDay
      ? `DTSTART;VALUE=DATE:${icsDate(start).slice(0, 8)}`
      : `DTSTART:${icsDate(start)}`,
    allDay
      ? `DTEND;VALUE=DATE:${icsDate(end || start + 86_400).slice(0, 8)}`
      : `DTEND:${icsDate(end || start + 3_600_000)}`,
    `SUMMARY:${icsEscape(title)}`,
    `DESCRIPTION:${icsEscape(String(options.description || ""))}`,
    `LOCATION:${icsEscape(String(options.location || ""))}`,
  ];
  if (options.alarm !== false) {
    const offsetMinutes = Math.max(
      0,
      Math.round(Number(options.alarmOffset ?? 600) / 60)
    );
    lines.push(
      "BEGIN:VALARM",
      "ACTION:DISPLAY",
      `DESCRIPTION:${icsEscape(title)}`,
      `TRIGGER:-PT${offsetMinutes}M`,
      "END:VALARM"
    );
  }
  lines.push("END:VEVENT");
  return lines;
}

function downloadCalendarEvents(events: AnyRecord[]): void {
  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//MailKit//H5//CN",
    "CALSCALE:GREGORIAN",
  ];
  events.forEach((event) => lines.push(...calendarEventLines(event)));
  lines.push("END:VCALENDAR");
  const blob = new Blob([lines.join("\r\n")], {
    type: "text/calendar;charset=utf-8",
  });
  const firstName = String(events[0]?.title || "MailKit 日程");
  const fileName =
    events.length === 1
      ? `${firstName.replace(/[\\/:*?"<>|]/g, "_")}.ics`
      : `MailKit-日程-${events.length}项.ics`;
  downloadBlob(blob, fileName);
}

let calendarQueue: AnyRecord[] = [];
let calendarQueued = false;

/** 同一个点击栈内的多个 addPhoneCalendar 合并成一个 ICS，避免浏览器只放行一次下载。 */
function queueCalendarEvent(options: AnyRecord): void {
  calendarQueue.push(options);
  if (calendarQueued) return;
  calendarQueued = true;
  const flush = () => {
    const events = calendarQueue;
    calendarQueue = [];
    calendarQueued = false;
    try {
      downloadCalendarEvents(events);
      events.forEach((event) => event.success?.({ errMsg: "addPhoneCalendar:ok" }));
    } catch (error) {
      const errMsg = String((error as Error)?.message || error || "调用失败");
      events.forEach((event) => event.fail?.({ errMsg }));
    }
  };
  if (typeof queueMicrotask === "function") {
    queueMicrotask(flush);
  } else {
    Promise.resolve().then(flush);
  }
}

function downsampleBuffer(input: Float32Array, inputRate: number, outputRate = 16000): Float32Array {
  if (inputRate === outputRate) return input;
  const ratio = inputRate / outputRate;
  const length = Math.max(1, Math.round(input.length / ratio));
  const result = new Float32Array(length);
  let outputOffset = 0;
  let inputOffset = 0;
  while (outputOffset < length) {
    const nextInputOffset = Math.min(input.length, Math.round((outputOffset + 1) * ratio));
    let sum = 0;
    let count = 0;
    for (let index = inputOffset; index < nextInputOffset; index += 1) {
      sum += input[index];
      count += 1;
    }
    result[outputOffset] = count > 0 ? sum / count : 0;
    outputOffset += 1;
    inputOffset = nextInputOffset;
  }
  return result;
}

function encodeWav(samples: Float32Array, sampleRate: number): Blob {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const writeText = (offset: number, text: string) => {
    for (let index = 0; index < text.length; index += 1) {
      view.setUint8(offset + index, text.charCodeAt(index));
    }
  };
  const dataLength = samples.length * 2;
  writeText(0, "RIFF");
  view.setUint32(4, 36 + dataLength, true);
  writeText(8, "WAVE");
  writeText(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeText(36, "data");
  view.setUint32(40, dataLength, true);
  let offset = 44;
  for (let index = 0; index < samples.length; index += 1) {
    const value = Math.max(-1, Math.min(1, samples[index]));
    view.setInt16(offset, value < 0 ? value * 0x8000 : value * 0x7fff, true);
    offset += 2;
  }
  return new Blob([buffer], { type: "audio/wav" });
}

function voiceFormatFor(blob: Blob, name = "", fallback = "mp3"): string {
  const mime = String(blob.type || "").toLowerCase();
  const lower = String(name || "").toLowerCase();
  if (mime.includes("wav") || lower.endsWith(".wav")) return "wav";
  if (mime.includes("m4a") || mime.includes("mp4") || lower.endsWith(".m4a") || lower.endsWith(".mp4")) return "m4a";
  if (mime.includes("aac") || lower.endsWith(".aac")) return "aac";
  if (mime.includes("amr") || lower.endsWith(".amr")) return "amr";
  if (mime.includes("3gpp") || lower.endsWith(".3gp")) return "amr";
  if (mime.includes("ogg") || lower.endsWith(".ogg") || lower.endsWith(".opus")) return "ogg-opus";
  if (mime.includes("mpeg") || mime.includes("mp3") || lower.endsWith(".mp3")) return "mp3";
  return fallback;
}

function createRecorderManager() {
  let ctx: AudioContext | null = null;
  let source: MediaStreamAudioSourceNode | null = null;
  let processor: ScriptProcessorNode | null = null;
  let stream: MediaStream | null = null;
  let chunks: Float32Array[] = [];
  let sampleRate = 16000;
  let startedAt = 0;
  let maxTimer: number | null = null;
  let fallbackActive = false;
  let onStart: (() => void) | null = null;
  let onStop: ((result: AnyRecord) => void) | null = null;
  let onError: ((error: AnyRecord) => void) | null = null;

  const emitStop = (blob: Blob | null, name: string) => {
    if (!blob || blob.size === 0) {
      onStop?.({ tempFilePath: "", duration: 0, fileSize: 0 });
      return;
    }
    const filePath = URL.createObjectURL(blob);
    blobRegistry.set(filePath, { blob, name });
    onStop?.({
      tempFilePath: filePath,
      duration: Math.max(0, Math.round((Date.now() - startedAt) / 1000)),
      fileSize: blob.size,
    });
  };

  const cleanupPcm = () => {
    if (maxTimer !== null) {
      window.clearTimeout(maxTimer);
      maxTimer = null;
    }
    stream?.getTracks().forEach((track) => track.stop());
    source?.disconnect();
    processor?.disconnect();
    void ctx?.close().catch(() => {});
    ctx = null;
    source = null;
    processor = null;
    stream = null;
  };

  const stopPcm = () => {
    if (!ctx) return;
    cleanupPcm();
    let total = 0;
    chunks.forEach((chunk) => {
      total += chunk.length;
    });
    const merged = new Float32Array(total);
    let offset = 0;
    chunks.forEach((chunk) => {
      merged.set(chunk, offset);
      offset += chunk.length;
    });
    chunks = [];
    emitStop(encodeWav(downsampleBuffer(merged, sampleRate), 16000), "voice.wav");
  };

  const startFileFallback = () => {
    fallbackActive = true;
    const input = document.createElement("input");
    input.type = "file";
    input.accept = "audio/*";
    const isIos = /iPhone|iPad|iPod/i.test(navigator.userAgent);
    if (isIos) {
      // iOS Safari 会把 capture 当摄像头；HTTP 下没有麦克风权限，
      // 这里退化为选择音频文件，并提示改用 HTTPS。
      showToast({ title: "iOS 请用 HTTPS 链接录音，或选择音频文件" });
    } else {
      input.setAttribute("capture", "microphone");
    }
    input.style.display = "none";
    let settled = false;
    const done = (file: File | null) => {
      if (settled) return;
      settled = true;
      fallbackActive = false;
      input.remove();
      if (file) {
        emitStop(file, file.name || "voice.m4a");
      } else {
        onStop?.({ tempFilePath: "", duration: 0, fileSize: 0 });
      }
    };
    input.addEventListener("change", () => done(input.files?.[0] || null));
    window.addEventListener(
      "focus",
      () => {
        window.setTimeout(() => {
          if (!input.files || input.files.length === 0) done(null);
        }, 800);
      },
      { once: true }
    );
    document.body.appendChild(input);
    input.click();
    onStart?.();
  };

  const startPcm = async () => {
    const AudioCtor =
      (window as unknown as { AudioContext?: typeof AudioContext }).AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtor || !navigator.mediaDevices?.getUserMedia || !window.isSecureContext) {
      startFileFallback();
      return;
    }
    try {
      ctx = new AudioCtor();
      await ctx.resume();
      sampleRate = ctx.sampleRate || 48000;
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      });
      source = ctx.createMediaStreamSource(stream);
      processor = ctx.createScriptProcessor(4096, 1, 1);
      chunks = [];
      processor.onaudioprocess = (event) => {
        chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)));
      };
      source.connect(processor);
      processor.connect(ctx.destination);
      startedAt = Date.now();
      maxTimer = window.setTimeout(stopPcm, 60_000);
      onStart?.();
    } catch {
      cleanupPcm();
      startFileFallback();
    }
  };

  return {
    onStart(callback: () => void) {
      onStart = callback;
    },
    onStop(callback: (result: AnyRecord) => void) {
      onStop = callback;
    },
    onError(callback: (error: AnyRecord) => void) {
      onError = callback;
    },
    async start() {
      startedAt = Date.now();
      await startPcm();
    },
    stop() {
      if (fallbackActive) return;
      stopPcm();
    },
    pause() {},
    resume() {},
  };
}

function getBlobForPath(path: string): { blob: Blob; name?: string } | null {
  return blobRegistry.get(path) || null;
}

function createFileSystemManager() {
  return {
    readFile(options: {
      filePath: string;
      encoding?: string;
      success?: Success;
      fail?: Fail;
    }) {
      const entry = getBlobForPath(options.filePath);
      if (!entry) {
        options.fail?.({ errMsg: "readFile:fail no such file" });
        return;
      }
      const reader = new FileReader();
      reader.onload = () => {
        options.success?.({ data: reader.result });
      };
      reader.onerror = () => options.fail?.({ errMsg: "readFile:fail" });
      if (options.encoding === "utf-8") {
        reader.readAsText(entry.blob);
      } else {
        reader.readAsArrayBuffer(entry.blob);
      }
    },
    stat(options: { path: string; success?: Success; fail?: Fail }) {
      const entry = getBlobForPath(options.path);
      if (!entry) {
        options.fail?.({ errMsg: "stat:fail no such file" });
        return;
      }
      options.success?.({ stats: { size: entry.blob.size } });
    },
    copyFile(options: {
      srcPath: string;
      destPath: string;
      success?: Success;
      fail?: Fail;
    }) {
      const entry = getBlobForPath(options.srcPath);
      if (!entry) {
        options.fail?.({ errMsg: "copyFile:fail no such file" });
        return;
      }
      blobRegistry.set(options.destPath, entry);
      options.success?.({});
    },
    writeFile(options: {
      filePath: string;
      data: string | ArrayBuffer;
      encoding?: string;
      success?: Success;
      fail?: Fail;
    }) {
      const blob = new Blob(
        [options.data as BlobPart],
        { type: "application/octet-stream" }
      );
      blobRegistry.set(options.filePath, { blob });
      options.success?.({});
    },
    saveFile(options: {
      tempFilePath: string;
      success?: Success;
      fail?: Fail;
    }) {
      const entry = getBlobForPath(options.tempFilePath);
      if (!entry) {
        options.fail?.({ errMsg: "saveFile:fail" });
        return;
      }
      options.success?.({ savedFilePath: options.tempFilePath });
    },
  };
}

function systemInfo() {
  const ua = navigator.userAgent;
  const isIos = /iPhone|iPad|iPod/i.test(ua);
  const isAndroid = /Android/i.test(ua);
  const platform = isIos ? "ios" : isAndroid ? "android" : "devtools";
  const width = window.innerWidth;
  const height = window.innerHeight;
  return {
    platform,
    system: isIos ? "iOS" : isAndroid ? "Android" : "H5",
    brand: "h5",
    model: "browser",
    windowWidth: width,
    windowHeight: height,
    screenWidth: window.screen.width,
    screenHeight: window.screen.height,
    pixelRatio: window.devicePixelRatio || 1,
    statusBarHeight: 8,
    safeArea: { top: 0, left: 0, right: width, bottom: height, width, height },
    language: "zh_CN",
    version: "8.0.0",
    SDKVersion: "3.0.0",
    environment: "h5",
  };
}

function createWx() {
  return {
    env: {
      USER_DATA_PATH: "/user",
    },

    request(options: AnyRecord) {
      const method = String(options.method || "GET").toUpperCase();
      let url = String(options.url || "");
      let body: BodyInit | undefined;
      if (method === "GET") {
        url = buildQuery(url, options.data);
      } else if (options.data !== undefined) {
        body = JSON.stringify(options.data);
      }
      const headers: Record<string, string> = { ...(options.header || {}) };
      if (body && !headers["Content-Type"] && !headers["content-type"]) {
        headers["Content-Type"] = "application/json";
      }
      void fetchWithTimeout(
        url,
        { method, headers, body },
        Number(options.timeout || 20_000)
      )
        .then(async (response) => {
          const text = await response.text();
          options.success?.({
            statusCode: response.status,
            data: parseJsonOrText(text),
            header: Object.fromEntries(response.headers.entries()),
          });
        })
        .catch((error) => {
          options.fail?.({ errMsg: String(error?.message || error) });
        });
    },

    downloadFile(options: AnyRecord) {
      const url = String(options.url || "");
      const headers: Record<string, string> = { ...(options.header || {}) };
      void fetchWithTimeout(
        url,
        { method: "GET", headers },
        Number(options.timeout || 120_000)
      )
        .then(async (response) => {
          if (!response.ok) {
            options.success?.({ statusCode: response.status, tempFilePath: "" });
            return;
          }
          const blob = await response.blob();
          const tempFilePath = URL.createObjectURL(blob);
          const disposition = response.headers.get("content-disposition") || "";
          const match = /filename\*?=(?:UTF-8''|")?([^\";]+)/i.exec(disposition);
          blobRegistry.set(tempFilePath, {
            blob,
            name: match ? decodeURIComponent(match[1]) : undefined,
          });
          options.success?.({ statusCode: response.status, tempFilePath });
        })
        .catch((error) => {
          options.fail?.({ errMsg: String(error?.message || error) });
        });
    },

    uploadFile(options: AnyRecord) {
      const entry = getBlobForPath(String(options.filePath || ""));
      if (!entry) {
        options.fail?.({ errMsg: "uploadFile:fail no such file" });
        return;
      }
      const form = new FormData();
      form.append(String(options.name || "file"), entry.blob, entry.name || "file");
      const formData: Record<string, unknown> = { ...(options.formData || {}) };
      if (Object.prototype.hasOwnProperty.call(formData, "voice_format")) {
        formData.voice_format = voiceFormatFor(
          entry.blob,
          entry.name,
          String(formData.voice_format || "mp3")
        );
      }
      Object.entries(formData).forEach(([key, value]) => {
        form.append(key, String(value));
      });
      const headers: Record<string, string> = { ...(options.header || {}) };
      delete headers["Content-Type"];
      void fetchWithTimeout(
        String(options.url || ""),
        { method: "POST", body: form, headers },
        Number(options.timeout || 120_000)
      )
        .then(async (response) => {
          const text = await response.text();
          options.success?.({ statusCode: response.status, data: text });
        })
        .catch((error) => {
          options.fail?.({ errMsg: String(error?.message || error) });
        });
    },

    getFileSystemManager: () => createFileSystemManager(),

    openDocument(options: AnyRecord) {
      const path = String(options.filePath || "");
      if (!path) {
        options.fail?.({ errMsg: "openDocument:fail" });
        return;
      }
      let opened: Window | null = null;
      try {
        opened = window.open(path, "_blank");
      } catch {
        opened = null;
      }
      if (opened) {
        try {
          opened.opener = null;
        } catch {
          // ignore
        }
        options.success?.({});
        return;
      }
      // 异步下载后 window.open 可能被浏览器拦截：退回下载/当前页打开。
      const entry = getBlobForPath(path);
      if (entry) {
        downloadBlob(entry.blob, entry.name || "附件");
      } else {
        window.location.href = path;
      }
      options.success?.({ errMsg: "openDocument:fallback" });
    },

    shareFileMessage(options: AnyRecord) {
      const entry = getBlobForPath(String(options.filePath || ""));
      if (!entry) {
        options.fail?.({ errMsg: "shareFileMessage:fail" });
        return;
      }
      downloadBlob(entry.blob, String(options.fileName || entry.name || "file"));
      options.success?.({});
    },

    previewImage(options: AnyRecord) {
      const urls = Array.isArray(options.urls) ? options.urls : [];
      const current = String(options.current || urls[0] || "");
      if (!current) {
        options.fail?.({ errMsg: "previewImage:fail" });
        return;
      }
      previewImage(current);
      options.success?.({});
    },

    getRecorderManager: () => createRecorderManager(),

    authorize(options: AnyRecord) {
      options.success?.({ authSetting: { [String(options.scope || "")]: true } });
    },

    getSystemInfoSync: () => systemInfo(),
    getWindowInfo: () => systemInfo(),
    getNetworkType(options: AnyRecord) {
      options.success?.({ networkType: "wifi" });
    },

    canIUse: () => true,

    login(options: AnyRecord) {
      window.setTimeout(() => {
        options.fail?.({ errMsg: "login:fail H5 不支持微信登录" });
      }, 0);
    },

    navigateToMiniProgram(options: AnyRecord) {
      window.setTimeout(() => {
        options.fail?.({ errMsg: "navigateToMiniProgram:fail H5 不支持跳转小程序" });
      }, 0);
    },

    addPhoneCalendar(options: AnyRecord) {
      if (!options.startTime) {
        options.fail?.({ errMsg: "addPhoneCalendar:fail missing startTime" });
        return;
      }
      queueCalendarEvent(options);
    },

    setClipboardData(options: AnyRecord) {
      copyText(String(options.data ?? ""))
        .then(() => {
          options.success?.({});
          options.complete?.({});
        })
        .catch((error) => {
          options.fail?.({ errMsg: String(error) });
          options.complete?.({});
        });
    },

    showToast: (options: AnyRecord) => showToast(options as any),
    hideToast: () => {
      ui.toast.visible = false;
    },
    showLoading: (options: AnyRecord) => showLoading(options as any),
    hideLoading: () => hideLoading(),
    showModal: (options: AnyRecord) => showModal(options as any),
    showActionSheet: (options: AnyRecord) => showActionSheet(options as any),

    stopPullDownRefresh() {},

    navigateTo(options: AnyRecord) {
      navigateTo(String(options.url || ""));
      options.success?.({});
    },
    redirectTo(options: AnyRecord) {
      redirectTo(String(options.url || ""));
      options.success?.({});
    },
    reLaunch(options: AnyRecord) {
      reLaunch(String(options.url || ""));
      options.success?.({});
    },
    switchTab(options: AnyRecord) {
      switchTab(String(options.url || ""));
      options.success?.({});
    },
    navigateBack(options: AnyRecord = {}) {
      navigateBack(Number(options.delta || 1));
    },

    getStorageSync(key: string) {
      try {
        const raw = localStorage.getItem(String(key));
        if (raw === null) return "";
        // 对象/数组/布尔等非字符串值由 setStorageSync 加前缀序列化；
        // 旧版本直接存字符串，保持原样返回。
        if (raw.startsWith(STORAGE_JSON_PREFIX)) {
          return JSON.parse(raw.slice(STORAGE_JSON_PREFIX.length));
        }
        return raw;
      } catch {
        return "";
      }
    },
    setStorageSync(key: string, value: unknown) {
      try {
        if (typeof value === "string") {
          localStorage.setItem(String(key), value);
        } else {
          localStorage.setItem(
            String(key),
            STORAGE_JSON_PREFIX + JSON.stringify(value)
          );
        }
      } catch {
        // ignore
      }
    },
    removeStorageSync(key: string) {
      try {
        localStorage.removeItem(String(key));
      } catch {
        // ignore
      }
    },
    clearStorageSync() {
      try {
        localStorage.clear();
      } catch {
        // ignore
      }
    },
  };
}

export function installWx(): void {
  const value = createWx();
  (globalThis as unknown as { wx: unknown }).wx = value;
  (globalThis as unknown as { getCurrentPages: unknown }).getCurrentPages =
    getCurrentPages;
  (globalThis as unknown as { getApp: unknown }).getApp = () => ({});
  // 供 UI 层复用，避免各页面重复实现。
  (globalThis as unknown as { __resolveModal: unknown }).__resolveModal =
    resolveModal;
  (globalThis as unknown as { __cancelSheet: unknown }).__cancelSheet =
    cancelSheet;
}

export { blobRegistry };
