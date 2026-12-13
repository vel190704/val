// Who is shown on screen for a player id / chat sender, with the privacy rule applied.
// Rule 1+2: a person shows as agent portrait + in-game username, never a photo.
import type { Composition } from "./types.generated";

export interface Speaker {
  username: string;
  /** null = unknown agent (e.g. a chat sender not on the roster): neutral badge */
  agent_id: string | null;
  portrait?: string | null;
  /** privacy "blur" mode: draw the name blurred */
  hidden?: boolean;
}

type Ctx = Pick<Composition, "roster"> & { privacy?: Composition["privacy"] };

const norm = (n: string) => n.split("#")[0]!.trim().toLowerCase();

/** A roster player by id, or by name (case-insensitive, #TAG optional). */
export function findRosterPlayer(c: Ctx, playerId: string | null | undefined, name?: string) {
  const ps = c.roster.players;
  if (playerId) return ps.find((p) => p.player_id === playerId) ?? null;
  if (name) return ps.find((p) => norm(p.username) === norm(name)) ?? null;
  return null;
}

/** Placeholder name used when hiding someone in "rename" mode. */
export function anonName(team: "ally" | "enemy" | null, channel?: "team" | "all" | "party"): string {
  if (team === "enemy") return "Enemy";
  if (team === "ally" || channel === "team" || channel === "party") return "Teammate";
  return "Player";
}

export function resolveSpeaker(
  c: Ctx,
  portraits: Record<string, string> | undefined,
  playerId: string | null | undefined,
  name?: string,
  channel?: "team" | "all" | "party",
): Speaker | null {
  const p = findRosterPlayer(c, playerId, name);
  if (!p && !name) return null;
  const friend = !!p?.is_friend;
  const s: Speaker = p
    ? { username: p.username, agent_id: p.agent_id, portrait: portraits?.[p.agent_id] ?? null }
    : { username: name!, agent_id: null, portrait: null };
  if (c.privacy?.hide_non_friends && !friend) {
    if (c.privacy.mode === "rename") s.username = anonName(p?.team ?? null, channel);
    else s.hidden = true;
  }
  return s;
}
