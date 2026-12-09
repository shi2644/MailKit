/**
 * 错误文案提取（纯函数）。
 */

/**
 * 把未知异常转成可展示的中文文案。
 *
 * @param error 捕获到的异常。
 * @param fallback 无法识别时使用的兜底文案。
 */
export function toErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return fallback;
}
