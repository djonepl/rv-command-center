import type { Role } from "../../core/types";

export type TaskState = "pending" | "in_progress" | "complete" | "skipped" | "blocked";

export interface TaskDef {
  id: string;
  title: string;
  instructions: string;
  group: string | null;
  required: boolean;
  safety_critical: boolean;
  completion_policy: "manual" | "sensor_may_complete";
  depends_on: string[];
  assign_role: Role | null;
  assign_user_id: string | null;
}

export interface StageDef {
  id: string;
  name: string;
  description: string;
  groups: string[];
  tasks: TaskDef[];
}

export interface TemplateContent {
  stages: StageDef[];
}

export interface TemplateSummary {
  id: string;
  name: string;
  kind: string;
  description: string;
  is_default: boolean;
  archived: boolean;
  draft_version: number;
  draft_dirty: boolean;
  latest_version: number | null;
  updated_at: string;
}

export interface Issue {
  path: string;
  message: string;
}

export interface Template extends TemplateSummary {
  content: TemplateContent;
  issues: Issue[];
}

export interface Version {
  id: string;
  version: number;
  name: string;
  notes: string;
  published_by: string | null;
  published_at: string;
}

export interface Task {
  id: string;
  stage_id: string;
  task_def_id: string;
  position: number;
  title: string;
  instructions: string;
  group: string | null;
  required: boolean;
  safety_critical: boolean;
  completion_policy: string;
  depends_on: string[];
  assign_role: Role | null;
  assign_user_id: string | null;
  state: TaskState;
  state_by: string | null;
  state_at: string | null;
  source: string;
  note: string;
  version: number;
}

export interface Stage {
  id: string;
  stage_def_id: string;
  position: number;
  name: string;
  description: string;
  groups: string[];
  status: "pending" | "active" | "complete";
  started_at: string | null;
  completed_by: string | null;
  completed_at: string | null;
  tasks: Task[];
}

export interface CycleSummary {
  id: string;
  template_id: string;
  template_version: number;
  template_name: string;
  name: string;
  status: "active" | "completed" | "cancelled";
  current_stage: number;
  stage_count: number;
  tasks_total: number;
  tasks_done: number;
  started_by: string | null;
  started_at: string;
  finished_by: string | null;
  finished_at: string | null;
  cancel_reason: string | null;
  notes: string;
  version: number;
}

export interface Cycle extends CycleSummary {
  stages: Stage[];
}

export interface CycleEvent {
  id: number;
  task_id: string | null;
  stage_id: string | null;
  kind: string;
  from_state: string | null;
  to_state: string | null;
  actor_id: string | null;
  source: string;
  note: string;
  at: string;
}

export const SATISFIED: TaskState[] = ["complete", "skipped"];
export const STATE_LABEL: Record<TaskState, string> = {
  pending: "Not started",
  in_progress: "In progress",
  complete: "Done",
  skipped: "Skipped",
  blocked: "Blocked",
};
