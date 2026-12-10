import { Img } from "remotion";
import { agentById } from "../agents";

export interface Speaker {
  username: string;
  agent_id: string;
  portrait?: string | null;
}

/** Agent portrait (or coloured initials badge) + in-game username. Never a real photo (rule 2). */
export function Portrait({ s, size }: { s: Speaker; size: number }) {
  const a = agentById(s.agent_id);
  const ring = { width: size, height: size, borderRadius: size / 2, border: `4px solid ${a.color}`, boxSizing: "border-box" as const };
  return s.portrait ? (
    <Img src={s.portrait} style={{ ...ring, objectFit: "cover", background: "#111" }} />
  ) : (
    <div style={{ ...ring, background: a.color, display: "flex", alignItems: "center", justifyContent: "center", fontFamily: "Anton", fontSize: size * 0.42, color: "white" }}>
      {a.name.slice(0, 2).toUpperCase()}
    </div>
  );
}

export function SpeakerTag({ s }: { s: Speaker }) {
  const a = agentById(s.agent_id);
  return (
    <div style={{ display: "inline-flex", alignItems: "center", gap: 14, padding: "8px 22px 8px 8px", borderRadius: 48, background: "rgba(0,0,0,0.72)", marginBottom: 14 }}>
      <Portrait s={s} size={72} />
      <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-start", lineHeight: 1.05 }}>
        <span style={{ fontFamily: "Montserrat", fontWeight: 800, fontSize: 34, color: "white" }}>{s.username}</span>
        <span style={{ fontFamily: "Montserrat", fontWeight: 700, fontSize: 22, color: a.color, textTransform: "uppercase", letterSpacing: 1 }}>{a.name}</span>
      </div>
    </div>
  );
}
