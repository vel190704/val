// Thin typed client for the FastAPI backend. All paths are relative (/api via Vite proxy).

export interface Project {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  has_composition: boolean;
  /** J1/J2: null = made by hand | watch = draft from a watched folder | merged */
  origin?: string | null;
}

export interface AudioStream {
  id: string;
  stream_index: number;
  audio_index: number;
  codec: string;
  channels: number;
  sample_rate: number;
  title: string | null;
  language: string | null;
  label: string | null;
}

export interface Media {
  id: string;
  project_id: string;
  kind: string;
  status: "pending" | "ingesting" | "ready" | "error";
  error: string | null;
  original_filename: string;
  source_mode: "reference" | "copy";
  source_path: string | null;
  source_status: "ok" | "missing" | "changed";
  duration_ms: number | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  cfr_fps: number | null;
  is_vfr: boolean | null;
  proxy_url: string | null;
  contact_sheet_url: string | null;
  audio_streams: AudioStream[];
  probe?: Record<string, unknown> | null;
  created_at: string;
}

export interface Job {
  id: string;
  type: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  project_id: string | null;
  payload: Record<string, unknown>;
  result: Record<string, unknown> | null;
  progress: number;
  stage: string | null;
  error: string | null;
  attempts: number;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  /** J4 */
  priority?: number;
  cancel_requested?: boolean;
}

export interface FsEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size_bytes: number | null;
}

export interface FsListing {
  path: string | null;
  parent: string | null;
  entries: FsEntry[];
}

export type LibraryKind = "meme_image" | "meme_video" | "sfx" | "music" | "logo";

export interface LibraryItem {
  id: string;
  kind: LibraryKind;
  name: string;
  original_filename: string;
  size_bytes: number;
  duration_ms: number | null;
  width: number | null;
  height: number | null;
  has_audio: boolean;
  tags: string[];
  licence: string;
  source_url: string | null;
  attribution: string | null;
  notes: string | null;
  url: string;
  /** music (phase C): null = not analysed; bpm 0 = no steady beat */
  bpm?: number | null;
  beat_offset_ms?: number | null;
  energy?: number | null;
  mood_auto?: string | null;
  beats_sure?: boolean | null;
  /** F5: what it's for. emotions = the creator's; emotions_auto = read from the tags */
  description?: string | null;
  emotions?: string[];
  emotions_auto?: string[];
  transparent?: boolean | null;
}

/** F5 (studio/analysis/context.py CATEGORIES) */
export const EMOTIONS: [string, string][] = [
  ["funny_communication", "funny comms"], ["celebration", "celebration"], ["surprise", "surprise"],
  ["frustration", "frustration"], ["embarrassing_failure", "embarrassing fail"], ["clutch", "clutch"],
  ["impressive_gameplay", "impressive play"], ["unexpected_success", "unexpected success"],
  ["unexpected_outcome", "unexpected outcome"], ["panic", "panic"], ["awkward_silence", "awkward silence"],
  ["confusion", "confusion"], ["missed_opportunity", "missed chance"], ["teammate_betrayal", "betrayal"],
];

export const LIBRARY_KINDS: [LibraryKind, string][] = [
  ["meme_image", "Meme image"],
  ["meme_video", "Meme video / GIF"],
  ["sfx", "Sound effect"],
  ["music", "Music"],
  ["logo", "Logo"],
];

export interface Player {
  id: string;
  username: string;
  is_friend: boolean;
  main_agent_id: string | null;
  notes: string | null;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export interface LibraryDependents {
  projects: { id: string; title: string }[];
  presets: { id: string; name: string }[];
  versions: { id: string; project_id: string; project_title: string; label: string; auto: boolean; created_at: string }[];
  brand_kit: { id: string; name: string }[];
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? undefined : { "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const j = await res.json();
      detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* not json */
    }
    throw new ApiError(res.status, detail);
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export const api = {
  get: <T>(p: string) => req<T>("GET", p),
  post: <T>(p: string, b?: unknown) => req<T>("POST", p, b ?? {}),
  put: <T>(p: string, b: unknown) => req<T>("PUT", p, b),
  patch: <T>(p: string, b: unknown) => req<T>("PATCH", p, b),
  del: (p: string) => req<void>("DELETE", p),
  /** I1: what the creator did with a suggestion (local, never blocks the edit). */
  feedback: (kind: string, action: string, data: Record<string, unknown>, project_id?: string) =>
    req<void>("POST", "/feedback", { kind, action, data, project_id: project_id ?? null }).catch(() => undefined),

  projects: () => req<Project[]>("GET", "/projects"),
  project: (id: string) => req<Project>("GET", `/projects/${id}`),
  createProject: (title: string) => req<Project>("POST", "/projects", { title }),
  media: (projectId: string) => req<Media[]>("GET", `/projects/${projectId}/media`),
  mediaOne: (id: string) => req<Media>("GET", `/media/${id}`),
  addLocal: (projectId: string, path: string, copy = false) =>
    req<Media & { job: Job }>("POST", `/projects/${projectId}/media/local`, {
      path,
      copy_into_storage: copy,
    }),
  labelAudio: (mediaId: string, streamId: string, label: string | null) =>
    req<Media>("PATCH", `/media/${mediaId}/audio/${streamId}`, { label }),
  job: (id: string) => req<Job>("GET", `/jobs/${id}`),
  jobs: (projectId: string) => req<Job[]>("GET", `/jobs?project_id=${projectId}&limit=30`),
  retryJob: (id: string) => req<Job>("POST", `/jobs/${id}/retry`),
  library: (kind?: string, q?: string) => {
    const p = new URLSearchParams();
    if (kind) p.set("kind", kind);
    if (q) p.set("q", q);
    return req<LibraryItem[]>("GET", `/library?${p}`);
  },
  libraryAddLocal: (body: { path: string; licence: string; kind?: string; name?: string; source_url?: string; attribution?: string; tags?: string }) =>
    req<LibraryItem>("POST", "/library/local", body),
  libraryUpdate: (id: string, body: Partial<Omit<LibraryItem, "tags">> & { tags?: string }) =>
    req<LibraryItem>("PATCH", `/library/${id}`, body),
  libraryDelete: (id: string) => req<void>("DELETE", `/library/${id}`),
  /** E4: what still uses a library item (deleting is refused until nothing does) */
  libraryDependents: (id: string) => req<LibraryDependents>("GET", `/library/${id}/dependents`),
  players: () => req<Player[]>("GET", "/players"),
  createPlayer: (b: { username: string; is_friend?: boolean; main_agent_id?: string | null }) => req<Player>("POST", "/players", b),
  updatePlayer: (id: string, b: Partial<Player>) => req<Player>("PATCH", `/players/${id}`, b),
  deletePlayer: (id: string) => req<void>("DELETE", `/players/${id}`),
  addLocalKind: (projectId: string, path: string, kind: "video" | "music" | "speaker", copy = false) =>
    req<Media & { job: Job }>("POST", `/projects/${projectId}/media/local`, { path, kind, copy_into_storage: copy }),
  fs: (path?: string) =>
    req<FsListing>("GET", path ? `/fs?path=${encodeURIComponent(path)}` : "/fs"),
};

/** Raw-body streaming upload with progress (XHR: fetch has no upload progress). */
export function uploadFile(
  projectId: string,
  file: File,
  onProgress: (frac: number) => void,
): Promise<Media & { job: Job }> {
  return uploadRaw(`/api/projects/${projectId}/media/upload?filename=${encodeURIComponent(file.name)}`, file, onProgress);
}

export function uploadLibrary(
  file: File,
  meta: { licence: string; kind?: string; name?: string; source_url?: string; attribution?: string; tags?: string },
  onProgress: (frac: number) => void,
): Promise<LibraryItem> {
  const p = new URLSearchParams({ filename: file.name });
  for (const [k, v] of Object.entries(meta)) if (v) p.set(k, v);
  return uploadRaw(`/api/library/upload?${p}`, file, onProgress);
}

function uploadRaw<T>(url: string, file: File, onProgress: (frac: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.setRequestHeader("content-type", "application/octet-stream");
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText));
      else {
        let msg = xhr.statusText;
        try {
          msg = JSON.parse(xhr.responseText).detail ?? msg;
        } catch {
          /* ignore */
        }
        reject(new ApiError(xhr.status, msg));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, "network error"));
    xhr.send(file);
  });
}

export function fmtMs(ms: number | null | undefined): string {
  if (ms == null) return "–";
  const neg = ms < 0;
  const t = Math.abs(Math.round(ms));
  const m = Math.floor(t / 60000);
  const s = Math.floor((t % 60000) / 1000);
  const r = t % 1000;
  return `${neg ? "-" : ""}${m}:${String(s).padStart(2, "0")}.${String(r).padStart(3, "0")}`;
}

/** Parse "m:ss.mmm", "ss.mmm", "ss" or plain ms ("12345ms") into integer ms. */
export function parseTime(s: string): number | null {
  const t = s.trim();
  if (/^\d+ms$/.test(t)) return parseInt(t, 10);
  const m = t.match(/^(?:(\d+):)?(\d+)(?:\.(\d{1,3}))?$/);
  if (!m) return null;
  const min = m[1] ? parseInt(m[1], 10) : 0;
  const sec = parseInt(m[2]!, 10);
  const frac = m[3] ? parseInt(m[3].padEnd(3, "0"), 10) : 0;
  return min * 60000 + sec * 1000 + frac;
}

export function fmtBytes(n: number | null | undefined): string {
  if (n == null) return "";
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < u.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v.toFixed(i ? 1 : 0)} ${u[i]}`;
}
