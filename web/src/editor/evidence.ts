// Plain words for F1 observations (shared by the evidence panel; tested by evidence.test.ts).
/** One thing seen in the recording (F1): what, when (recording time), how sure, from what. */
export interface Observation {
  id: string; t_ms: number; end_ms: number; kind: string; value: Record<string, unknown>;
  confidence: number; basis: "observed" | "interpreted"; evidence: { texts?: string[]; frames?: number; [k: string]: unknown };
  verdict: "none" | "confirmed" | "rejected" | "corrected"; corrected: Record<string, unknown> | null;
}
export const str = (v: unknown) => (Array.isArray(v) ? v.join(" · ") : String(v ?? ""));


/** Plain words for an observation. Names are shown exactly as read, never matched here. */
export function describe(o: Observation): string {
  const v = { ...o.value, ...(o.corrected ?? {}) };
  switch (o.kind) {
    case "round_end": return `round over: ${v.winner ? `${str(v.winner)} won` : str(v.result)}`;
    case "spike": return `spike ${str(v.state)}`;
    case "player_action": return `"${str(v.name_text)}" ${str(v.action)}`;
    case "killfeed_entry": return `killfeed shows ${str(v.names_text)}`;
    case "location": return `at ${str(v.name_text)}`;
    case "health_drop": return `health ${str(v.from)} → ${str(v.to)}`;
    case "scene_cut": return "scene cut";
    case "phase": return `${str(v.phase).replace("_", " ")} phase`;
    case "callout_banner": return str(v.text).toUpperCase();
    default: return o.kind;
  }
}
export const EDITABLE: Record<string, string> = { player_action: "name_text", killfeed_entry: "names_text", location: "name_text" };

