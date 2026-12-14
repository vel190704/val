// F3 moment candidates as the Clip step shows them (pure; tested by moments.test.ts).

export interface MomentRef {
  type: "incident" | "observation" | "highlight" | "caption" | "hook"; id: string; pov: string;
  recording_ms: number; main_ms: number; main_end_ms: number; kind: string; raw: string[];
  confidence: number; note: string;
}
export interface Factor { factor: string; label: string; points: number; max: number; evidence_ids: string[]; note: string }
export interface Edge { edge: "in" | "out"; basis: "evidence" | "heuristic"; reason: string }
export interface Moment {
  id: string; key: string; start_ms: number; end_ms: number; title: string;
  why: { text: string; evidence_ids: string[] }[];
  event_confidence: number | null; event_basis: string | null;
  entertainment: { score: number; breakdown: Factor[]; missing: string[]; coverage: string };
  evidence: MomentRef[]; uncertain: string[];
  clip: { in_ms: number; out_ms: number; edges: Edge[] };
  incident_ids: string[]; anchor: "event" | "reaction" | "hook";
  status: "candidate" | "confirmed" | "rejected";
  override: { title?: string; in_ms?: number; out_ms?: number } | null; built_at: string;
}
export interface MomentsResponse { moments: Moment[]; notes: string[]; stale: boolean }

/** The creator's edits win over what was suggested. */
export function effective(m: Moment) {
  return {
    title: m.override?.title || m.title,
    in_ms: m.override?.in_ms ?? m.clip.in_ms,
    out_ms: m.override?.out_ms ?? m.clip.out_ms,
    edited: !!m.override,
  };
}

/** "92% (observed)" / "no gameplay claim" / "100% (confirmed by you)". */
export function eventWords(m: Moment): string {
  if (m.event_confidence === null) return m.anchor === "hook" ? "your mark" : "no gameplay claim";
  return `${Math.round(m.event_confidence * 100)}%${m.event_basis && m.event_basis !== "observed" ? ` (${m.event_basis})` : ""}`;
}

/** Where each clip edge comes from; the last word per edge wins (that's the one applied). */
export function edgeWords(m: Moment): string {
  const last = (e: "in" | "out") => [...m.clip.edges].reverse().find((x) => x.edge === e);
  return (["in", "out"] as const).map((e) => {
    const x = last(e);
    return x ? `${e}: ${x.reason}${x.basis === "heuristic" ? " (rule of thumb)" : ""}` : "";
  }).filter(Boolean).join(" · ");
}

export function refLine(r: MomentRef, fmt: (ms: number) => string): string {
  const what: Record<MomentRef["type"], string> = { incident: "incident", observation: "HUD", highlight: "audio", caption: "captions", hook: "your edit" };
  const at = r.recording_ms === r.main_ms ? fmt(r.main_ms) : `${fmt(r.recording_ms)} in its recording = ${fmt(r.main_ms)} here`;
  const raw = r.raw.filter(Boolean).map((x) => `“${x}”`).join(", ");
  return [r.pov, what[r.type], at, `${Math.round(r.confidence * 100)}%`, raw && `read: ${raw}`, r.type === "incident" ? r.note : ""]
    .filter(Boolean).join(" · ");
}
