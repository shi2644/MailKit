/**
 * 日程（S18 列表 / S20 日历）。
 *
 * 数据来自服务端 /schedules（calendar_events），本地只做缓存：
 * 列表按「已完成 / 已过期 / 今天及以后」分组，日历按选中日展示；
 * 点空心圆标记完成，长按/点击手动日程可删除，颜色代表紧急度。
 */

import * as authService from "../../services/auth";
import { pushScheduleSnapshot } from "../../services/calendarSync";
import { describeCalendarEnv } from "../../services/phoneCalendar";
import {
  deleteSchedule,
  fetchAllSchedules,
  refreshSchedules,
  todayKey,
  toggleScheduleDone,
} from "../../services/schedules";
import { getCachedSchedules } from "../../services/scheduleCache";
import type { ScheduleItem, Urgency } from "../../types/models";
import { formatDayLabel, toDateKey } from "../../utils/format";
import {
  getReminderSettings,
  isCalendarSubscribed,
  setCalendarSubscribed,
  setReminderSettings,
} from "../../utils/storage";
import {
  getStatusBarHeight,
  isHarmonyDevice,
  isIosDevice,
} from "../../utils/system";
import { isSchedulePast, parseTimeLabel, toTimestamp } from "../../utils/time";

interface CalendarDay {
  key: string;
  day: number;
  date: string;
  today: boolean;
  selected: boolean;
  dot: Urgency | "";
}

/** 列表视图中的一个日期分组。 */
interface ScheduleGroup {
  date: string;
  label: string;
  items: ScheduleItem[];
  pending: number;
}

const WEEK_HEADERS = ["一", "二", "三", "四", "五", "六", "日"];

/** 订阅快照推送节流：onShow 兜底推送的间隔（写操作仍会立即推送）。 */
const FEED_PUSH_INTERVAL_MS = 60 * 1000;
let lastFeedPushAt = 0;

const URGENCY_WEIGHT: Record<Urgency, number> = {
  urgent: 3,
  soon: 2,
  week: 1,
};

/** 把异常转成可展示的文案。 */
function resolveErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return fallback;
}

/** 组内按开始时间排序。 */
function compareScheduleTime(left: ScheduleItem, right: ScheduleItem): number {
  if (left.start && right.start) {
    return left.start - right.start;
  }
  return `${left.date} ${left.timeLabel}`.localeCompare(
    `${right.date} ${right.timeLabel}`
  );
}

/** 最近的在前面；用于已完成与已过期分区。 */
function compareScheduleTimeDesc(left: ScheduleItem, right: ScheduleItem): number {
  return compareScheduleTime(right, left);
}

interface CalendarEvent {
  title: string;
  startTime: number;
  endTime: number;
  description: string;
}

/** 把日程转换为手机日历事件；无法解析时间的返回 null。 */
function toCalendarEvent(item: ScheduleItem): CalendarEvent | null {
  const parsed = parseTimeLabel(item.timeLabel);
  if (!parsed) {
    return null;
  }
  const startTime = toTimestamp(item.date, parsed.start);
  const endTime = parsed.end
    ? toTimestamp(item.date, parsed.end)
    : startTime + 30 * 60;
  return {
    title: item.title,
    startTime,
    endTime,
    description: [
      item.location ? `地点：${item.location}` : "",
      item.notes || "",
      `${item.source} · 由 MailKit 导入`,
    ]
      .filter(Boolean)
      .join("\n"),
  };
}

/** 转义 ICS 文本字段中的特殊字符。 */
function escapeIcs(value: string): string {
  return value
    .replace(/\\/g, "\\\\")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,")
    .replace(/\n/g, "\\n");
}

/** 秒级时间戳转 ICS UTC 时间（YYYYMMDDTHHMMSSZ）。 */
function toIcsTime(timestamp: number): string {
  const date = new Date(timestamp * 1000);
  const pad = (value: number) => String(value).padStart(2, "0");
  return (
    `${date.getUTCFullYear()}${pad(date.getUTCMonth() + 1)}` +
    `${pad(date.getUTCDate())}T${pad(date.getUTCHours())}` +
    `${pad(date.getUTCMinutes())}${pad(date.getUTCSeconds())}Z`
  );
}

/** 生成包含全部日程的 ICS 文本，每条提前 10 分钟提醒。 */
function buildIcs(events: CalendarEvent[]): string {
  const stamp = toIcsTime(Math.floor(Date.now() / 1000));
  const lines: string[] = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//MailKit//Schedules//CN",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
  ];
  events.forEach((event, index) => {
    lines.push(
      "BEGIN:VEVENT",
      `UID:mailcue-${event.startTime}-${index}@mailcue.ai`,
      `DTSTAMP:${stamp}`,
      `DTSTART:${toIcsTime(event.startTime)}`,
      `DTEND:${toIcsTime(event.endTime)}`,
      `SUMMARY:${escapeIcs(event.title)}`,
      `DESCRIPTION:${escapeIcs(event.description)}`,
      "BEGIN:VALARM",
      "TRIGGER:-PT10M",
      "ACTION:DISPLAY",
      `DESCRIPTION:${escapeIcs(event.title)}`,
      "END:VALARM",
      "END:VEVENT"
    );
  });
  lines.push("END:VCALENDAR");
  return `${lines.join("\r\n")}\r\n`;
}

Page({
  data: {
    statusBarHeight: 44,
    loading: true,
    viewMode: "list" as "list" | "calendar",
    todayLabel: "",
    items: [] as ScheduleItem[],
    groups: [] as ScheduleGroup[],
    expiredItems: [] as ScheduleItem[],
    completedItems: [] as ScheduleItem[],
    completedRecent: [] as ScheduleItem[],
    completedExpanded: false,
    expiredExpanded: true,
    collapsedDates: {} as Record<string, boolean>,
    pendingCount: 0,
    doneCount: 0,
    fromEmailCount: 0,
    searchVisible: false,
    keyword: "",
    year: 0,
    month: 0,
    monthLabel: "",
    weekHeaders: WEEK_HEADERS,
    days: [] as CalendarDay[],
    selectedDate: "",
    selectedLabel: "",
    weekLegend: [
      { label: "紧急", tone: "urgent" },
      { label: "今天", tone: "soon" },
      { label: "本周", tone: "week" },
    ],
    importing: false,
    importRetryCount: 0,
    subscribing: false,
    subscribed: false,
    leadLabel: "提前 10 分钟",
    dayBeforeOn: true,
    isIos: isIosDevice(),
    isHarmony: isHarmonyDevice(),
    calendarButtonLabel: "导入系统日历",
    calendarHint: "一次点击批量写入日历；系统只放行部分时，再点一次即可补齐",
    calendarFeedLabel: "订阅到系统日历（自动同步）›",
    kindLabels: {
      exam: "考试",
      payment: "缴费",
      academic: "学籍",
      assignment: "作业",
      competition: "比赛",
      activity: "活动",
      outdoor: "户外",
      notice: "通知",
    } as Record<string, string>,
  },

  allSchedules: [] as ScheduleItem[],
  pendingEvents: [] as CalendarEvent[],
  /** 搜索防抖定时器。 */
  searchTimer: 0,
  /** 停留页面时按分钟刷新分组，避免日程跨过结束时间后仍留在待办。 */
  minuteTimer: 0,

  onShow() {
    this.syncTabBar();
    if (!authService.isLoggedIn()) {
      wx.reLaunch({ url: "/pages/welcome/index" });
      return;
    }
    const today = new Date();
    const reminder = getReminderSettings();
    const savedCollapsed = wx.getStorageSync("schedule_collapsed_dates");
    const savedCompleted = wx.getStorageSync("schedule_completed_expanded");
    const savedExpired = wx.getStorageSync("schedule_expired_expanded");
    this.setData({
      statusBarHeight: getStatusBarHeight(),
      collapsedDates:
        savedCollapsed && typeof savedCollapsed === "object"
          ? savedCollapsed
          : {},
      completedExpanded: savedCompleted === true,
      expiredExpanded: savedExpired !== false,
      todayLabel: formatDayLabel(today),
      year: today.getFullYear(),
      month: today.getMonth() + 1,
      selectedDate: todayKey(),
      selectedLabel: `${formatDayLabel(today)} 日程`,
      isIos: isIosDevice(),
      isHarmony: isHarmonyDevice(),
      subscribed: isCalendarSubscribed(),
      leadLabel: `提前 ${reminder.leads
        .map((minutes) =>
          minutes >= 60 ? `${minutes / 60} 小时` : `${minutes} 分钟`
        )
        .join(" / ")}`,
      dayBeforeOn: reminder.dayBefore,
    });
    this.refreshCalendarCopy();
    this.refreshAllSchedules();
    this.startMinuteTimer();
  },

  onHide() {
    this.stopMinuteTimer();
  },

  onUnload() {
    this.stopMinuteTimer();
    if (this.searchTimer) {
      clearTimeout(this.searchTimer);
    }
  },

  startMinuteTimer() {
    if (this.minuteTimer) {
      return;
    }
    this.minuteTimer = setInterval(() => {
      if (this.data.viewMode !== "list") {
        return;
      }
      this.applyView();
      this.loadSummary();
    }, 60 * 1000) as unknown as number;
  },

  stopMinuteTimer() {
    if (!this.minuteTimer) {
      return;
    }
    clearInterval(this.minuteTimer);
    this.minuteTimer = 0;
  },

  /** 根据平台、订阅状态与重试数量更新日历按钮文案。 */
  refreshCalendarCopy() {
    let calendarButtonLabel: string;
    let calendarHint: string;
    let calendarFeedLabel: string;
    if (this.data.isHarmony) {
      calendarButtonLabel =
        this.data.importRetryCount > 0
          ? `继续导入剩余 ${this.data.importRetryCount} 条`
          : "导入手机日历";
      calendarHint = "鸿蒙日历暂不支持在线订阅；可批量写入，或用下方导出 .ics 导入";
      calendarFeedLabel = "导出日历文件（鸿蒙）›";
    } else if (this.data.subscribed) {
      calendarButtonLabel = "同步订阅日程";
      calendarHint = "订阅已开启：新增或完成日程会自动同步到日历并提前提醒";
      calendarFeedLabel = "重新获取订阅地址 ›";
    } else if (this.data.isIos) {
      calendarButtonLabel = "订阅到系统日历";
      calendarHint = "点击后按弹窗步骤在系统日历订阅一次，之后新增日程自动同步";
      calendarFeedLabel = "订阅到系统日历（自动同步）›";
    } else {
      calendarButtonLabel =
        this.data.importRetryCount > 0
          ? `继续导入剩余 ${this.data.importRetryCount} 条`
          : "导入系统日历";
      calendarHint = "一次点击批量写入；也可点下方订阅地址让日历自动同步";
      calendarFeedLabel = "订阅到系统日历（自动同步）›";
    }
    this.setData({
      calendarButtonLabel,
      calendarHint,
      calendarFeedLabel,
    });
  },

  /**
   * 回源刷新全部日程后重绘列表、摘要与日历圆点。
   *
   * 先用本地缓存秒开，再向服务端要最新数据；两者都是同一份
   * ScheduleItem 列表，页面只关心最终渲染。
   */
  async refreshAllSchedules() {
    const cached = getCachedSchedules();
    if (cached.length > 0) {
      this.renderSchedules(cached);
    } else {
      this.setData({ loading: true });
    }
    try {
      this.renderSchedules(await refreshSchedules());
    } catch {
      if (cached.length === 0) {
        this.renderSchedules([]);
        wx.showToast({ title: "日程同步失败，请检查网络", icon: "none" });
      }
    }
    // 后台静默推送快照，保证订阅日历拿到最新日程；节流避免每次 onShow 都上传。
    if (Date.now() - lastFeedPushAt >= FEED_PUSH_INTERVAL_MS) {
      lastFeedPushAt = Date.now();
      this.pushCalendarFeed();
    }
  },

  /** 统一渲染入口：列表、摘要、日历圆点。 */
  renderSchedules(items: ScheduleItem[]) {
    this.allSchedules = items;
    this.applyView();
    this.loadSummary();
    this.buildCalendar();
    this.setData({ loading: false });
  },

  /** 把未完成日程上传为订阅快照；失败静默，不影响页面。 */
  async pushCalendarFeed(): Promise<string | null> {
    return pushScheduleSnapshot();
  },

  syncTabBar() {
    const tabBar = typeof this.getTabBar === "function" ? this.getTabBar() : null;
    if (tabBar) {
      tabBar.setData({ selected: 1 });
    }
  },

  loadSummary() {
    const now = Math.floor(Date.now() / 1000);
    const todayItems = this.allSchedules.filter(
      (item) => item.date === todayKey()
    );
    this.setData({
      pendingCount: todayItems.filter(
        (item) => !item.done && !isSchedulePast(item, now)
      ).length,
      doneCount: todayItems.filter((item) => item.done).length,
      fromEmailCount: todayItems.filter((item) => item.sourceType === "email").length,
    });
  },

  /** 按当前视图模式重绘：列表分待办/已过期/已完成，日历只显示选中日。 */
  applyView() {
    const keyword = this.data.keyword;
    if (this.data.viewMode === "calendar") {
      const dayItems = this.allSchedules.filter(
        (item) => item.date === this.data.selectedDate
      );
      this.setData({
        items: this.filterByKeyword(dayItems, keyword),
        groups: [],
        expiredItems: [],
        completedItems: [],
        completedRecent: [],
      });
      return;
    }
    const filtered = this.filterByKeyword(this.allSchedules, keyword);
    const now = Math.floor(Date.now() / 1000);
    const expired = filtered
      .filter((item) => !item.done && isSchedulePast(item, now))
      .sort(compareScheduleTimeDesc);
    // 结束时间已过的日程按完成状态归入「已完成 / 已过期」；
    // 日期分组只保留尚未结束的日程，进行中的日程仍留在今天。
    const inPlace = filtered.filter((item) => !isSchedulePast(item, now));
    const completed = filtered
      .filter((item) => item.done && isSchedulePast(item, now))
      .sort(
        (left, right) =>
          (right.completedAt || 0) - (left.completedAt || 0)
      );
    const weekAgo = Date.now() - 7 * 86400000;
    const recentCompleted = completed.filter((item) => {
      if (item.completedAt) {
        return item.completedAt * 1000 >= weekAgo;
      }
      return new Date(`${item.date}T23:59:59`).getTime() >= weekAgo;
    });
    this.setData({
      groups: this.groupByDate(inPlace),
      items: [],
      expiredItems: expired,
      completedItems: completed,
      completedRecent: recentCompleted,
    });
  },

  /** 把全部日程按日期分桶，便于列表完整展示。 */
  groupByDate(items: ScheduleItem[]): ScheduleGroup[] {
    const buckets = new Map<string, ScheduleItem[]>();
    for (const item of items) {
      const bucket = buckets.get(item.date);
      if (bucket) {
        bucket.push(item);
      } else {
        buckets.set(item.date, [item]);
      }
    }
    return Array.from(buckets.entries())
      .sort(([left], [right]) => left.localeCompare(right))
      .map(([date, list]) => ({
        date,
        label: this.describeDay(date),
        items: list.slice().sort(compareScheduleTime),
        pending: list.filter((item) => !item.done).length,
      }));
  },

  /** 今天 / 明天 / 昨天 + 月日星期。 */
  describeDay(date: string): string {
    const [year, month, day] = date.split("-").map(Number);
    const target = new Date(year, month - 1, day);
    const base = formatDayLabel(target);
    const startOfDay = (value: Date) =>
      new Date(
        value.getFullYear(),
        value.getMonth(),
        value.getDate()
      ).getTime();
    const diff = Math.round(
      (startOfDay(target) - startOfDay(new Date())) / 86400000
    );
    if (diff === 0) {
      return `今天 · ${base}`;
    }
    if (diff === 1) {
      return `明天 · ${base}`;
    }
    if (diff === -1) {
      return `昨天 · ${base}`;
    }
    return base;
  },

  filterByKeyword(items: ScheduleItem[], keyword: string): ScheduleItem[] {
    const query = keyword.trim().toLowerCase();
    if (!query) {
      return items;
    }
    return items.filter((item) => item.title.toLowerCase().includes(query));
  },

  onViewModeTap(event: { currentTarget: { dataset: { mode: "list" | "calendar" } } }) {
    const mode = event.currentTarget.dataset.mode;
    if (mode === this.data.viewMode) {
      return;
    }
    this.setData({ viewMode: mode });
    if (mode === "calendar") {
      this.buildCalendar();
    }
    this.applyView();
  },

  /** 本地计算某月每天的圆点颜色，取当日最高紧急度。 */
  monthDots(year: number, month: number): Record<string, Urgency> {
    const prefix = `${year}-${month < 10 ? `0${month}` : month}`;
    const dots: Record<string, Urgency> = {};
    for (const item of this.allSchedules) {
      if (!item.date.startsWith(prefix) || item.done) {
        continue;
      }
      const current = dots[item.date];
      if (!current || URGENCY_WEIGHT[item.urgency] > URGENCY_WEIGHT[current]) {
        dots[item.date] = item.urgency;
      }
    }
    return dots;
  },

  buildCalendar() {
    const { year, month, selectedDate } = this.data;
    const dots = this.monthDots(year, month);
    const first = new Date(year, month - 1, 1);
    const offset = (first.getDay() + 6) % 7; // 周一为首日
    const total = new Date(year, month, 0).getDate();
    const todayStr = todayKey();

    const days: CalendarDay[] = [];
    for (let index = 0; index < offset; index += 1) {
      days.push({ key: `blank-${index}`, day: 0, date: "", today: false, selected: false, dot: "" });
    }
    for (let day = 1; day <= total; day += 1) {
      const date = toDateKey(new Date(year, month - 1, day));
      days.push({
        key: date,
        day,
        date,
        today: date === todayStr,
        selected: date === selectedDate,
        dot: dots[date] || "",
      });
    }

    this.setData({
      days,
      monthLabel: `${year} 年 ${month} 月`,
    });
  },

  onPrevMonth() {
    const { year, month } = this.data;
    const prev = month === 1 ? { year: year - 1, month: 12 } : { year, month: month - 1 };
    this.setData(prev);
    this.buildCalendar();
  },

  onNextMonth() {
    const { year, month } = this.data;
    const next = month === 12 ? { year: year + 1, month: 1 } : { year, month: month + 1 };
    this.setData(next);
    this.buildCalendar();
  },

  onDayTap(event: { currentTarget: { dataset: { date: string } } }) {
    const date = event.currentTarget.dataset.date;
    if (!date) {
      return;
    }
    const parts = date.split("-").map(Number);
    const label = formatDayLabel(new Date(parts[0], parts[1] - 1, parts[2]));
    this.setData({
      selectedDate: date,
      selectedLabel: `${label} 日程`,
      days: this.data.days.map((day) => ({ ...day, selected: day.date === date })),
    });
    this.applyView();
  },

  async onToggleDone(event: { currentTarget: { dataset: { id: string } } }) {
    await this.toggleById(event.currentTarget.dataset.id);
  },

  /** 切换完成状态并重绘当前视图。 */
  async toggleById(id: string) {
    try {
      await toggleScheduleDone(id);
    } catch (error) {
      wx.showToast({
        title: resolveErrorMessage(error, "更新失败，请重试"),
        icon: "none",
      });
      return;
    }
    this.allSchedules = await fetchAllSchedules();
    this.applyView();
    this.loadSummary();
    this.buildCalendar();
  },

  onAddSchedule() {
    wx.navigateTo({ url: "/pages/add-schedule/index" });
  },

  persistViewState() {
    wx.setStorageSync(
      "schedule_collapsed_dates",
      this.data.collapsedDates
    );
    wx.setStorageSync(
      "schedule_completed_expanded",
      this.data.completedExpanded
    );
    wx.setStorageSync("schedule_expired_expanded", this.data.expiredExpanded);
  },

  onToggleCompleted() {
    this.setData({ completedExpanded: !this.data.completedExpanded });
    this.persistViewState();
  },

  onToggleExpired() {
    this.setData({ expiredExpanded: !this.data.expiredExpanded });
    this.persistViewState();
  },

  onToggleDate(event: { currentTarget: { dataset: { date: string } } }) {
    const date = event.currentTarget.dataset.date;
    const collapsedDates = { ...this.data.collapsedDates };
    collapsedDates[date] = !collapsedDates[date];
    this.setData({ collapsedDates });
    this.persistViewState();
  },

  onOpenTimeline() {
    wx.navigateTo({ url: "/pages/schedule-timeline/index" });
  },

  onRowLongPress(event: {
    currentTarget: { dataset: { id: string } };
  }) {
    const id = event.currentTarget.dataset.id;
    if (id) {
      this.confirmDelete(id);
    }
  },

  onOpenAllSchedules() {
    wx.navigateTo({ url: "/pages/all-schedules/index" });
  },

  /** 打开 CalDAV 账户页：添加一次账户后系统日历自动同步。 */
  onOpenCaldav() {
    wx.navigateTo({ url: "/pages/calendar-sync/index" });
  },

  /**
   * 导入系统日历。
   *
   * iOS 的 addPhoneCalendar 必须在点击的同步调用栈内调用，且一次只加一个事件。
   * 这里在同一个点击栈里同步发起全部写入（不 await、不绕异步），
   * 让系统把它们视为同一次用户操作；若系统仍只放行部分，
   * 按钮会变成「继续导入剩余 N 条」，再点一次补齐，直到全部完成。
   */
  onImportCalendar() {
    if (this.data.importing) {
      return;
    }
    if (this.data.subscribed && !this.data.isHarmony) {
      this.onSyncSubscription();
      return;
    }
    // iOS 无法可靠地批量写系统日历：按钮直接走订阅流程。
    if (this.data.isIos) {
      void this.onSubscribeCalendar();
      return;
    }
    const env = describeCalendarEnv();
    if (env === "devtools") {
      wx.showModal({
        title: "开发者工具不支持",
        content:
          "写系统日历只能在真机上使用。请点击「预览」或「真机调试」，用手机扫码后重试。",
        showCancel: false,
      });
      return;
    }
    if (env === "unsupported") {
      if (this.data.isHarmony) {
        this.onHarmonyCalendarExport();
        return;
      }
      wx.showToast({ title: "当前微信版本不支持写入日历", icon: "none" });
      return;
    }

    if (this.pendingEvents.length > 0) {
      this.runCalendarBurst(this.pendingEvents);
      return;
    }

    if (this.allSchedules.length === 0) {
      wx.showToast({ title: "日程加载中，请稍后重试", icon: "none" });
      return;
    }
    const events = this.collectCalendarEvents();
    if (events.length === 0) {
      wx.showToast({ title: "没有可导入的日程", icon: "none" });
      return;
    }
    this.runCalendarBurst(events);
  },

  /** 收集当前未完成、可转换为系统日历的日程。 */
  collectCalendarEvents(): CalendarEvent[] {
    return this.allSchedules
      .filter((item) => !item.done)
      .map(toCalendarEvent)
      .filter((event): event is CalendarEvent => event !== null);
  },

  /** 在同一个点击栈内同步批量写入，逐条统计结果。 */
  runCalendarBurst(events: CalendarEvent[]) {
    if (typeof wx.addPhoneCalendar !== "function") {
      wx.showToast({ title: "当前微信版本不支持写入日历", icon: "none" });
      return;
    }

    // iOS 上微信的回调不可靠且每次点击只放行一条：
    // 这里只提交第一条，1.2 秒后恢复按钮，剩余留给下一次点击。
    if (this.data.isIos) {
      this.setData({ importing: true });
      const event = events[0];
      try {
        wx.addPhoneCalendar({
          title: event.title,
          startTime: event.startTime,
          endTime: event.endTime,
          description: event.description,
          alarm: true,
          alarmOffset: 10 * 60,
          success: () => undefined,
          fail: () => undefined,
        });
      } catch {
        // 回调不可靠，忽略异常，按提交处理。
      }
      setTimeout(() => {
        const remaining = events.slice(1);
        this.pendingEvents = remaining;
        this.setData({
          importing: false,
          importRetryCount: remaining.length,
        });
        wx.showToast({
          title: remaining.length
            ? `已导入 1 条，剩余 ${remaining.length} 条`
            : "已导入到手机日历",
          icon: "none",
        });
      }, 1200);
      return;
    }

    this.setData({ importing: true });
    const results: boolean[] = new Array(events.length).fill(false);
    const settledFlags: boolean[] = new Array(events.length).fill(false);
    let lastError = "";
    let settled = 0;
    let finished = false;

    const finish = (timedOut = false) => {
      if (finished) {
        return;
      }
      finished = true;
      const failed = events.filter((_, i) => !results[i]);
      this.pendingEvents = failed;
      this.setData({
        importing: false,
        importRetryCount: failed.length,
      });
      if (timedOut && settled < events.length) {
        wx.showToast({
          title: "等待系统响应超时，请重试或检查日历权限",
          icon: "none",
        });
        return;
      }
      this.reportCalendarBurst(
        events.length - failed.length,
        events.length,
        failed,
        lastError
      );
    };

    const settle = (index: number, ok: boolean, errorMessage = "") => {
      if (settledFlags[index]) {
        return;
      }
      settledFlags[index] = true;
      results[index] = ok;
      if (!ok && !lastError) {
        lastError = errorMessage;
      }
      settled += 1;
      if (settled >= events.length) {
        finish();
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
          alarmOffset: 10 * 60,
          success: () => settle(index, true),
          fail: (error: { errMsg?: string }) =>
            settle(index, false, String((error && error.errMsg) || "")),
        });
      } catch (error) {
        // 某些机型/版本会直接抛错而不回调，按失败处理，避免卡住按钮。
        settle(
          index,
          false,
          String((error && (error as Error).message) || error || "调用失败")
        );
      }
    });

    // 兜底：任何回调都没回来时，20 秒后恢复按钮并提示；不误报系统错误。
    setTimeout(() => finish(true), 20000);
  },

  /** 汇总批量结果；仍有剩余时提示再点一次补齐。 */
  reportCalendarBurst(
    success: number,
    total: number,
    failed: CalendarEvent[],
    lastError: string
  ) {
    if (failed.length === 0) {
      wx.showToast({
        title: `已导入 ${success} 项，提前 10 分钟提醒`,
        icon: "none",
      });
      return;
    }
    if (success > 0) {
      wx.showToast({
        title: `已导入 ${success}/${total}，再点一次补齐`,
        icon: "none",
      });
      return;
    }
    if (/cancel/i.test(lastError)) {
      wx.showToast({ title: "已取消", icon: "none" });
      return;
    }

    if (/auth|deny|permission|隐私|日历/i.test(lastError)) {
      wx.showModal({
        title: "需要日历权限",
        content:
          "微信还没有得到日历权限。请到 iPhone「设置 → 隐私与安全性 → 日历」允许微信访问，或「设置 → 微信 → 日历」打开开关后重试。",
        showCancel: false,
        confirmText: "知道了",
      });
      return;
    }

    wx.showModal({
      title: "系统拦截了批量写入",
      content: lastError
        ? `系统返回：${lastError}\n可以再点一次按钮继续，或改用文件导入。`
        : "可以再点一次按钮继续，或改用文件导入。",
      confirmText: "文件导入",
      cancelText: "再试一次",
      success: (result: { confirm: boolean }) => {
        if (result.confirm) {
          this.shareIcsFile(failed);
        }
      },
    });
  },

  /** 多条日程：生成 .ics 文件并分享，用系统日历批量导入。 */
  shareIcsFile(events: CalendarEvent[]) {
    const fileSystem = wx.getFileSystemManager();
    const userDataPath = String(
      (wx as unknown as { env: { USER_DATA_PATH: string } }).env.USER_DATA_PATH
    );
    const filePath = `${userDataPath}/mailcue-schedules.ics`;

    this.setData({ importing: true });
    fileSystem.writeFile({
      filePath,
      data: buildIcs(events),
      encoding: "utf8",
      success: () => {
        wx.shareFileMessage({
          filePath,
          fileName: "MailKit日程.ics",
          success: () => {
            this.setData({ importing: false });
            wx.showToast({
              title: "打开文件，用日历导入全部",
              icon: "none",
            });
          },
          fail: (error: { errMsg?: string }) => {
            this.setData({ importing: false });
            const message = String((error && error.errMsg) || "");
            if (/cancel/i.test(message)) {
              return;
            }
            this.showIcsGuide();
          },
        });
      },
      fail: () => {
        this.setData({ importing: false });
        wx.showToast({ title: "生成日历文件失败", icon: "none" });
      },
    });
  },

  showIcsGuide() {
    wx.showModal({
      title: "导入方式",
      content:
        "请把生成的 MailKit日程.ics 分享到「文件传输助手」，在聊天中打开文件，选择「用其他应用打开 → 日历」，即可一次性添加全部日程。",
      showCancel: false,
      confirmText: "知道了",
    });
  },

  /** 已订阅：按钮变为「同步订阅日程」，手动触发一次快照同步。 */
  async onSyncSubscription() {
    this.setData({ importing: true });
    wx.showLoading({ title: "同步日程", mask: true });
    const url = await this.pushCalendarFeed();
    wx.hideLoading();
    this.setData({ importing: false });
    if (!url) {
      wx.showToast({ title: "同步失败，请检查网络", icon: "none" });
      return;
    }
    wx.showToast({ title: "已同步，日历将自动更新", icon: "none" });
  },

  /** 生成日历订阅地址：订阅一次后，日程变化自动同步。 */
  async onSubscribeCalendar() {
    if (this.data.isHarmony) {
      this.onHarmonyCalendarExport();
      return;
    }
    if (this.data.subscribing) {
      return;
    }
    this.setData({ subscribing: true });
    wx.showLoading({ title: "生成订阅地址", mask: true });
    const url = await this.pushCalendarFeed();
    wx.hideLoading();
    this.setData({ subscribing: false });

    if (!url) {
      wx.showToast({ title: "生成失败，请稍后重试", icon: "none" });
      return;
    }

    wx.setClipboardData({
      data: url,
      success: () => {
        const guide = this.data.isIos
          ? "iPhone：设置 → 日历 → 账户 → 添加账户 → 其他 → 添加已订阅的日历，粘贴地址并保存。"
          : "Android：打开系统日历的「添加日历 / 订阅日历 / 通过网址添加」，粘贴地址并保存。不同品牌入口不同；Google 日历可在网页版「其他日历 → 通过网址添加」。";
        wx.showModal({
          title: "订阅地址已复制",
          content: `${guide}\n\n完成后回到这里点「已完成订阅」。之后新增或完成日程都会自动同步并提前提醒。`,
          confirmText: "已完成订阅",
          cancelText: "稍后再说",
          success: (result: { confirm: boolean }) => {
            if (!result.confirm) {
              return;
            }
            setCalendarSubscribed(true);
            this.setData({ subscribed: true });
            wx.showToast({
              title: "订阅已开启，新日程自动提醒",
              icon: "none",
            });
          },
        });
      },
    });
  },

  /** 鸿蒙系统日历不支持在线 ICS 订阅，改为导出 .ics 文件导入。 */
  onHarmonyCalendarExport() {
    const events = this.collectCalendarEvents();
    if (events.length === 0) {
      wx.showToast({ title: "没有可导出的日程", icon: "none" });
      return;
    }
    wx.showModal({
      title: "鸿蒙日历导入方式",
      content:
        "鸿蒙系统日历暂不支持在线 ICS 订阅自动刷新。可以导出 .ics 文件，在系统日历中一次性导入；之后日程有变化时需要重新导出并导入。",
      confirmText: "导出文件",
      cancelText: "取消",
      success: (result: { confirm: boolean }) => {
        if (result.confirm) {
          this.shareIcsFile(events);
        }
      },
    });
  },

  /** 提醒设置：默认提前时间 + 重要日程是否提前一天。 */
  onReminderSettings() {
    wx.navigateTo({ url: "/pages/reminder-settings/index" });
  },

  /** 说明如何在日历 App 里刷新订阅内容。 */
  onCalendarRefreshHelp() {
    let content: string;
    if (this.data.isHarmony) {
      content =
        "鸿蒙系统日历目前不支持在线 ICS 订阅自动刷新。请在日程页重新导出 .ics 文件，再在系统日历中导入；也可以使用 Outlook / Google 日历订阅后，把账户同步到鸿蒙日历。";
    } else if (this.data.isIos) {
      content =
        "iPhone：打开「日历」App，点底部「日历」，在列表页下拉即可刷新订阅内容。也可到「设置 → 日历 → 账户 → 获取新数据」把获取方式设为推送。订阅日历由系统定期刷新，通常几小时一次。";
    } else {
      content =
        "Android：打开日历 App 的账户 / 订阅日历设置，选择 MailKit 日程后点刷新。Google 日历通常在后台自动同步，也可在网页版日历设置中手动刷新；刷新频率由系统决定。";
    }
    wx.showModal({
      title: "刷新订阅日历",
      content,
      showCancel: false,
      confirmText: "知道了",
    });
  },

  /** iPhone：复制未完成日程清单，配合「快捷指令」导入提醒事项。 */
  onCopyReminderList() {
    const lines = this.allSchedules
      .filter((item) => !item.done)
      .map((item) => {
        const parsed = parseTimeLabel(item.timeLabel);
        const [, month, day] = item.date.split("-").map(Number);
        const time = parsed ? parsed.start : item.timeLabel;
        return `${item.title} · ${month} 月 ${day} 日 ${time}`;
      });
    if (lines.length === 0) {
      wx.showToast({ title: "没有可导入的日程", icon: "none" });
      return;
    }
    wx.setClipboardData({
      data: lines.join("\n"),
      success: () => {
        wx.showModal({
          title: "已复制到剪贴板",
          content:
            "小程序无法直接写入「提醒事项」。首次请在 iPhone「快捷指令」App 新建快捷指令：获取剪贴板 → 按换行拆分文本 → 重复每个项目 → 添加新提醒事项；之后点这里复制，再运行该快捷指令即可批量生成。",
          showCancel: false,
          confirmText: "知道了",
        });
      },
    });
  },

  /** 邮件日程点开邮件原文；手动日程提供完成/删除操作。 */
  onItemTap(
    event: { currentTarget: { dataset: { emailId?: string; id?: string } } }
  ) {
    const { emailId, id } = event.currentTarget.dataset;
    if (emailId) {
      wx.navigateTo({ url: `/pages/email-detail/index?id=${emailId}` });
      return;
    }
    if (!id) {
      return;
    }
    const item = this.allSchedules.find((schedule) => schedule.id === id);
    if (!item) {
      return;
    }
    wx.showActionSheet({
      itemList: [item.done ? "标记为未完成" : "标记为完成", "删除日程"],
      success: (result: { tapIndex: number }) => {
        if (result.tapIndex === 0) {
          void this.toggleById(id);
        } else if (result.tapIndex === 1) {
          this.confirmDelete(id);
        }
      },
    });
  },

  /** 删除前二次确认；删除后刷新列表与订阅快照。 */
  confirmDelete(id: string) {
    wx.showModal({
      title: "删除日程",
      content: "删除后，这条日程也会从订阅日历中移除。",
      confirmText: "删除",
      confirmColor: "#d0483f",
      cancelText: "取消",
      success: async (result: { confirm: boolean }) => {
        if (!result.confirm) {
          return;
        }
        try {
          await deleteSchedule(id);
        } catch (error) {
          wx.showToast({
            title: resolveErrorMessage(error, "删除失败，请重试"),
            icon: "none",
          });
          return;
        }
        this.allSchedules = await fetchAllSchedules();
        this.applyView();
        this.loadSummary();
        this.buildCalendar();
        wx.showToast({ title: "已删除", icon: "none" });
      },
    });
  },

  /** 下拉刷新：从服务端重新拉取日程。 */
  async onPullDownRefresh() {
    await this.refreshAllSchedules();
    wx.stopPullDownRefresh();
  },

  onSearchToggle() {
    const next = !this.data.searchVisible;
    this.setData({ searchVisible: next, keyword: next ? this.data.keyword : "" });
    this.applyView();
  },

  onKeywordInput(event: { detail: { value: string } }) {
    this.setData({ keyword: event.detail.value });
    if (this.searchTimer) {
      clearTimeout(this.searchTimer);
    }
    this.searchTimer = setTimeout(() => {
      this.applyView();
    }, 250) as unknown as number;
  },
});
