// The role table, read straight out of `summary.agents`.
//
// Every number here is copied from the block (`views/agents.py`, owned by
// `metrics-sections`), never recomputed: dispatches, the failure count, the
// percentiles, tasks taken and merged, rubles, credits, the gate tally, the
// tool errors per session and the last use all arrive already measured, over
// the block's own window (R3.2, D-6). The page is allowed **one** arithmetic
// act besides formatting - the ratio of two numbers of the same role object,
// printed beside the pair (`failed / dispatches`, `gates.approved /
// gates.total`) - and it lives in the component, not here, so this file stays a
// shape reader with no opinion about totals.
//
// `windowDays` is carried as a number (`null` when the block did not state it):
// the caption prints that value, never a literal "30 days" (R3.5).
//
// `models.profile` is the model the role's own profile declares; `models.used`
// is the model its last session ran. They are two facts, and a difference
// between them is exactly what catches "this role ran as another agent"
// (R4.1-R4.2) - so both are kept apart all the way to the markup.

import { asArray, asNumber } from "@/entities/app-state";

/** One profile file of a role: where it lives, its model and its skills. */
export interface ProfileView {
  /** `path` as `views/agents.py` spells it (`config:agents.backend`). */
  path: string;
  model: string | null;
  skills: string[];
}

/** One role's row, as the two sections print it. */
export interface AgentRoleView {
  name: string;
  dispatches: number | null;
  failed: number | null;
  p50Minutes: number | null;
  p90Minutes: number | null;
  tasks: number | null;
  merged: number | null;
  rub: number | null;
  credits: number | null;
  gatesApproved: number | null;
  gatesTotal: number | null;
  toolErrorsPerSession: number | null;
  /** The last ISO stamp the role was seen at, or `null`. */
  lastUsed: string | null;
  /** The model the role's profile declares. */
  modelsProfile: string | null;
  /** The model the role's last session actually ran. */
  modelsUsed: string | null;
  profiles: ProfileView[];
  /** Whether the role ran at all in the window (`dispatches > 0`). */
  used: boolean;
}

/** The whole section: the window and the roles. */
export interface ProductivityView {
  windowDays: number | null;
  roles: AgentRoleView[];
}

/** A non-empty trimmed string, or `null`. */
function textOf(value: unknown): string | null {
  if (typeof value !== "string") return null;
  const text = value.trim();
  return text === "" ? null : text;
}

/** A record, or `null` for every other shape. */
function recordOf(value: unknown): Record<string, unknown> | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null;
}

/** A list of non-empty strings: the skills of a profile. */
function stringsOf(value: unknown): string[] {
  return asArray(value).flatMap((item) => {
    const text = textOf(item);
    return text === null ? [] : [text];
  });
}

/** `profiles[]`: the files a role is configured by, with their own model. */
function profilesOf(value: unknown): ProfileView[] {
  return asArray(value).flatMap((item): ProfileView[] => {
    const row = recordOf(item);
    if (row === null) return [];
    return [
      {
        path: textOf(row["path"]) ?? "",
        model: textOf(row["model"]),
        skills: stringsOf(row["skills"]),
      },
    ];
  });
}

/** `summary.agents` as the section reads it. A missing block is "no roles". */
export function productivityViewOf(raw: unknown): ProductivityView {
  const block = recordOf(raw);
  const roles = asArray(block?.["roles"]).flatMap((item): AgentRoleView[] => {
    const row = recordOf(item);
    if (row === null) return [];
    const gates = recordOf(row["gates"]);
    const models = recordOf(row["models"]);
    const dispatches = asNumber(row["dispatches"]);
    return [
      {
        name: textOf(row["name"]) ?? "",
        dispatches,
        failed: asNumber(row["failed"]),
        p50Minutes: asNumber(row["p50Minutes"]),
        p90Minutes: asNumber(row["p90Minutes"]),
        tasks: asNumber(row["tasks"]),
        merged: asNumber(row["merged"]),
        rub: asNumber(row["rub"]),
        credits: asNumber(row["credits"]),
        gatesApproved: asNumber(gates?.["approved"]),
        gatesTotal: asNumber(gates?.["total"]),
        toolErrorsPerSession: asNumber(row["toolErrorsPerSession"]),
        lastUsed: textOf(row["lastUsed"]),
        modelsProfile: textOf(models?.["profile"]),
        modelsUsed: textOf(models?.["used"]),
        profiles: profilesOf(row["profiles"]),
        used: (dispatches ?? 0) > 0,
      },
    ];
  });
  return { windowDays: asNumber(block?.["windowDays"]), roles };
}

/**
 * Whether a role's declared model and its last-run model disagree.
 *
 * Both sides must be known: an absent `profile` and an absent `used` are two
 * absences, not a difference, and marking them would turn every unprofiled role
 * into a false alarm (R4.2).
 */
export function modelsDiffer(view: AgentRoleView): boolean {
  return view.modelsProfile !== null && view.modelsUsed !== null && view.modelsProfile !== view.modelsUsed;
}
