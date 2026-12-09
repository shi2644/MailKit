/**
 * 系统信息（纯读取）。
 */

/** 状态栏高度（px），自定义导航页面用于预留顶部安全区。 */
export function getStatusBarHeight(): number {
  try {
    const info = wx.getWindowInfo();
    return typeof info.statusBarHeight === "number" && info.statusBarHeight > 0
      ? info.statusBarHeight
      : 44;
  } catch {
    return 44;
  }
}

/** 当前是否运行在 iOS。 */
export function isIosDevice(): boolean {
  try {
    return String(wx.getSystemInfoSync().platform || "") === "ios";
  } catch {
    return false;
  }
}

/** 当前是否运行在鸿蒙（HarmonyOS / HarmonyOS NEXT）。 */
export function isHarmonyDevice(): boolean {
  try {
    const info = wx.getSystemInfoSync();
    const platform = String(info.platform || "").toLowerCase();
    const system = String(info.system || "").toLowerCase();
    return (
      platform === "ohos" ||
      platform === "ohos_pc" ||
      system.includes("harmony") ||
      system.includes("openharmony")
    );
  } catch {
    return false;
  }
}
