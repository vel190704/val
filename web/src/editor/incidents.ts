// F2 incidents as the Clip step shows them (pure; tested by incidents.test.ts).

/** One piece of evidence an incident was built from. Times: `recording_ms` on its own
 * recording, `main_ms` on the main (clip) recording. `raw` = the text as OCR read it. */
export interface IncidentEvidence {
  id: string; source: "hud_ocr" | "highlight" | "transcript"; media_id: string; source_id: string;
  pov: string; recording_ms: number; recording_end_ms: number; main_ms: number; main_end_ms: number;
  kind: string; value: Record<string, unknown>; raw: string[]; confidence: number;
  basis: "observed" | "inferred" | "uncertain"; verdict: string;
}
export interface Incident {
  id: string; key: string; start_ms: number; end_ms: number; kind: string; title: string;
  confidence: number; basis: "observed" | "inferred" | "uncertain";
  facts: { kind: string; povs: string[]; evidence_ids: string[] }[];
  evidence: IncidentEvidence[];
  contradictions: { kind: string; message: string; evidence_ids: string[]; minor?: boolean }[];
  summary: { text: string; evidence_ids: string[] }[];
  clip: { in_ms: number; out_ms: number; reason: string };
  status: "candidate" | "confirmed" | "rejected";
  override: { title?: string; summary?: { text: string }[]; clip?: { in_ms: number; out_ms: number } } | null;
  built_at: string;
}
export interface IncidentsResponse {
  incidents: Incident[]; notes: string[]; stale: boolean;
  sources: { media_id: string; label: string; offset_ms: number; analysed: boolean }[];
}

/** What the creator sees: their corrections win over what was built. */
export function effective(i: Incident) {
  return {
    title: i.override?.title || i.title,
    summary: i.override?.summary ?? i.summary,
    clip: i.override?.clip ?? i.clip,
    corrected: !!i.override,
  };
}

/** The POVs whose evidence an incident uses, in order of first appearance. */
export function povs(i: Incident): string[] {
  return [...new Set(i.evidence.map((e) => e.pov))];
}

export const BASIS_WORDS: Record<Incident["basis"], string> = {
  observed: "seen on screen",
  inferred: "inferred from readings",
  uncertain: "uncertain",
};

/** Confirmed first, rejected last; then by time. */
export function ordered(xs: Incident[]): Incident[] {
  const rank = { confirmed: 0, candidate: 1, rejected: 2 } as const;
  return [...xs].sort((a, b) => rank[a.status] - rank[b.status] || a.start_ms - b.start_ms);
}

/** Evidence line: where it came from and the raw reading. */
export function evidenceLine(e: IncidentEvidence, fmt: (ms: number) => string): string {
  const where = e.source === "hud_ocr" ? "HUD" : e.source === "highlight" ? "audio" : "captions";
  const at = e.recording_ms === e.main_ms ? fmt(e.recording_ms)
    : `${fmt(e.recording_ms)} in its recording = ${fmt(e.main_ms)} here`;
  const raw = e.raw.filter(Boolean).map((r) => `“${r}”`).join(", ");
  return `${e.pov} · ${where} · ${at} · ${Math.round(e.confidence * 100)}%${raw ? ` · read: ${raw}` : ""}${e.verdict !== "none" ? ` · ${e.verdict}` : ""}`;
}
