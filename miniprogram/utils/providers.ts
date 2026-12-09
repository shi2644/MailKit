/**
 * 邮箱服务商选项与展示名。
 */

export interface ProviderOption {
  value: string;
  label: string;
}

/** 绑定时可选的服务商；value 与 body.provider 一致。 */
export const PROVIDERS: ProviderOption[] = [
  { value: "qq", label: "QQ 邮箱" },
  { value: "163", label: "163 邮箱" },
  { value: "gmail", label: "Gmail" },
  { value: "outlook", label: "Outlook" },
  { value: "icloud", label: "iCloud" },
  { value: "other", label: "其他邮箱" },
];

/** 服务商展示名；未知值原样返回。 */
export function providerLabel(value: string): string {
  const matched = PROVIDERS.find((item) => item.value === value);
  return matched ? matched.label : value;
}
