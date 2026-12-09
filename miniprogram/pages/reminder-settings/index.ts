/**
 * 提醒设置：多选提前提醒时间 + 重要日程前一天提醒。
 */

import {
  fetchReminderSettings,
  saveReminderSettings,
} from "../../services/reminders";
import type { ReminderSettingsInfo } from "../../services/reminders";
import { getStatusBarHeight } from "../../utils/system";
import {
  getReminderSettings,
  setReminderSettings,
} from "../../utils/storage";

interface LeadOption {
  value: number;
  label: string;
  active: boolean;
}

const LEAD_OPTIONS = [
  { value: 5, label: "5 分钟" },
  { value: 10, label: "10 分钟" },
  { value: 15, label: "15 分钟" },
  { value: 30, label: "30 分钟" },
  { value: 60, label: "1 小时" },
  { value: 120, label: "2 小时" },
  { value: 240, label: "4 小时" },
  { value: 720, label: "半天" },
];

function buildOptions(leads: number[]): LeadOption[] {
  return LEAD_OPTIONS.map((item) => ({
    ...item,
    active: leads.includes(item.value),
  }));
}

Page({
  serverSettings: null as ReminderSettingsInfo | null,

  data: {
    statusBarHeight: 44,
    leads: [10] as number[],
    dayBefore: true,
    leadOptions: buildOptions([10]),
    morning: "08:00",
    evening: "21:00",
    enabled: true,
  },

  onLoad() {
    const settings = getReminderSettings();
    this.setData({
      statusBarHeight: getStatusBarHeight(),
      leads: settings.leads,
      dayBefore: settings.dayBefore,
      leadOptions: buildOptions(settings.leads),
    });
    this.loadServerSettings();
  },

  async loadServerSettings() {
    try {
      const remote = await fetchReminderSettings();
      this.serverSettings = remote;
      this.setData({
        morning: remote.morning,
        evening: remote.evening,
        enabled: remote.enabled,
      });
    } catch {
      // 网络失败时继续用本地设置。
    }
  },

  saveServerSettings() {
    const base = this.serverSettings;
    if (!base) {
      return;
    }
    const payload: ReminderSettingsInfo = {
      ...base,
      morning: this.data.morning,
      evening: this.data.evening,
      enabled: this.data.enabled,
    };
    this.serverSettings = payload;
    saveReminderSettings(payload).catch(() => {
      // 静默失败，不打断本地设置。
    });
  },

  onEnabledChange(event: { detail: { value: boolean } }) {
    this.setData({ enabled: Boolean(event.detail.value) });
    this.saveServerSettings();
  },

  onMorningChange(event: { detail: { value: string } }) {
    this.setData({ morning: event.detail.value });
    this.saveServerSettings();
  },

  onEveningChange(event: { detail: { value: string } }) {
    this.setData({ evening: event.detail.value });
    this.saveServerSettings();
  },

  onLeadTap(event: { currentTarget: { dataset: { lead: number } } }) {
    const value = Number(event.currentTarget.dataset.lead);
    const leads = this.data.leads.slice();
    const index = leads.indexOf(value);
    if (index >= 0) {
      if (leads.length === 1) {
        wx.showToast({ title: "至少保留一个提醒时间", icon: "none" });
        return;
      }
      leads.splice(index, 1);
    } else {
      leads.push(value);
    }
    leads.sort((left, right) => left - right);
    const settings = getReminderSettings();
    settings.leads = leads;
    settings.lead = leads[0];
    setReminderSettings(settings);
    this.setData({ leads, leadOptions: buildOptions(leads) });
    if (this.serverSettings) {
      this.serverSettings.leads.normal = leads;
      this.saveServerSettings();
    }
  },

  onDayBeforeChange(event: { detail: { value: boolean } }) {
    const settings = getReminderSettings();
    settings.dayBefore = Boolean(event.detail.value);
    setReminderSettings(settings);
    this.setData({ dayBefore: settings.dayBefore });
  },

  onBack() {
    wx.navigateBack({ delta: 1 });
  },
});
