/**
 * 服务端接口的请求/响应类型。
 * 字段与 server/app/schemas 保持一致；新增字段时同步更新。
 */

/** 用户信息。 */
export interface UserInfo {
  id: string;
  login_email: string | null;
  display_name: string | null;
  onboarding_state: string;
}

/** 当前用户资料（GET /users/me）。 */
export interface MeInfo extends UserInfo {
  avatar_url: string | null;
  locale: string;
  timezone: string;
  created_at: string;
}

/** 登录/注册/刷新成功后的令牌。 */
export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: UserInfo;
}

/** 简单操作结果。 */
export interface MessageResponse {
  message: string;
}

/** 绑定邮箱信息。 */
export interface MailboxInfo {
  id: string;
  address: string;
  provider: string;
  auth_type: string;
  status: string;
  is_default: boolean;
  created_at: string;
}

/** 邮箱列表。 */
export interface MailboxListResponse {
  items: MailboxInfo[];
}

/** 手动配置转发时使用的中心地址。 */
export interface ForwardTargetResponse {
  address: string;
  auto_forward_available: boolean;
}

/** 邮箱绑定测试状态。 */
export interface BindingTestInfo {
  id: string;
  address: string;
  status: "pending" | "succeeded" | "expired" | "failed" | string;
  forwarder_address: string | null;
  expires_at: string;
  succeeded_at: string | null;
}

/** 服务端错误响应体；detail 为字符串或校验错误数组。 */
export interface ApiErrorBody {
  detail?: string | Array<{ msg?: string }>;
}

/** 画像事实（GET /profile）。 */
export interface ProfileFactInfo {
  id: string;
  category: string;
  key: string;
  value: unknown;
  polarity: string | null;
  strength: number;
  confidence: number;
  source: string;
  status: string;
  valid_from: string;
  valid_to: string | null;
  last_confirmed_at: string | null;
  mention_count: number;
  created_at: string;
  updated_at: string;
}

/** 画像主题及权重。 */
export interface ProfileTopicInfo {
  code: string;
  name: string;
  weight: number;
  muted: boolean;
  source: string;
}

/** 当前用户画像（GET /profile）。 */
export interface ProfileInfo {
  user_id: string;
  identity_type: string;
  stage: string | null;
  major: string | null;
  research_directions: string[];
  work_content: string | null;
  personality: string[];
  mbti: string | null;
  wants: string[];
  interests: string[];
  rhythms: string[];
  reminder_intensity: string;
  status: string;
  source: string;
  version: number;
  extras: Record<string, unknown>;
  topics: ProfileTopicInfo[];
  roles: string[];
  likes: ProfileFactInfo[];
  dislikes: ProfileFactInfo[];
  current_states: ProfileFactInfo[];
  goals: ProfileFactInfo[];
  facts: ProfileFactInfo[];
  /** 待确认的推断；确认后进入事实/状态，否认后不再复述。 */
  hypotheses: ProfileFactInfo[];
  filled_slots: string[];
  next_slot: string | null;
  completion: number;
  created_at: string;
  updated_at: string;
}
