/**
 * 手机系统日历批量写入（非 iOS）。
 *
 * wx.addPhoneCalendar 一次只能添加一个事件；在同一个点击同步栈内连续调用，
 * 系统会把它们视为同一次用户操作。这里统一处理回调、超时和结果汇总。
 */

export interface PhoneCalendarEvent {
  title: string;
  startTime: number;
  endTime: number;
  description: string;
  /** 提前提醒秒数；缺省 600。 */
  alarmOffset?: number;
}

export interface PhoneCalendarBurstResult {
  total: number;
  success: number;
  failed: number;
  /** 写入失败的事件下标，用于下一次点击只补齐失败项。 */
  failedIndexes: number[];
  lastError: string;
  timedOut: boolean;
  unsupported: boolean;
}

/** 当前环境是否支持写系统日历。 */
export function describeCalendarEnv(): "ok" | "devtools" | "unsupported" {
  try {
    if (String(wx.getSystemInfoSync().platform || "") === "devtools") {
      return "devtools";
    }
  } catch {
    // 读取失败时按支持处理，交给 wx.addPhoneCalendar 报错。
  }
  if (typeof wx.canIUse === "function" && !wx.canIUse("addPhoneCalendar")) {
    return "unsupported";
  }
  return "ok";
}

/**
 * 同一点击栈内批量写入系统日历。
 *
 * @param events 日历事件；调用时同步发起全部 wx.addPhoneCalendar。
 * @returns 逐条结果汇总；不会 reject。
 */
export function addPhoneCalendarBurst(
  events: PhoneCalendarEvent[]
): Promise<PhoneCalendarBurstResult> {
  const total = events.length;
  if (total === 0) {
    return Promise.resolve({
      total: 0,
      success: 0,
      failed: 0,
      failedIndexes: [],
      lastError: "",
      timedOut: false,
      unsupported: false,
    });
  }
  if (typeof wx.addPhoneCalendar !== "function") {
    return Promise.resolve({
      total,
      success: 0,
      failed: total,
      failedIndexes: events.map((_, index) => index),
      lastError: "当前微信版本不支持写入日历",
      timedOut: false,
      unsupported: true,
    });
  }

  return new Promise<PhoneCalendarBurstResult>((resolve) => {
    const results: boolean[] = new Array(total).fill(false);
    const settledFlags: boolean[] = new Array(total).fill(false);
    let settled = 0;
    let lastError = "";
    let finished = false;

    const finish = (timedOut: boolean) => {
      if (finished) {
        return;
      }
      finished = true;
      const success = results.filter(Boolean).length;
      resolve({
        total,
        success,
        failed: total - success,
        failedIndexes: results
          .map((ok, index) => (ok ? -1 : index))
          .filter((index) => index >= 0),
        lastError,
        timedOut,
        unsupported: false,
      });
    };

    const settle = (index: number, ok: boolean, message = "") => {
      if (settledFlags[index]) {
        return;
      }
      settledFlags[index] = true;
      results[index] = ok;
      if (!ok && !lastError) {
        lastError = message;
      }
      settled += 1;
      if (settled >= total) {
        finish(false);
      }
    };

    events.forEach((event, index) => {
      try {
        wx.addPhoneCalendar({
          title: event.title,
          startTime: event.startTime,
          endTime: event.endTime,
          description: event.description,
          alarm: true,
          alarmOffset: event.alarmOffset ?? 10 * 60,
          success: () => settle(index, true),
          fail: (error: { errMsg?: string }) =>
            settle(index, false, String((error && error.errMsg) || "")),
        });
      } catch (error) {
        settle(
          index,
          false,
          String((error && (error as Error).message) || error || "调用失败")
        );
      }
    });

    // 某些机型不回调时兜底，避免页面一直 loading。
    setTimeout(() => finish(true), 20000);
  });
}
