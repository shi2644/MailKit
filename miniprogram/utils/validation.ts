/**
 * 输入校验与归一化（纯函数）。
 */

const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/** 邮箱格式是否合法。 */
export function isValidEmail(value: string): boolean {
  return EMAIL_PATTERN.test(value.trim());
}

/** 邮箱归一化：去首尾空白并转小写，与服务端存储一致。 */
export function normalizeEmail(value: string): string {
  return value.trim().toLowerCase();
}

/** 6 位数字验证码是否合法。 */
export function isValidCode(value: string): boolean {
  return /^\d{6}$/.test(value.trim());
}
