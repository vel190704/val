// VALORANT agent slugs for the roster (names only: no Riot artwork ships with the app).
// Portraits come from the user's library (kind "agent_portrait"); otherwise a coloured badge.
export interface Agent {
  id: string;
  name: string;
  role: "duelist" | "initiator" | "controller" | "sentinel";
  color: string;
}

export const AGENTS: Agent[] = [
  { id: "astra", name: "Astra", role: "controller", color: "#7B3FE4" },
  { id: "breach", name: "Breach", role: "initiator", color: "#D9822B" },
  { id: "brimstone", name: "Brimstone", role: "controller", color: "#C46A2D" },
  { id: "chamber", name: "Chamber", role: "sentinel", color: "#C9A227" },
  { id: "clove", name: "Clove", role: "controller", color: "#D16BA5" },
  { id: "cypher", name: "Cypher", role: "sentinel", color: "#8C8C8C" },
  { id: "deadlock", name: "Deadlock", role: "sentinel", color: "#5E8FB8" },
  { id: "fade", name: "Fade", role: "initiator", color: "#4B4E6D" },
  { id: "gekko", name: "Gekko", role: "initiator", color: "#8BC34A" },
  { id: "harbor", name: "Harbor", role: "controller", color: "#1E88A8" },
  { id: "iso", name: "Iso", role: "duelist", color: "#6A5ACD" },
  { id: "jett", name: "Jett", role: "duelist", color: "#7EC8E3" },
  { id: "kayo", name: "KAY/O", role: "initiator", color: "#4A6FA5" },
  { id: "killjoy", name: "Killjoy", role: "sentinel", color: "#F2C94C" },
  { id: "neon", name: "Neon", role: "duelist", color: "#2F80ED" },
  { id: "omen", name: "Omen", role: "controller", color: "#3D3B8E" },
  { id: "phoenix", name: "Phoenix", role: "duelist", color: "#F2994A" },
  { id: "raze", name: "Raze", role: "duelist", color: "#EB5757" },
  { id: "reyna", name: "Reyna", role: "duelist", color: "#9B51E0" },
  { id: "sage", name: "Sage", role: "sentinel", color: "#6FCF97" },
  { id: "skye", name: "Skye", role: "initiator", color: "#27AE60" },
  { id: "sova", name: "Sova", role: "initiator", color: "#56CCF2" },
  { id: "tejo", name: "Tejo", role: "initiator", color: "#B07D48" },
  { id: "viper", name: "Viper", role: "controller", color: "#219653" },
  { id: "vyse", name: "Vyse", role: "sentinel", color: "#A0A0C0" },
  { id: "waylay", name: "Waylay", role: "duelist", color: "#F2A7C3" },
  { id: "yoru", name: "Yoru", role: "duelist", color: "#2D3A8C" },
];

export const agentById = (id: string): Agent =>
  AGENTS.find((a) => a.id === id) ?? { id, name: id.replace(/_/g, " "), role: "duelist", color: "#777777" };
