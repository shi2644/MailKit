/**
 * 日程本地缓存。
 *
 * 服务端数据库是唯一数据源；本模块只保存最近一次同步结果，
 * 用于首屏秒开与断网兜底展示，不参与业务判断。
 */

import type { ScheduleItem } from "../types/models";

const CACHE_KEY = "mailcue_schedules_cache_v1";

let memory: ScheduleItem[] | null = null;

/** 读取缓存；没有缓存时返回空数组。 */
export function getCachedSchedules(): ScheduleItem[] {
  if (memory !== null) {
    return memory.slice();
  }
  try {
    const raw = wx.getStorageSync(CACHE_KEY) as unknown;
    if (Array.isArray(raw)) {
      memory = raw as ScheduleItem[];
      return memory.slice();
    }
  } catch {
    // 存储不可用时按无缓存处理。
  }
  memory = [];
  return [];
}

/** 覆盖缓存；同步成功或本地写入成功后调用。 */
export function setCachedSchedules(items: ScheduleItem[]): void {
  memory = items.slice();
  try {
    wx.setStorageSync(CACHE_KEY, memory);
  } catch {
    // 缓存写入失败不影响业务流程。
  }
}
