/**
 * 日期与文案格式化（纯函数）。
 */

const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

function pad(value: number): string {
  return value < 10 ? `0${value}` : String(value);
}

/** 把 Date 转为 yyyy-mm-dd。 */
export function toDateKey(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

/** 9 月 16 日 周三。 */
export function formatDayLabel(date: Date): string {
  return `${date.getMonth() + 1} 月 ${date.getDate()} 日 ${WEEKDAYS[date.getDay()]}`;
}

/** 9 月 20 日 周五 · 18:00 – 18:30。 */
export function formatEventTime(date: Date, start: string, end: string): string {
  return `${formatDayLabel(date)} · ${start} – ${end}`;
}

/** HH:mm。 */
export function toTimeLabel(date: Date): string {
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** 在给定时间上增加天数，返回新的 Date。 */
export function addDays(date: Date, days: number): Date {
  const next = new Date(date.getTime());
  next.setDate(next.getDate() + days);
  return next;
}

/** 下一个指定星期几（1=周一 … 7=周日），不含今天。 */
export function nextWeekday(from: Date, weekday: number): Date {
  const current = from.getDay() === 0 ? 7 : from.getDay();
  let delta = weekday - current;
  if (delta <= 0) {
    delta += 7;
  }
  return addDays(from, delta);
}
