/**
 * 我的画像：展示 AI 从对话与行为里学到的角色、喜欢/不喜欢、状态与目标。
 * 推断类信息标注「我猜的」，用户可确认或否认；其余修改入口是助手对话。
 */

import { ApiError } from "../../services/request";
import { fetchProfile, resolveHypothesis } from "../../services/profile";
import type { ProfileFactInfo, ProfileInfo } from "../../types/api";
import { toErrorMessage } from "../../utils/errors";
import { getStatusBarHeight } from "../../utils/system";
import { clearTokens } from "../../utils/storage";

interface ChipView {
  text: string;
  strength: number;
}

interface TopicView {
  code: string;
  name: string;
  weight: number;
  percent: number;
}

interface InfoRow {
  label: string;
  value: string;
}

interface HypothesisView {
  id: string;
  text: string;
}

const ROLE_LABELS: Record<string, string> = {
  student: "学生",
  employed: "在职",
  creator: "创作者",
  founder: "创业者",
  job_seeker: "求职者",
  freelancer: "自由职业",
  between_jobs: "待业",
  caregiver: "照护者",
  retired: "退休",
  other: "其他",
};

const STAGE_LABELS: Record<string, string> = {
  undergrad: "本科",
  master: "硕士",
  phd: "博士",
};

const RHYTHM_LABELS: Record<string, string> = {
  morning: "早上",
  evening: "晚上",
  weekend: "周末",
  anytime: "随时",
};

const REMINDER_LABELS: Record<string, string> = {
  important_instant: "重要邮件立刻提醒",
  daily_digest: "每天汇总一次",
  quiet: "安静模式",
};

function factText(value: unknown): string {
  if (typeof value === "string") {
    return value.trim();
  }
  if (typeof value === "number") {
    return String(value);
  }
  if (Array.isArray(value)) {
    return value.map(factText).filter(Boolean).join("、");
  }
  if (value && typeof value === "object") {
    const record = value as Record<string, unknown>;
    for (const key of ["label", "target", "name", "text"]) {
      const item = record[key];
      if (typeof item === "string" && item.trim()) {
        return item.trim();
      }
    }
  }
  return "";
}

function toChips(facts: ProfileFactInfo[]): ChipView[] {
  return facts
    .map((fact) => ({ text: factText(fact.value), strength: fact.strength }))
    .filter((item) => item.text);
}

function uniqueTexts(values: string[]): string[] {
  const result: string[] = [];
  values.forEach((value) => {
    const text = (value || "").trim();
    if (text && !result.includes(text)) {
      result.push(text);
    }
  });
  return result;
}

function formatUpdated(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "刚刚";
  }
  const pad = (input: number) => String(input).padStart(2, "0");
  return `${date.getMonth() + 1} 月 ${date.getDate()} 日 ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`;
}

Page({
  data: {
    statusBarHeight: 44,
    loading: true,
    loaded: false,
    error: "",
    roles: [] as string[],
    mbti: "",
    personality: [] as string[],
    busyWith: [] as string[],
    wants: [] as string[],
    likes: [] as ChipView[],
    dislikes: [] as ChipView[],
    states: [] as ChipView[],
    goals: [] as ChipView[],
    topics: [] as TopicView[],
    extraFacts: [] as Array<{ category: string; text: string }>,
    hypotheses: [] as HypothesisView[],
    resolvingHypothesis: false,
    basics: [] as InfoRow[],
    factsCount: 0,
    completionPercent: 0,
    updatedLabel: "",
    empty: true,
  },

  onLoad() {
    this.setData({ statusBarHeight: getStatusBarHeight() });
    void this.load();
  },

  async load() {
    this.setData({ loading: true, error: "" });
    try {
      const profile = await fetchProfile();
      this.applyProfile(profile);
      this.setData({ loaded: true });
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      this.setData({ error: toErrorMessage(error, "画像加载失败，请重试") });
    } finally {
      this.setData({ loading: false });
      wx.stopPullDownRefresh();
    }
  },

  applyProfile(profile: ProfileInfo) {
    const roles = uniqueTexts(
      profile.roles
        .map((role) => ROLE_LABELS[role] || role)
        .filter(Boolean)
    );
    if (roles.length === 0 && profile.identity_type !== "other") {
      const stage = STAGE_LABELS[profile.stage || ""] || "";
      roles.push(
        `${ROLE_LABELS[profile.identity_type] || profile.identity_type}${
          stage ? ` · ${stage}` : ""
        }`
      );
    }

    const basics: InfoRow[] = [];
    if (profile.major) {
      basics.push({ label: "专业 / 领域", value: profile.major });
    }
    if (profile.stage) {
      basics.push({
        label: "阶段",
        value: STAGE_LABELS[profile.stage] || profile.stage,
      });
    }
    if (profile.research_directions.length > 0) {
      basics.push({
        label: "关注方向",
        value: profile.research_directions.join("、"),
      });
    }
    if (profile.rhythms.length > 0) {
      basics.push({
        label: "活跃时段",
        value: profile.rhythms
          .map((item) => RHYTHM_LABELS[item] || item)
          .join("、"),
      });
    }
    basics.push({
      label: "提醒方式",
      value:
        REMINDER_LABELS[profile.reminder_intensity] || profile.reminder_intensity,
    });

    const topics = profile.topics.map((topic) => ({
      code: topic.code,
      name: topic.name || topic.code,
      weight: topic.weight,
      percent: Math.max(8, Math.min(100, topic.weight * 10)),
    }));

    const personalityFacts = profile.facts
      .filter((fact) => fact.category === "trait" && fact.key === "personality")
      .map((fact) => factText(fact.value));
    const personality = uniqueTexts([
      ...(profile.personality || []),
      ...personalityFacts.flatMap((text) => text.split(/[、，,]/)),
    ]);

    const mbtiFact = profile.facts.find(
      (fact) => fact.category === "trait" && fact.key === "mbti"
    );
    const mbti = (
      profile.mbti ||
      (mbtiFact ? factText(mbtiFact.value) : "")
    )
      .trim()
      .toUpperCase();

    const busyWith = uniqueTexts([
      profile.work_content || "",
      ...profile.facts
        .filter(
          (fact) =>
            fact.category === "context" && fact.key === "current_work"
        )
        .map((fact) => factText(fact.value)),
    ]);

    const goalFacts = profile.facts.filter((fact) => fact.category === "goal");
    const wantKeys = new Set(["want", "wants", "want_to_do"]);
    const wants = uniqueTexts([
      ...(profile.wants || []),
      ...goalFacts
        .filter((fact) => wantKeys.has(fact.key))
        .map((fact) => factText(fact.value)),
    ]);
    const goals = toChips(
      profile.goals.filter((fact) => !wantKeys.has(fact.key))
    );

    const usedTexts = new Set([
      ...personality,
      ...busyWith,
      ...wants,
      mbti,
    ]);
    const extraFacts = profile.facts
      .filter((fact) =>
        ["context", "constraint", "trait", "identity"].includes(fact.category)
      )
      .filter((fact) => {
        if (
          fact.category === "trait" &&
          [
            "personality",
            "mbti",
            "stage",
            "rhythm",
            "reminder_intensity",
            "research_directions",
          ].includes(fact.key)
        ) {
          return false;
        }
        if (fact.category === "context" && fact.key === "current_work") {
          return false;
        }
        if (fact.category === "context" && fact.key === "stage") {
          return false;
        }
        if (
          fact.category === "identity" &&
          ["role", "major"].includes(fact.key)
        ) {
          return false;
        }
        return true;
      })
      .map((fact) => ({ category: fact.category, text: factText(fact.value) }))
      .filter(
        (fact) =>
          fact.text &&
          !usedTexts.has(fact.text) &&
          !basics.some((row) => row.value.includes(fact.text))
      );

    const factsCount =
      profile.facts.length +
      personality.length +
      wants.length +
      busyWith.length +
      (mbti ? 1 : 0);

    const hypotheses = (profile.hypotheses || [])
      .map((fact) => ({ id: fact.id, text: factText(fact.value) }))
      .filter((item) => item.text);

    this.setData({
      roles,
      mbti,
      personality,
      busyWith,
      wants,
      likes: toChips(profile.likes),
      dislikes: toChips(profile.dislikes),
      states: toChips(profile.current_states),
      goals,
      topics,
      interests,
      extraFacts,
      hypotheses,
      basics,
      factsCount,
      completionPercent: Math.round(profile.completion * 100),
      updatedLabel: formatUpdated(profile.updated_at),
      empty:
        factsCount === 0 &&
        topics.length === 0 &&
        roles.length === 0 &&
        basics.length <= 1 &&
        hypotheses.length === 0,
    });
  },

  onBack() {
    wx.navigateBack({ delta: 1 });
  },

  onOpenChat() {
    wx.navigateTo({ url: "/pages/chat/index" });
  },

  /** 确认或否认一条推断；成功后用返回画像刷新页面。 */
  async onResolveHypothesis(event: {
    currentTarget: { dataset: { id: string; verdict: string } };
  }) {
    const { id, verdict } = event.currentTarget.dataset;
    if (!id || (verdict !== "confirm" && verdict !== "reject")) {
      return;
    }
    if (this.data.resolvingHypothesis) {
      return;
    }
    this.setData({ resolvingHypothesis: true });
    try {
      const profile = await resolveHypothesis(id, verdict);
      this.applyProfile(profile);
      wx.showToast({
        title: verdict === "confirm" ? "记下了" : "好的，不猜了",
        icon: "none",
      });
    } catch (error) {
      if (error instanceof ApiError && error.statusCode === 401) {
        clearTokens();
        wx.reLaunch({ url: "/pages/welcome/index" });
        return;
      }
      wx.showToast({
        title: toErrorMessage(error, "操作失败，请重试"),
        icon: "none",
      });
    } finally {
      this.setData({ resolvingHypothesis: false });
    }
  },

  async onPullDownRefresh() {
    await this.load();
  },
});
