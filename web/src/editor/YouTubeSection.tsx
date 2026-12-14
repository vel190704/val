import { fmtMs } from "@studio/composition";
import { useEffect, useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";
import type { Render } from "./RenderPanel";

interface Status { client: boolean; connected: boolean; channel: { id: string; title: string } | null; quota: { day: string; used: number; limit: number; per_upload: number } }
interface Upload {
  id: string; render_id: string; file: string; title: string; privacy: string; status: string; bytes_sent: number; size_bytes: number;
  video_id: string | null; studio_url: string | null; watch_url: string | null; channel_title: string | null; warnings: string[]; error: string; resumable: boolean; created_at: string;
}
interface Pkg { title: string; description: string; tags: string[] }
interface Exp { id: string; render_id: string; status: string; preset_name: string; path: string | null; file_exists: boolean }

const VIS = { private: "Private (only you)", unlisted: "Unlisted (anyone with the link)", public: "Public (everyone)" } as const;
type Vis = keyof typeof VIS;

/** H2: upload a finished render (or one of its exports) to the creator's channel. Private by
 * default; unlisted / public must be typed; a final confirmation lists exactly what is sent.
 * Tokens stay on the server; nothing is uploaded without this button. */
export function YouTubeSection({ projectId, render, coverMs }: { projectId: string; render: Render | undefined; coverMs: number | null }) {
  const st = useLoad(() => api.get<Status>("/youtube/status"), []);
  const ups = useLoad(() => api.get<Upload[]>(`/projects/${projectId}/youtube/uploads`), [projectId]);
  const exps = useLoad(() => api.get<Exp[]>(`/projects/${projectId}/exports`), [projectId, render?.id]);
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [desc, setDesc] = useState("");
  const [tags, setTags] = useState("");
  const [vis, setVis] = useState<Vis>("private");
  const [typed, setTyped] = useState("");
  const [file, setFile] = useState<string>("");  // "" = the render itself, else an export id
  const [cover, setCover] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [connecting, setConnecting] = useState(false);
  const busy = ups.data?.some((u) => u.status === "queued" || u.status === "uploading");
  useEffect(() => {
    if (!busy && !connecting) return;
    const t = setInterval(() => { ups.reload(); if (connecting) st.reload(); }, 2000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy, connecting]);
  useEffect(() => { if (st.data?.connected) setConnecting(false); }, [st.data?.connected]);

  const ok = render?.status === "succeeded";
  useEffect(() => {  // prefill from the upload package (saved details or the draft)
    if (!open || !ok) return;
    api.get<Pkg>(`/renders/${render!.id}/package`).then((p) => {
      setTitle(p.title); setDesc(p.description); setTags(p.tags.join(", "));
    }).catch(() => {});
  }, [open, ok, render]);

  const s = st.data;
  const myExports = (exps.data ?? []).filter((e) => e.render_id === render?.id && e.status === "succeeded" && e.file_exists);
  const tagList = tags.split(",").map((t) => t.trim()).filter(Boolean);
  const left = s ? s.quota.limit - s.quota.used : 0;

  return (
    <div className="hook-card">
      <p><b>YouTube</b> <span className="muted small">uploads go to your channel as <b>private</b> unless you choose otherwise each time; nothing is published by the app on its own</span></p>
      {!s ? <p className="small muted">…</p> : !s.client ? (
        <div className="small">
          <p>To connect, add your own OAuth client: Google Cloud console → APIs &amp; Services → enable <i>YouTube Data API v3</i> → Credentials → <i>Create OAuth client ID</i> → <i>Desktop app</i> → download the JSON and pick it here. It's stored on this computer only.</p>
          <input type="file" accept="application/json,.json" onChange={async (e) => {
            const f = e.target.files?.[0]; if (!f) return;
            setErr(null);
            try { await api.post("/youtube/client", JSON.parse(await f.text())); st.reload(); } catch (x) { setErr((x as Error).message); }
          }} />
        </div>
      ) : !s.connected ? (
        <div className="row wrap small">
          <button onClick={async () => {
            setErr(null);
            try {
              const r = await api.post<{ auth_url: string }>("/youtube/connect");
              window.open(r.auth_url, "_blank", "noopener"); setConnecting(true);
            } catch (x) { setErr((x as Error).message); }
          }}>Connect YouTube channel</button>
          {connecting && <span className="muted">finish signing in in the new tab…</span>}
        </div>
      ) : (
        <div className="row wrap small">
          <span>Connected to <b>{s.channel?.title}</b></span>
          <span className="muted">· quota today {s.quota.used}/{s.quota.limit} units ({Math.floor(left / s.quota.per_upload)} uploads left)</span>
          <button className="link small" onClick={async () => {
            if (!confirm("Disconnect this channel? The app's access is revoked and the token deleted.")) return;
            await api.post("/youtube/disconnect"); st.reload();
          }}>disconnect</button>
          {ok && !open && <button className="secondary small" onClick={() => setOpen(true)}>Upload “{render!.variant_name ?? "As edited"}”…</button>}
        </div>
      )}

      {open && ok && s?.connected && (
        <div className="small">
          <label>Title <input value={title} maxLength={100} style={{ width: "100%" }} onChange={(e) => setTitle(e.target.value)} /></label>
          <span className="muted">{title.length}/100</span>
          <label>Description <textarea rows={4} style={{ width: "100%" }} value={desc} onChange={(e) => setDesc(e.target.value)} /></label>
          <label>Tags (comma-separated) <input value={tags} style={{ width: "100%" }} onChange={(e) => setTags(e.target.value)} /></label>
          <div className="row wrap">
            <label>File <select value={file} onChange={(e) => setFile(e.target.value)}>
              <option value="">the render (master)</option>
              {myExports.map((e) => <option key={e.id} value={e.id}>export: {e.preset_name}</option>)}
            </select></label>
            <label><input type="checkbox" checked={cover && coverMs != null} disabled={coverMs == null} onChange={(e) => setCover(e.target.checked)} />
              {coverMs != null ? ` cover at ${fmtMs(coverMs)}` : " cover (pick one under Cover frame ideas)"}</label>
            <label>Visibility <select value={vis} onChange={(e) => { setVis(e.target.value as Vis); setTyped(""); }}>
              {(Object.keys(VIS) as Vis[]).map((v) => <option key={v} value={v}>{VIS[v]}</option>)}
            </select></label>
          </div>
          {vis !== "private" && (
            <p className="warn">This video will be <b>{vis}</b>{vis === "public" ? " and can show up for everyone" : ""}. Type <b>{vis}</b> to confirm: <input value={typed} onChange={(e) => setTyped(e.target.value)} style={{ width: 90 }} /></p>
          )}
          <div className="row">
            <button disabled={!title.trim() || (vis !== "private" && typed !== vis)} onClick={async () => {
              const summary = `Upload to “${s.channel?.title}”?\n\nTitle: ${title}\nVisibility: ${VIS[vis]}\nFile: ${file ? "export" : "the render"}\nTags: ${tagList.join(", ") || "none"}\nCover: ${cover && coverMs != null ? fmtMs(coverMs) : "YouTube picks"}\n\nThis uses about ${s.quota.per_upload} of your ${left} quota units left today.`;
              if (!confirm(summary)) return;
              setErr(null);
              try {
                await api.post(`/renders/${render!.id}/youtube`, {
                  title, description: desc, tags: tagList, privacy: vis, export_id: file || null,
                  cover_ms: cover && coverMs != null ? coverMs : null, confirm: true,
                  confirm_visibility: vis === "private" ? null : typed,
                });
                setOpen(false); ups.reload(); st.reload();
              } catch (x) {
                const m = (x as Error).message;
                if (m.includes("already uploaded") && confirm(`${m}\n\nUpload a second copy anyway?`)) {
                  await api.post(`/renders/${render!.id}/youtube`, {
                    title, description: desc, tags: tagList, privacy: vis, export_id: file || null,
                    cover_ms: cover && coverMs != null ? coverMs : null, confirm: true,
                    confirm_visibility: vis === "private" ? null : typed, again: true,
                  }).then(() => { setOpen(false); ups.reload(); st.reload(); }, (y) => setErr((y as Error).message));
                } else setErr(m);
              }
            }}>Upload…</button>
            <button className="secondary" onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </div>
      )}
      {err && <p className="error small">{err}</p>}

      {ups.data && ups.data.length > 0 && (
        <ul className="small">
          {ups.data.map((u) => (
            <li key={u.id}>
              <b>{u.title}</b> · {u.privacy} · <span className={u.status === "succeeded" ? "ok" : u.status === "failed" ? "error" : ""}>{u.status}</span>
              {u.status === "uploading" && u.size_bytes > 0 && ` ${Math.round((100 * u.bytes_sent) / u.size_bytes)} %`}
              {u.studio_url && <> · <a href={u.studio_url} target="_blank" rel="noreferrer">open in YouTube Studio</a></>}
              {u.error && <span className="error"> · {u.error}</span>}
              {u.warnings.map((w) => <span key={w} className="warn"> · ⚠ {w}</span>)}
              {u.status === "failed" && <button className="link small" onClick={async () => {
                setErr(null);
                try { await api.post(`/youtube/uploads/${u.id}/retry`); ups.reload(); } catch (x) { setErr((x as Error).message); }
              }}>{u.resumable ? "resume" : "retry"}</button>}
              {u.status === "queued" && <button className="link small" onClick={async () => { await api.post(`/youtube/uploads/${u.id}/cancel`); ups.reload(); }}>cancel</button>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
