/**
 * 邮件详情（S07）。
 *
 * 展示结构（P0-4 分层）：主题、发件人、TL;DR 卡片、关键信息字段
 * （需要你/时间/截止/地点/链接，时间可一键加日程）、附件，
 * 以及折叠的「完整摘要」（summary 全文、低置信度时间、报名明细、
 * 注意事项、补充信息）；原文在新页面查看。
 */

import {
  buildAnalysisView,
  buildScheduleTitle,
  detectScheduleKind,
} from "../../services/analysis";
import type {
  EventCardView,
  FieldView,
  TimeNodeView,
} from "../../services/analysis";
import { openAttachmentWithFallback } from "../../services/attachments";
import { fetchEmail, submitEmailFeedback } from "../../services/emails";
import { openMailLink } from "../../services/links";
import {
  addPhoneCalendarBurst,
  describeCalendarEnv,
} from "../../services/phoneCalendar";
import type {
  PhoneCalendarBurstResult,
  PhoneCalendarEvent,
} from "../../services/phoneCalendar";
import { ApiError } from "../../services/request";
import {
  addSchedules,
  deleteSchedule,
  fetchAllSchedules,
} from "../../services/schedules";
import type { ScheduleDraftInput } from "../../services/schedules";
import type {
  EmailRecord,
  ScheduleItem,
} from "../../types/models";
import { goBack } from "../../utils/navigate";
import { clearTokens, getReminderSettings } from "../../utils/storage";
import {
  getStatusBarHeight,
  isHarmonyDevice,
  isIosDevice,
} from "../../utils/system";
import { toTimestamp } from "../../utils/time";

/** 时间节点 → 服务端日程入参。 */
function toDraftInput(
  node: TimeNodeView,
  title: string,
  emailId: string,
  extra: { notes?: string; location?: string } = {}
): ScheduleDraftInput {
  const kind = detectScheduleKind(`${node.label} ${title}`);
  return {
    title,
    timeLabel: node.allDay
      ? "全天"
      : node.endTime
        ? `${node.startTime} – ${node.endTime}`
        : node.startTime,
    urgency: node.urgency,
    date: node.date,
    endDate: node.endDate,
    allDay: node.allDay,
    source: "email",
    sourceEmailId: emailId,
    kind,
    location: extra.location,
    notes: extra.notes,
  };
}

/** 时间节点 → 手机系统日历事件。 */
function toPhoneCalendarEvent(
  node: TimeNodeView,
  title: string,
  subject: string,
  extra: { notes?: string; location?: string } = {}
): PhoneCalendarEvent {
  const startDate = node.date;
  const endDate = node.endDate || node.date;
  const startTime = node.allDay
    ? toTimestamp(startDate, "00:00")
    : toTimestamp(startDate, node.startTime);
  let endTime = node.allDay
    ? toTimestamp(endDate, "00:00") + 24 * 60 * 60
    : node.endTime
      ? toTimestamp(endDate, node.endTime)
      : startTime + 30 * 60;
  if (endTime <= startTime) {
    endTime = startTime + 30 * 60;
  }
  const settings = getReminderSettings();
  const description = [
    extra.notes || "",
    extra.location ? `地点：${extra.location}` : "",
    node.label,
    `来自邮件：${subject}`,
  ]
    .filter(Boolean)
    .join("\n")
    .slice(0, 1000);
  return {
    title: title.slice(0, 50),
    startTime,
    endTime,
    description,
    alarmOffset: (settings.leads[0] || settings.lead) * 60,
  };
}

/** 二次确认弹窗；返回用户是否确认。 */
function confirmAction(
  title: string,
  content: string,
  confirmText: string
): Promise<boolean> {
  return new Promise<boolean>((resolve) => {
    wx.showModal({
      title,
      content,
      confirmText,
      confirmColor: "#d70015",
      success: (result: { confirm: boolean }) => resolve(Boolean(result.confirm)),
      fail: () => resolve(false),
    });
  });
}

/** 已存在同来源、同开始时间的日程时，把时间节点标为已加入。 */
function markAddedNodes(
  nodes: TimeNodeView[],
  schedules: ScheduleItem[],
  emailId: string
): TimeNodeView[] {
  const byStart = new Map<number, ScheduleItem>();
  schedules
    .filter((item) => item.emailId === emailId && item.start)
    .forEach((item) => {
      byStart.set(Number(item.start), item);
    });
  return nodes.map((node) => {
    const start = node.canAdd
      ? toTimestamp(node.date, node.startTime || "00:00")
      : 0;
    const schedule = start ? byStart.get(start) : undefined;
    return {
      ...node,
      added: Boolean(schedule),
      scheduleId: schedule?.id || "",
    };
  });
}

Page({
  data: {
    statusBarHeight: 44,
    loading: true,
    email: null as EmailRecord | null,
    senderName: "",
    summary: "",
    summaryTruncated: false,
    scheduleSummary: "",
    /** 关键信息字段：需要你/时间/截止/地点/链接。 */
    fields: [] as FieldView[],
    /** 高置信度时间节点（与 fields 中 time 字段一一对应）。 */
    timeNodes: [] as TimeNodeView[],
    /** 低置信度时间线索：折叠在完整摘要里，仍可手动加日程。 */
    lowConfidenceTimes: [] as TimeNodeView[],
    /** 多事件邮件（≥2 件事）：每事件一张卡片，可单独加日程。 */
    eventCards: [] as EventCardView[],
    multiEvent: false,
    keyPoints: [] as Array<{
      subject: string;
      location: string;
      channel: string;
      fee: string;
      materialsText: string;
      links: Array<{ description: string; url: string }>;
    }>,
    notes: [] as string[],
    precautions: [] as string[],
    hasAnalysis: false,
    hasDetail: false,
    showDetail: false,
    /** 存在可一键添加的时间节点（页面级或事件卡内）。 */
    hasBulkTimes: false,
    isIos: false,
    isHarmony: false,
    bulkAdding: false,
    calendarRetryCount: 0,
    bulkButtonLabel: "一键添加全部到手机日历",
    bulkHint: "非 iOS：一次写入 MailKit 日程和手机系统日历",
    openingId: "",
    textPreview: "",
    textPreviewName: "",
  },

  emailId: "",
  addingSchedule: false,
  calendarRetryEvents: [] as PhoneCalendarEvent[],
  /** 详情加载序号：只让最后一次加载的结果落盘。 */
  loadSeq: 0,
  prefetchingOriginal: false,

  onLoad(query: { id?: string }) {
    this.emailId = query.id || "";
    this.setData({
      statusBarHeight: getStatusBarHeight(),
      isIos: isIosDevice(),
      isHarmony: isHarmonyDevice(),
    });
    this.refreshBulkCopy();
  },

  onBack() {
    goBack();
  },

  onShow() {
    this.load();
  },

  async load() {
    const seq = ++this.loadSeq;
    try {
      // 首屏只取研判与附件元数据；原文由「查看原邮件」按需加载。
      const email = await fetchEmail(this.emailId, { includeBody: false });
      if (seq !== this.loadSeq) {
        return;
      }
      if (email) {
        email.attachments = email.attachments.filter(
          (attachment) =>
            !(attachment.contentType || "").startsWith("image/")
        );
      }
      const view = buildAnalysisView(email?.analysis ?? null);
      this.setData({
        loading: false,
        email,
        senderName: view.fromName || email?.sender || "",
        summary: view.summary,
        summaryTruncated: view.summaryTruncated,
        scheduleSummary: view.scheduleSummary,
        fields: view.fields,
        timeNodes: view.timeNodes,
        lowConfidenceTimes: view.lowConfidenceTimes,
        eventCards: view.eventCards,
        multiEvent: view.eventCards.length > 0,
        hasBulkTimes: Boolean(
          view.timeNodes.some((node) => node.canAdd) ||
            view.eventCards.some((card) =>
              card.timeNodes.some((node) => node.canAdd)
            )
        ),
        keyPoints: view.keyPoints.map((point) => ({
          subject: point.subject,
          location: point.location,
          channel: point.channel,
          fee: point.fee,
          materialsText: point.materialsText,
          links: point.links,
        })),
        notes: view.notes,
        precautions: view.precautions,
        hasAnalysis: view.hasAnalysis,
        hasDetail: view.hasDetail,
        showDetail: false,
      });
      // 详情先出来；已加入日程的对勾在后台补齐，不阻塞首屏。
      void this.applyScheduleMarks(seq);
      // Wi-Fi 下空闲后预取原文，打开「查看原邮件」时直接命中缓存。
      void this.prefetchOriginal(seq);
    } catch (error) {
      if (seq !== this.loadSeq) {
        return;
      }
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      this.setData({ loading: false, email: null });
    }
  },

  /** 隐式加载日程，把已写入的时间节点标成对勾；失败保持加号可用。 */
  async applyScheduleMarks(seq: number) {
    let schedules: ScheduleItem[];
    try {
      schedules = await fetchAllSchedules();
    } catch {
      return;
    }
    if (seq !== this.loadSeq) {
      return;
    }
    const merge = (nodes: TimeNodeView[]): TimeNodeView[] => {
      const marked = markAddedNodes(nodes, schedules, this.emailId);
      return marked.map((node, index) => ({
        ...node,
        added: node.added || Boolean(nodes[index]?.added),
        scheduleId: node.scheduleId || nodes[index]?.scheduleId || "",
      }));
    };
    this.setData({
      timeNodes: merge(this.data.timeNodes),
      lowConfidenceTimes: merge(this.data.lowConfidenceTimes),
      eventCards: this.data.eventCards.map((card) => ({
        ...card,
        timeNodes: merge(card.timeNodes),
      })),
    });
  },

  /**
   * 仅在 Wi-Fi 下预取原文：蜂窝网络不提前消耗流量，
   * 用户点「查看原邮件」时再按需加载。
   */
  async prefetchOriginal(seq: number) {
    if (this.prefetchingOriginal) {
      return;
    }
    this.prefetchingOriginal = true;
    try {
      const network = await new Promise<string>((resolve) => {
        if (typeof wx.getNetworkType !== "function") {
          resolve("");
          return;
        }
        wx.getNetworkType({
          success: (result: { networkType?: string }) =>
            resolve(result.networkType || ""),
          fail: () => resolve(""),
        });
      });
      if (network !== "wifi") {
        return;
      }
      await new Promise<void>((resolve) => setTimeout(resolve, 1200));
      if (seq !== this.loadSeq) {
        return;
      }
      await fetchEmail(this.emailId, { includeBody: true });
    } catch {
      // 预取失败不影响详情页，打开原文时会重新请求。
    } finally {
      this.prefetchingOriginal = false;
    }
  },

  /** 展开/收起完整摘要。 */
  onToggleDetail() {
    this.setData({ showDetail: !this.data.showDetail });
  },

  /** 点击时间节点的小加号：按研判 JSON 的日期/时刻直接写入日程。 */
  async onAddTime(event: {
    currentTarget: { dataset: { index: number } };
  }) {
    const index = Number(event.currentTarget.dataset.index);
    const node = this.data.timeNodes[index];
    if (!node) {
      return;
    }
    await this.toggleSchedule({
      node,
      setPath: `timeNodes[${index}]`,
      title: this.pageScheduleTitle(),
    });
  },

  /** 事件卡内的时间节点：用该事件的标题单独加日程。 */
  async onAddEventTime(event: {
    currentTarget: { dataset: { cardIndex: number; timeIndex: number } };
  }) {
    const cardIndex = Number(event.currentTarget.dataset.cardIndex);
    const timeIndex = Number(event.currentTarget.dataset.timeIndex);
    const card = this.data.eventCards[cardIndex];
    const node = card?.timeNodes[timeIndex];
    if (!card || !node) {
      return;
    }
    await this.toggleSchedule({
      node,
      setPath: `eventCards[${cardIndex}].timeNodes[${timeIndex}]`,
      title: buildScheduleTitle(
        card.scheduleSummary,
        card.summary,
        this.data.email?.subject || ""
      ),
    });
  },

  /**
   * 低置信度时间线索：用户已看到提醒，确认后仍可手动写入日程。
   * 不给「一键全部」入口，避免自动采纳低置信度信息。
   */
  async onAddLowTime(event: {
    currentTarget: { dataset: { index: number } };
  }) {
    const index = Number(event.currentTarget.dataset.index);
    const node = this.data.lowConfidenceTimes[index];
    if (!node) {
      return;
    }
    await this.toggleSchedule({
      node,
      setPath: `lowConfidenceTimes[${index}]`,
      title: this.pageScheduleTitle(),
    });
  },

  /** 页面级（整体摘要）的日程标题。 */
  pageScheduleTitle(): string {
    return buildScheduleTitle(
      this.data.scheduleSummary,
      this.data.summary,
      this.data.email?.subject || ""
    );
  },

  /** 加入日程时自动补齐的备注与地点。 */
  scheduleExtra(): { notes?: string; location?: string } {
    const locationField = this.data.fields.find(
      (field) => field.key === "location"
    );
    return {
      notes: this.data.summary || undefined,
      location: locationField?.value || undefined,
    };
  },

  /** 收集全部未加入的高置信度时间节点（页面级 + 各事件卡内）。 */
  collectPendingTargets(): Array<{
    node: TimeNodeView;
    setPath: string;
    title: string;
  }> {
    const targets: Array<{
      node: TimeNodeView;
      setPath: string;
      title: string;
    }> = [];
    this.data.timeNodes.forEach((node, index) => {
      if (node.canAdd && !node.added) {
        targets.push({
          node,
          setPath: `timeNodes[${index}]`,
          title: this.pageScheduleTitle(),
        });
      }
    });
    this.data.eventCards.forEach((card, cardIndex) => {
      const title = buildScheduleTitle(
        card.scheduleSummary,
        card.summary,
        this.data.email?.subject || ""
      );
      card.timeNodes.forEach((node, timeIndex) => {
        if (node.canAdd && !node.added) {
          targets.push({
            node,
            setPath: `eventCards[${cardIndex}].timeNodes[${timeIndex}]`,
            title,
          });
        }
      });
    });
    return targets;
  },

  /** 加号 ↔ 对勾：写入日程或确认后删除。 */
  async toggleSchedule(target: {
    node: TimeNodeView;
    setPath: string;
    title: string;
  }) {
    if (this.addingSchedule || this.data.bulkAdding) {
      return;
    }
    if (target.node.added) {
      await this.removeTimeSchedule(target);
      return;
    }
    if (!target.node.canAdd) {
      wx.showToast({ title: "该时间缺少具体日期", icon: "none" });
      return;
    }
    this.addingSchedule = true;
    try {
      const created = await addSchedules([
        toDraftInput(target.node, target.title, this.emailId, this.scheduleExtra()),
      ]);
      this.setData({
        [`${target.setPath}.added`]: true,
        [`${target.setPath}.scheduleId`]: created[0]?.id || "",
      });
      wx.showToast({ title: "已加入日程", icon: "success" });
    } catch (error) {
      wx.showToast({
        title:
          error instanceof Error && error.message
            ? error.message
            : "添加日程失败，请重试",
        icon: "none",
      });
    } finally {
      this.addingSchedule = false;
    }
  },

  /**
   * 非 iOS：一次点击把全部未加入的高置信度时间节点（含各事件卡内）
   * 写入 MailKit 与手机日历。低置信度节点需手动逐条确认，不自动写入。
   *
   * 系统日历调用必须发生在点击的同步调用栈内，因此先同步发起全部
   * `wx.addPhoneCalendar`，再等待服务端批量保存日程。
   */
  async onBulkAddTimes() {
    if (this.data.bulkAdding || this.addingSchedule || this.data.isIos) {
      return;
    }
    if (this.calendarRetryEvents.length > 0) {
      await this.retryCalendarBurst();
      return;
    }
    const pending = this.collectPendingTargets();
    if (pending.length === 0) {
      wx.showToast({ title: "所有时间节点都已加入日程", icon: "none" });
      return;
    }

    const subject = this.data.email?.subject || "";
    const events = pending.map((target) =>
      toPhoneCalendarEvent(target.node, target.title, subject, this.scheduleExtra())
    );
    const env = describeCalendarEnv();
    const calendarPromise =
      env === "ok" ? addPhoneCalendarBurst(events) : null;

    this.setData({ bulkAdding: true });
    this.refreshBulkCopy();
    let saved = 0;
    let saveError = "";
    try {
      const created = await addSchedules(
        pending.map((target) =>
          toDraftInput(target.node, target.title, this.emailId, this.scheduleExtra())
        )
      );
      saved = created.length;
      const updates: Record<string, unknown> = {};
      pending.forEach((target, index) => {
        updates[`${target.setPath}.added`] = true;
        updates[`${target.setPath}.scheduleId`] = created[index]?.id || "";
      });
      this.setData(updates);
    } catch (error) {
      saveError =
        error instanceof Error && error.message
          ? error.message
          : "同步 MailKit 日程失败";
    }

    const calendar = calendarPromise ? await calendarPromise : null;
    this.calendarRetryEvents = calendar
      ? calendar.failedIndexes.map((index) => events[index])
      : [];
    this.setData({
      bulkAdding: false,
      calendarRetryCount: this.calendarRetryEvents.length,
    });
    this.refreshBulkCopy();
    this.reportBulkAddResult(
      pending.length,
      saved,
      calendar,
      env,
      saveError
    );
  },

  /** 只补齐上一次没有写入成功的手机日历事件。 */
  async retryCalendarBurst() {
    const events = this.calendarRetryEvents.slice();
    if (events.length === 0) {
      return;
    }
    const promise = addPhoneCalendarBurst(events);
    this.setData({ bulkAdding: true });
    this.refreshBulkCopy();
    const result = await promise;
    this.calendarRetryEvents = result.failedIndexes.map((index) => events[index]);
    this.setData({
      bulkAdding: false,
      calendarRetryCount: this.calendarRetryEvents.length,
    });
    this.refreshBulkCopy();
    if (result.success === events.length) {
      wx.showToast({ title: "手机日历已补齐", icon: "none" });
      return;
    }
    if (result.success > 0) {
      wx.showModal({
        title: "部分写入手机日历",
        content: `本次写入 ${result.success}/${events.length} 条，可再点一次继续补齐。`,
        showCancel: false,
      });
      return;
    }
    if (/auth|deny|permission|隐私|日历/i.test(result.lastError)) {
      wx.showModal({
        title: "需要日历权限",
        content: "请到手机系统设置中允许微信访问日历后重试。",
        showCancel: false,
      });
      return;
    }
    wx.showModal({
      title: "手机日历写入失败",
      content: result.lastError
        ? `系统返回：${result.lastError}`
        : "可稍后再试，或到日程页使用「导入系统日历」。",
      showCancel: false,
    });
  },

  /** 汇总批量添加结果，避免系统日历失败时误报成功。 */
  reportBulkAddResult(
    total: number,
    saved: number,
    calendar: PhoneCalendarBurstResult | null,
    env: "ok" | "devtools" | "unsupported",
    saveError: string
  ) {
    if (saveError) {
      if (calendar && calendar.success > 0) {
        wx.showModal({
          title: "手机日历已写入",
          content: `已写入 ${calendar.success} 条手机日历，但同步 MailKit 日程失败：${saveError}`,
          showCancel: false,
        });
      } else {
        wx.showToast({ title: saveError, icon: "none" });
      }
      return;
    }
    if (!calendar) {
      wx.showModal({
        title: "已加入 MailKit 日程",
        content:
          env === "devtools"
            ? `${saved} 条日程已保存。开发者工具不支持写手机日历，请用真机重试。`
            : `${saved} 条日程已保存，当前微信版本不支持写手机日历。`,
        showCancel: false,
      });
      return;
    }
    if (calendar.success === total) {
      wx.showToast({
        title: `已添加 ${saved} 条并写入手机日历`,
        icon: "none",
      });
      return;
    }
    if (calendar.success > 0) {
      wx.showModal({
        title: "部分写入手机日历",
        content: `已写入 ${calendar.success}/${total} 条，MailKit 日程已保存 ${saved} 条。再点一次按钮可继续补齐。`,
        showCancel: false,
      });
      return;
    }
    if (/auth|deny|permission|隐私|日历/i.test(calendar.lastError)) {
      wx.showModal({
        title: "需要日历权限",
        content: "请到手机系统设置中允许微信访问日历后重试。MailKit 日程已保存。",
        showCancel: false,
      });
      return;
    }
    wx.showModal({
      title: "手机日历写入失败",
      content: `MailKit 日程已保存 ${saved} 条，但手机日历未写入${
        calendar.lastError ? `：${calendar.lastError}` : ""
      }。可到日程页重试。`,
      showCancel: false,
    });
  },

  /** 再次点击对勾：确认后删除这条日程并把对勾恢复成加号。 */
  async removeTimeSchedule(target: {
    node: TimeNodeView;
    setPath: string;
    title: string;
  }) {
    const node = target.node;
    if (!node.scheduleId) {
      wx.showToast({ title: "未找到对应日程，请刷新页面", icon: "none" });
      return;
    }
    const label = node.label.length > 50 ? `${node.label.slice(0, 50)}…` : node.label;
    const confirmed = await confirmAction(
      "删除日程",
      `删除「${label}」对应的日程？`,
      "删除"
    );
    if (!confirmed) {
      return;
    }
    this.addingSchedule = true;
    try {
      await deleteSchedule(node.scheduleId);
      this.setData({
        [`${target.setPath}.added`]: false,
        [`${target.setPath}.scheduleId`]: "",
      });
      wx.showToast({ title: "已删除日程", icon: "success" });
    } catch (error) {
      wx.showToast({
        title:
          error instanceof Error && error.message
            ? error.message
            : "删除日程失败，请重试",
        icon: "none",
      });
    } finally {
      this.addingSchedule = false;
    }
  },

  /** 根据平台、加载状态与失败数量更新批量按钮文案。 */
  refreshBulkCopy() {
    let label = "一键添加全部到手机日历";
    if (this.data.bulkAdding) {
      label = "正在批量添加…";
    } else if (this.data.calendarRetryCount > 0) {
      label = `继续写入剩余 ${this.data.calendarRetryCount} 条手机日历`;
    }
    const hint =
      this.data.calendarRetryCount > 0
        ? "上次有部分事件未写入，再点一次补齐"
        : this.data.isHarmony
          ? "鸿蒙：批量保存 MailKit 日程，并尝试写入系统日历"
          : "非 iOS：一次写入 MailKit 日程和手机系统日历";
    this.setData({ bulkButtonLabel: label, bulkHint: hint });
  },

  /** 字段行点击：仅链接字段打开（统一兜底），其余字段无操作。 */
  onOpenField(event: {
    currentTarget: { dataset: { key: string; link: string } };
  }) {
    const { key, link } = event.currentTarget.dataset;
    if (key === "link" && link) {
      openMailLink(link);
    }
  },

  /** 事件卡内字段行点击：仅链接字段打开。 */
  onOpenEventField(event: {
    currentTarget: { dataset: { key: string; link: string } };
  }) {
    const { key, link } = event.currentTarget.dataset;
    if (key === "link" && link) {
      openMailLink(link);
    }
  },

  /** 进入独立页面查看保留原格式的邮件原文。 */
  onOpenOriginal() {
    if (!this.emailId) {
      return;
    }
    wx.navigateTo({
      url: `/pages/email-original/index?id=${encodeURIComponent(this.emailId)}`,
    });
  },

  /** 反馈纠错：按当前状态给出可用选项，去掉「时间判错了」。 */
  onFeedback() {
    if (!this.emailId) {
      return;
    }
    const status = this.data.email?.status;
    const options: Array<{ label: string; type: "not_important" | "important" }> =
      status === "archived"
        ? [{ label: "这封很重要（移回待处理）", type: "important" }]
        : status === "pending"
          ? [{ label: "这封不重要（归档）", type: "not_important" }]
          : [{ label: "这封很重要（移回待处理）", type: "important" }];
    wx.showActionSheet({
      itemList: options.map((item) => item.label),
      success: (result: { tapIndex: number }) => {
        const option = options[result.tapIndex];
        if (option) {
          this.submitFeedback(option.type);
        }
      },
    });
  },

  /** 时间判错时让用户补充正确时间，结构化落库。 */
  askWrongTimeNote() {
    wx.showModal({
      title: "正确时间是什么？",
      editable: true,
      placeholderText: "如：12月6日 18:00",
      success: (result: { confirm: boolean; content?: string }) => {
        if (!result.confirm) {
          return;
        }
        this.submitFeedback("wrong_time", result.content || undefined);
      },
    });
  },

  async submitFeedback(
    type: "not_important" | "important" | "wrong_time",
    note?: string
  ) {
    try {
      await submitEmailFeedback(this.emailId, type, note);
      wx.showToast({ title: "已记录反馈", icon: "success" });
    } catch (error) {
      wx.showToast({
        title:
          error instanceof Error && error.message
            ? error.message
            : "反馈提交失败",
        icon: "none",
      });
    }
  },

  /** 下载附件并打开；失败自动降级为转发/系统打开。 */
  async onOpenAttachment(event: {
    currentTarget: { dataset: { id: string } };
  }) {
    if (this.data.openingId) {
      return;
    }
    const attachment = (this.data.email?.attachments || []).find(
      (item) => item.id === event.currentTarget.dataset.id
    );
    if (!attachment) {
      return;
    }
    this.setData({ openingId: attachment.id });

    try {
      const result = await openAttachmentWithFallback(this.emailId, attachment);
      if (result.status === "previewed" && result.preview) {
        this.setData({
          textPreview: result.preview.text,
          textPreviewName: result.preview.name,
        });
      }
    } catch (error) {
      wx.showToast({
        title:
          error instanceof Error && error.message
            ? error.message
            : "附件打开失败，请重试",
        icon: "none",
      });
    } finally {
      this.setData({ openingId: "" });
    }
  },

  onCloseTextPreview() {
    this.setData({ textPreview: "", textPreviewName: "" });
  },
});
