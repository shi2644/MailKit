/**
 * AI 研判结果 → 页面分层展示模型。
 *
 * 三层结构：TL;DR（summary，首屏最多 3 行）→ 结构化字段
 * （动作/时间/地点/链接，字段名统一，可被日程、左滑待办等下游直接消费）
 * → 完整摘要（折叠：summary 全文、低置信度时间、报名明细、注意事项）。
 *
 * 铁律：AI 判断置信度低的信息不丢弃，统一放进折叠详情区。
 */

import type {
  SkillAnalysis,
  SkillKeyPoint,
  SkillLink,
  SkillTime,
  Urgency,
} from "../types/models";
import { urgencyForDate } from "../utils/time";

/** 只有高置信度的时间节点才作为首屏字段展示；低置信度进折叠区。 */
export const TIME_CONFIDENCE_THRESHOLD = 0.9;

/** TL;DR 超过该字数视为可能超 3 行，折叠进完整摘要。 */
export const SUMMARY_FOLD_CHARS = 60;

/** 属于「硬截止」语义的时间类型（SKILL times.type）。 */
const DEADLINE_TIME_TYPES = new Set([
  "registration",
  "payment",
  "reply",
  "deadline",
]);

/** 时间节点：页面展示 + 一键写入日程所需的参数。 */
export interface TimeNodeView {
  label: string;
  date: string;
  startTime: string;
  /** 全天节点的结束日期（含当天）；普通节点为空。 */
  endDate: string;
  endTime: string;
  urgency: Urgency;
  canAdd: boolean;
  allDay: boolean;
  /** 属于「硬截止」语义（报名/缴费/回复/其他截止）。 */
  deadline: boolean;
  /** 已写入过日程，显示对勾。 */
  added: boolean;
  /** 已写入日程的 ID；再次点击时用于删除。 */
  scheduleId: string;
}

/** 一条链接：描述与 URL 一一对应。 */
export interface LinkView {
  description: string;
  url: string;
}

/** 一条报名/事项信息。 */
export interface KeyPointView {
  subject: string;
  location: string;
  channel: string;
  fee: string;
  materials: string[];
  materialsText: string;
  links: LinkView[];
  notes: string[];
}

/** 关键信息字段：字段名统一，供日程等下游消费。 */
export interface FieldView {
  key: "action" | "time" | "location" | "link";
  /** 展示用中文名。 */
  label: string;
  value: string;
  /** time 字段：对应 timeNodes 的索引，供一键加日程。 */
  timeIndex?: number;
  /** link 字段：点击打开的 URL。 */
  url?: string;
}

/** 研判 JSON 派生的页面展示模型。 */
export interface AnalysisView {
  fromName: string;
  /** TL;DR：guess.summary。 */
  summary: string;
  /** summary 可能超过首屏 3 行，需折叠。 */
  summaryTruncated: boolean;
  scheduleSummary: string;
  /** 结构化字段（动作/时间/地点/链接）。 */
  fields: FieldView[];
  /** 高置信度时间节点，与 fields 中 time 字段一一对应。 */
  timeNodes: TimeNodeView[];
  /** 低置信度时间线索：不隐藏，折叠在完整摘要里。 */
  lowConfidenceTimes: TimeNodeView[];
  keyPoints: KeyPointView[];
  notes: string[];
  precautions: string[];
  hasAnalysis: boolean;
  /** 折叠详情区是否有内容。 */
  hasDetail: boolean;
  /** 多事件（≥2）时每条事件一张卡片；单事件为空数组。 */
  eventCards: EventCardView[];
}

/** 多事件邮件中的一张事件卡片。 */
export interface EventCardView {
  summary: string;
  scheduleSummary: string;
  /** 事件内字段：时间/截止/地点/链接，可单独加日程。 */
  fields: FieldView[];
  /** 与 fields 中 time 字段一一对应。 */
  timeNodes: TimeNodeView[];
  keyPoints: KeyPointView[];
  precautions: string[];
}

/** 把 skill 的 times 条目格式化为展示文本（优先使用带含义的 raw）。 */
export function formatSkillTime(item: SkillTime): string {
  if (item.raw) {
    return item.raw;
  }
  const datePart = item.start_date ? item.start_date.replace(/-/g, "/") : "";
  const start = item.start_time || "";
  const end = item.end_time ? ` – ${item.end_time}` : "";
  const endDate =
    item.end_date && item.end_date !== item.start_date
      ? ` 至 ${item.end_date.replace(/-/g, "/")}`
      : "";
  return `${datePart}${start ? ` ${start}` : ""}${end}${endDate}`.trim();
}

/** 日程标题：优先用 skill 的 schedule_summary。 */
export function buildScheduleTitle(
  scheduleSummary: string,
  summary: string,
  subject: string
): string {
  return (scheduleSummary || summary || subject || "邮件日程").trim().slice(0, 50);
}

/** 依据时间/正文关键词判断日程类型（与后端一致的规则）。 */
export function detectScheduleKind(text: string): string {
  const value = (text || "").toLowerCase();
  if (/考试|补考|考场|exam/.test(value)) {
    return "exam";
  }
  if (/缴费|学费|付费|payment/.test(value)) {
    return "payment";
  }
  if (/学籍|教务|注册|选课|培养方案/.test(value)) {
    return "academic";
  }
  if (/作业|实验报告|论文|draft/.test(value)) {
    return "assignment";
  }
  if (/比赛|竞赛|contest/.test(value)) {
    return "competition";
  }
  if (/户外|徒步|露营|运动会|跑步/.test(value)) {
    return "outdoor";
  }
  if (/讲座|分享会|社团|活动/.test(value)) {
    return "activity";
  }
  return "notice";
}

/** 把一条 skill 时间转成时间节点；仅有日期时按全天日程处理。 */
export function toTimeNode(item: SkillTime): TimeNodeView | null {
  const label = formatSkillTime(item);
  if (!label) {
    return null;
  }
  const date = item.start_date || "";
  const startTime = item.start_time || "";
  const endDate =
    item.end_date && item.end_date >= date ? item.end_date : date;
  const endTime =
    item.end_time &&
    (endDate > date || (endDate === date && item.end_time > startTime))
      ? item.end_time
      : "";
  return {
    label,
    date,
    startTime,
    endDate,
    endTime,
    urgency: date ? urgencyForDate(date) : "week",
    // 只有日期的时间也能加入日程：按全天事件写入。
    canAdd: Boolean(date),
    allDay: Boolean(date && !startTime),
    deadline: DEADLINE_TIME_TYPES.has(item.type || ""),
    added: false,
    scheduleId: "",
  };
}

/** 统一「含义：内容」格式；旧数据没有含义时补默认前缀。 */
function formatLabeledText(text: string, fallback: string): string {
  const clean = (text || "").replace(/\s+/g, " ").trim();
  if (!clean) {
    return "";
  }
  const match = /^([^：:\n0-9][^：:\n]{0,19})[：:]\s*([\s\S]+)$/.exec(clean);
  if (match) {
    const label = match[1].trim();
    const content = match[2].trim();
    if (label && content) {
      return `${label}：${content}`;
    }
  }
  return `${fallback}：${clean}`;
}

/** 保序去重，去掉空字符串。 */
function uniqueTexts(items: string[]): string[] {
  const result: string[] = [];
  items.forEach((item) => {
    if (item && !result.includes(item)) {
      result.push(item);
    }
  });
  return result;
}

/** 兼容新格式（描述+URL）与旧数据（URL 字符串）。 */
function toLinkView(item: SkillLink | string): LinkView | null {
  if (typeof item === "string") {
    const url = item.trim();
    return /^https?:\/\//i.test(url) ? { description: "链接", url } : null;
  }
  const url = (item?.url || "").trim();
  if (!/^https?:\/\//i.test(url)) {
    return null;
  }
  return { description: (item.description || "链接").trim() || "链接", url };
}

function toKeyPointView(item: SkillKeyPoint): KeyPointView {
  const materials = item.materials || [];
  return {
    subject: item.subject || "",
    location: item.location || "",
    channel: item.channel || "",
    fee: item.fee || "",
    materials,
    materialsText: materials.join("、"),
    links: (item.links || [])
      .map(toLinkView)
      .filter((link): link is LinkView => link !== null),
    notes: uniqueTexts(
      (item.notes || [])
        .filter((note): note is string => typeof note === "string")
        .map((note) => formatLabeledText(note, "补充"))
    ),
  };
}

/** 时间按置信度拆分：高置信度进字段区，低置信度进折叠区。 */
function splitTimes(times: SkillTime[] | undefined): {
  high: TimeNodeView[];
  low: TimeNodeView[];
} {
  const high: TimeNodeView[] = [];
  const low: TimeNodeView[] = [];
  (times || []).forEach((item) => {
    const node = toTimeNode(item);
    if (!node) {
      return;
    }
    if ((item.confidence ?? 0) >= TIME_CONFIDENCE_THRESHOLD) {
      high.push(node);
    } else {
      low.push(node);
    }
  });
  return { high, low };
}

/**
 * 由时间节点与事项构建结构化字段。
 * 顺序：动作（可选）→ 时间/截止 → 地点 → 链接。
 */
function buildFields(
  timeNodes: TimeNodeView[],
  keyPoints: KeyPointView[],
  intent: string,
  includeAction: boolean
): FieldView[] {
  const fields: FieldView[] = [];
  if (includeAction && intent && intent !== "仅知会") {
    fields.push({ key: "action", label: "需要你", value: intent });
  }
  timeNodes.forEach((node, index) => {
    fields.push({
      key: "time",
      label: node.deadline ? "截止" : "时间",
      value: node.label,
      timeIndex: index,
    });
  });
  const location = keyPoints.find((point) => point.location)?.location || "";
  if (location) {
    fields.push({ key: "location", label: "地点", value: location });
  }
  keyPoints.forEach((point) => {
    point.links.forEach((link) => {
      fields.push({
        key: "link",
        label: "链接",
        value: link.description,
        url: link.url,
      });
    });
  });
  return fields;
}

/** 格式化注意事项列表（统一「含义：内容」前缀）。 */
function toPrecautionList(items: string[] | undefined): string[] {
  return uniqueTexts(
    (items || [])
      .filter((item): item is string => typeof item === "string")
      .map((item) => formatLabeledText(item, "要求"))
  );
}

/**
 * 从研判 JSON 中提取页面展示模型。
 *
 * 单事件：TL;DR → 关键字段（需要你/时间/截止/地点/链接）→ 附件 →
 * 折叠详情。多事件（guess.events ≥2）：TL;DR → 每事件一张卡片
 * （事件摘要 + 事件字段 + 明细），可单独加日程。
 * 低置信度时间、报名明细、注意事项、补充信息与
 * 被折叠的 summary 全文统一放入详情区，保证信息不隐藏。
 */
export function buildAnalysisView(
  analysis: SkillAnalysis | null
): AnalysisView {
  const guess = analysis?.guess || {};
  const summary = guess.summary || "";
  const summaryTruncated = summary.length > SUMMARY_FOLD_CHARS;
  const intent = guess.intent?.primary || "";

  const topKeyPoints = (guess.key_points || []).map(toKeyPointView);
  const notes = uniqueTexts(topKeyPoints.flatMap((point) => point.notes));
  const precautions = toPrecautionList(guess.precautions);

  const events = (guess.events || []).filter(
    (event) => event && event.summary
  );
  const multiEvent = events.length >= 2;

  let fields: FieldView[];
  let timeNodes: TimeNodeView[];
  let lowConfidenceTimes: TimeNodeView[];
  let eventCards: EventCardView[] = [];
  let detailKeyPoints = topKeyPoints;

  if (multiEvent) {
    const topSplit = splitTimes(guess.times);
    timeNodes = topSplit.high;
    lowConfidenceTimes = topSplit.low;
    // 页面级字段：整体动作 + 顶层链接（如二维码解码链接）。
    fields = buildFields(timeNodes, [], intent, true);
    topKeyPoints.forEach((point) => {
      point.links.forEach((link) => {
        fields.push({
          key: "link",
          label: "链接",
          value: link.description,
          url: link.url,
        });
      });
    });

    const eventLow: TimeNodeView[] = [];
    eventCards = events.map((event) => {
      const split = splitTimes(event.times);
      const keyPoints = (event.key_points || []).map(toKeyPointView);
      eventLow.push(...split.low);
      return {
        summary: event.summary,
        scheduleSummary: event.schedule_summary || "",
        fields: buildFields(split.high, keyPoints, "", false),
        timeNodes: split.high,
        keyPoints,
        precautions: toPrecautionList(event.precautions),
      };
    });
    lowConfidenceTimes = lowConfidenceTimes.concat(eventLow);
    detailKeyPoints = topKeyPoints.concat(
      eventCards.flatMap((card) => card.keyPoints)
    );
  } else {
    const split = splitTimes(guess.times);
    timeNodes = split.high;
    lowConfidenceTimes = split.low;
    fields = buildFields(timeNodes, topKeyPoints, intent, true);
  }

  const hasDetail = Boolean(
    summaryTruncated ||
      lowConfidenceTimes.length ||
      detailKeyPoints.some(
        (point) =>
          point.subject ||
          point.channel ||
          point.location ||
          point.fee ||
          point.materials.length ||
          point.links.length
      ) ||
      notes.length ||
      precautions.length
  );

  return {
    fromName: analysis?.source?.from?.name || "",
    summary,
    summaryTruncated,
    scheduleSummary: guess.schedule_summary || "",
    fields,
    timeNodes,
    lowConfidenceTimes,
    keyPoints: topKeyPoints,
    notes,
    precautions,
    hasAnalysis: Boolean(summary || fields.length || notes.length || precautions.length),
    hasDetail,
    eventCards,
  };
}
