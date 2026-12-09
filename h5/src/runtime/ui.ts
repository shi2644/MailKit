import { reactive } from "vue";

export interface ToastState {
  visible: boolean;
  title: string;
  icon: "none" | "success" | "error" | "loading";
}

export interface LoadingState {
  visible: boolean;
  title: string;
  mask: boolean;
}

export interface ModalState {
  visible: boolean;
  title: string;
  content: string;
  showCancel: boolean;
  confirmText: string;
  cancelText: string;
  confirmColor: string;
  editable: boolean;
  placeholderText: string;
  value: string;
}

export interface SheetState {
  visible: boolean;
  alertText: string;
  itemList: string[];
}

export interface PreviewState {
  visible: boolean;
  url: string;
}

export const ui = reactive({
  toast: {
    visible: false,
    title: "",
    icon: "none",
  } as ToastState,
  loading: {
    visible: false,
    title: "",
    mask: true,
  } as LoadingState,
  modal: {
    visible: false,
    title: "",
    content: "",
    showCancel: true,
    confirmText: "确定",
    cancelText: "取消",
    confirmColor: "#17594a",
    editable: false,
    placeholderText: "",
    value: "",
  } as ModalState,
  sheet: {
    visible: false,
    alertText: "",
    itemList: [],
  } as SheetState,
  preview: {
    visible: false,
    url: "",
  } as PreviewState,
});

let toastTimer: number | null = null;
let modalResolve: ((result: Record<string, unknown>) => void) | null = null;
let sheetResolve: ((result: Record<string, unknown>) => void) | null = null;
let loadingCount = 0;

export function showToast(options: {
  title?: string;
  icon?: ToastState["icon"];
  duration?: number;
  mask?: boolean;
}): void {
  if (toastTimer !== null) {
    window.clearTimeout(toastTimer);
    toastTimer = null;
  }
  ui.toast.title = options.title || "";
  ui.toast.icon = options.icon || "none";
  ui.toast.visible = true;
  toastTimer = window.setTimeout(
    () => {
      ui.toast.visible = false;
      toastTimer = null;
    },
    Math.max(800, options.duration ?? 1800)
  );
}

export function hideToast(): void {
  if (toastTimer !== null) {
    window.clearTimeout(toastTimer);
    toastTimer = null;
  }
  ui.toast.visible = false;
}

export function showLoading(options: { title?: string; mask?: boolean } = {}): void {
  loadingCount += 1;
  ui.loading.title = options.title || "";
  ui.loading.mask = options.mask !== false;
  ui.loading.visible = true;
}

export function hideLoading(): void {
  loadingCount = Math.max(0, loadingCount - 1);
  if (loadingCount === 0) {
    ui.loading.visible = false;
  }
}

export function showModal(options: {
  title?: string;
  content?: string;
  showCancel?: boolean;
  confirmText?: string;
  cancelText?: string;
  confirmColor?: string;
  editable?: boolean;
  placeholderText?: string;
  success?: (result: Record<string, unknown>) => void;
  fail?: (error: unknown) => void;
  complete?: (result: Record<string, unknown>) => void;
}): Promise<Record<string, unknown>> {
  if (modalResolve) {
    modalResolve({ confirm: false, cancel: true });
    modalResolve = null;
  }
  ui.modal.title = options.title || "";
  ui.modal.content = options.content || "";
  ui.modal.showCancel = options.showCancel !== false;
  ui.modal.confirmText = options.confirmText || "确定";
  ui.modal.cancelText = options.cancelText || "取消";
  ui.modal.confirmColor = options.confirmColor || "#17594a";
  ui.modal.editable = Boolean(options.editable);
  ui.modal.placeholderText = options.placeholderText || "";
  ui.modal.value = options.editable ? options.content || "" : "";
  ui.modal.visible = true;

  return new Promise((resolve) => {
    modalResolve = (result) => {
      ui.modal.visible = false;
      options.success?.(result);
      options.complete?.(result);
      resolve(result);
    };
  });
}

export function resolveModal(confirm: boolean): void {
  const result: Record<string, unknown> = {
    confirm,
    cancel: !confirm,
    content: ui.modal.editable ? ui.modal.value : "",
  };
  const resolve = modalResolve;
  modalResolve = null;
  if (resolve) {
    resolve(result);
    return;
  }
  ui.modal.visible = false;
}

export function showActionSheet(options: {
  itemList: string[];
  alertText?: string;
  success?: (result: { tapIndex: number }) => void;
  fail?: (error: unknown) => void;
  complete?: (result: unknown) => void;
}): Promise<void> {
  ui.sheet.itemList = options.itemList || [];
  ui.sheet.alertText = options.alertText || "";
  ui.sheet.visible = true;
  return new Promise((resolve) => {
    sheetResolve = (result) => {
      ui.sheet.visible = false;
      if (typeof result.tapIndex === "number") {
        options.success?.({ tapIndex: result.tapIndex as number });
      } else {
        options.fail?.(result);
      }
      options.complete?.(result);
      resolve();
    };
  });
}

export function resolveSheet(tapIndex: number): void {
  const resolve = sheetResolve;
  sheetResolve = null;
  if (resolve) {
    resolve({ tapIndex });
    return;
  }
  ui.sheet.visible = false;
}

export function cancelSheet(): void {
  const resolve = sheetResolve;
  sheetResolve = null;
  if (resolve) {
    resolve({ errMsg: "showActionSheet:fail cancel" });
    return;
  }
  ui.sheet.visible = false;
}

export function previewImage(url: string): void {
  ui.preview.url = url;
  ui.preview.visible = true;
}

export function closePreview(): void {
  ui.preview.visible = false;
}
