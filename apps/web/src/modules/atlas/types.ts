export type Amount = "off" | "low" | "moderate" | "high";
export type Trait = "humor" | "curiosity" | "enthusiasm";
export type TemplateStatus = "approved" | "pending" | "rejected";
export type FamilyRole = "adult" | "child" | "pet";
export type Language = "en" | "pl";

/** The Atlas module's settings. The API key is only ever a mask ("********") or empty. */
export interface AtlasSettings {
  personality: boolean;
  intensity: number;
  humor: Amount;
  curiosity: Amount;
  enthusiasm: Amount;
  family_names: "contextual" | "never";
  humans: boolean;
  avoid_repetition: boolean;
  greetings: boolean;
  primary_language: "en";
  secondary_language: "none" | "pl";
  frame_own_messages: boolean;
  shore_power: boolean;
  morning: boolean;
  morning_time: string;
  history_days: number;
  chat_enabled: boolean;
  chat_role: "viewer" | "member" | "adult" | "admin";
  chat_button: boolean;
  chat_on_wall: boolean;
  stt_enabled: boolean;
  stt_language: "auto" | "en" | "pl";
  chat_playback: string;
  silence_sensitivity: "off" | "low" | "medium" | "high";
  chat_history_days: number;
  chat_per_minute: number;
  ai_enabled: boolean;
  ai_auto: boolean;
  openai_api_key: string | null;
  ai_model: string;
  ai_prices: Record<string, { input: number; output: number }>;
  ai_monthly_budget_usd: number;
  ai_daily_requests: number;
}

export interface AtlasOverview {
  active: boolean;
  problem: string | null;
  speakers: string[];
  templates: { approved: number; pending: number; rejected: number };
  family: number;
  last_spoken: { at: string; text: string } | null;
  languages: Record<string, string>;
  speakable_languages: string[];
}

export interface Placeholder { name: string; meaning: string; example: string; required: boolean }

export interface EventInfo {
  id: string;
  category: string;
  label: string;
  severity: "info" | "warning" | "recovery";
  about: string;
  placeholders: Placeholder[];
  counts: { active: number; pending: number; inactive: number };
  builtin: boolean;
  /** Named by a person: OpenAI only gets a description an admin writes. */
  private: boolean;
  seen: number | null;
  last_seen_at: string | null;
}

export interface EventList {
  categories: Record<string, string>;
  conditions: Record<string, string>;
  traits: Trait[];
  items: EventInfo[];
}

export interface Template {
  id: string;
  event_id: string;
  category: string;
  severity: string;
  text: string;
  placeholders: string[];
  traits: Trait[];
  conditions: string[];
  intensity: number;
  language: string;
  enabled: boolean;
  status: TemplateStatus;
  source: "builtin" | "custom" | "ai";
  edited: boolean;
  model: string | null;
  usage_count: number;
  last_used_at: string | null;
  created_at: string;
  example: string | null;
}

export interface Member {
  id: string;
  name: string;
  spoken_name: string;
  pronunciation: string;
  role: FamilyRole;
  relationship: string;
  language: Language;
  address_by_name: boolean;
  /** The account this person signs in with. */
  user_id: string | null;
}

export interface FamilyMessages {
  can_send: boolean;
  messages: { id: string; label: string }[];
  people: { id: string; name: string; role: FamilyRole }[];
}

export interface ActivityItem {
  id: string;
  at: string;
  event_id: string;
  event: string;
  kind: string;
  severity: string;
  text: string;
  original: string;
  template: string | null;
  template_id: string | null;
  greeting: boolean;
  spoken_at: string | null;
  deliveries: { destination: string; status: string; voice: string | null; detail: string | null }[];
}

export interface Intelligence {
  enabled: boolean;
  ready: boolean;
  blocked: { code: string; message: string } | null;
  key_source: "file" | "app" | null;
  model: string;
  price: { input: number; output: number; own: boolean } | null;
  known_models: { id: string; input: number; output: number }[];
  prices_as_of: string;
  month: string;
  budget_usd: number;
  spent_usd: number;
  remaining_usd: number;
  requests_month: number;
  requests_today: number;
  daily_requests: number;
  by_model: { model: string; requests: number; cost_usd: number; input_tokens: number; output_tokens: number; templates: number }[];
  generated_templates: number;
  pending: number;
  last_success_at: string | null;
  requests: { id: string; at: string; model: string; event: string; trigger: string; status: string; cost_usd: number; exact: boolean; templates: number; error: string | null }[];
}

export interface AtlasContext {
  at: string;
  facts: { group: string; label: string; value: string }[];
  conditions: { id: string; label: string }[];
}
