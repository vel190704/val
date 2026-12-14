import { musicMeta } from "../editor/MusicSection";
import { useState } from "react";
import { api, fmtBytes, fmtMs, EMOTIONS, LIBRARY_KINDS, uploadLibrary, type LibraryItem, type LibraryKind } from "../api";
import { FilePicker } from "../editor/FilePicker";
import { useLoad } from "../hooks";

const EXTS: Record<string, string[]> = {
  image: [".png", ".jpg", ".jpeg", ".webp", ".gif"],
  video: [".mp4", ".webm", ".mov"],
  audio: [".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"],
};
const ALL_EXTS = [...EXTS.image!, ...EXTS.video!, ...EXTS.audio!];

export function Thumb({ it, size = 72 }: { it: LibraryItem; size?: number }) {
  if (it.kind === "meme_image" || it.kind === "logo")
    return <img src={it.url} alt="" style={{ width: size, height: size, objectFit: "contain", background: "#222" }} />;
  if (it.kind === "meme_video")
    return <video src={it.url} muted loop autoPlay playsInline style={{ width: size, height: size, objectFit: "contain", background: "#222" }} />;
  return <audio src={it.url} controls style={{ width: size * 3 }} />;
}

/** Add a file to the library: browse source roots or upload. Licence is required. */
export function LibraryAdd({ kind, onAdded }: { kind?: LibraryKind; onAdded: (it: LibraryItem) => void }) {
  const [licence, setLicence] = useState("");
  const [source, setSource] = useState("");
  const [attribution, setAttribution] = useState("");
  const [tags, setTags] = useState("");
  const [mode, setMode] = useState<"browse" | "upload" | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [prog, setProg] = useState<number | null>(null);
  const meta = { licence, kind, source_url: source || undefined, attribution: attribution || undefined, tags };
  const ready = licence.trim().length > 0;
  const done = (it: LibraryItem) => {
    setMode(null);
    setProg(null);
    onAdded(it);
  };
  return (
    <div className="lib-add">
      <div className="grid2">
        <label>Licence * <input value={licence} onChange={(e) => setLicence(e.target.value)} placeholder="CC0, CC BY 4.0, own work, unknown…" /></label>
        <label>Source URL <input value={source} onChange={(e) => setSource(e.target.value)} placeholder="where it came from" /></label>
        <label>Credit line <input value={attribution} onChange={(e) => setAttribution(e.target.value)} placeholder="if the licence asks for one" /></label>
        <label>Tags <input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="reaction, bruh" /></label>
      </div>
      <div className="row">
        <button disabled={!ready} onClick={() => setMode(mode === "browse" ? null : "browse")}>Browse files…</button>
        <label className={`button secondary ${ready ? "" : "disabled"}`}>
          Upload…
          <input
            type="file"
            hidden
            disabled={!ready}
            accept={ALL_EXTS.join(",")}
            onChange={async (e) => {
              const f = e.target.files?.[0];
              if (!f) return;
              setErr(null);
              try {
                done(await uploadLibrary(f, meta, setProg));
              } catch (x) {
                setErr(String((x as Error).message));
                setProg(null);
              }
            }}
          />
        </label>
        {!ready && <span className="muted small">Fill in the licence first: every render lists credits.</span>}
        {prog !== null && <span className="small">uploading {Math.round(prog * 100)}%</span>}
      </div>
      {mode === "browse" && (
        <FilePicker
          exts={ALL_EXTS}
          onPick={async (path) => {
            setErr(null);
            try {
              done(await api.libraryAddLocal({ path, ...meta }));
            } catch (x) {
              setErr(String((x as Error).message));
            }
          }}
        />
      )}
      {err && <p className="error">{err}</p>}
    </div>
  );
}

function ItemRow({ it, onChange, onDelete }: { it: LibraryItem; onChange: (it: LibraryItem) => void; onDelete: () => void }) {
  const [edit, setEdit] = useState(false);
  const [d, setD] = useState({ name: it.name, licence: it.licence, attribution: it.attribution ?? "", source_url: it.source_url ?? "", tags: it.tags.join(", "), kind: it.kind,
    description: it.description ?? "", emotions: it.emotions ?? [] });
  const forMemes = ["meme_image", "meme_video", "sfx", "music"].includes(d.kind);
  const [err, setErr] = useState<string | null>(null);
  return (
    <li className="lib-item">
      <Thumb it={it} />
      <div className="grow">
        {edit ? (
          <div className="grid2">
            <label>Name <input value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} /></label>
            <label>Kind
              <select value={d.kind} onChange={(e) => setD({ ...d, kind: e.target.value as LibraryKind })}>
                {LIBRARY_KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
            </label>
            <label>Licence <input value={d.licence} onChange={(e) => setD({ ...d, licence: e.target.value })} /></label>
            <label>Credit line <input value={d.attribution} onChange={(e) => setD({ ...d, attribution: e.target.value })} /></label>
            <label>Source URL <input value={d.source_url} onChange={(e) => setD({ ...d, source_url: e.target.value })} /></label>
            <label>Tags <input value={d.tags} onChange={(e) => setD({ ...d, tags: e.target.value })} /></label>
            {forMemes && <label>What it shows <input value={d.description} maxLength={500} onChange={(e) => setD({ ...d, description: e.target.value })} placeholder="a cat staring, shocked" /></label>}
            {forMemes && (
              <fieldset className="small" style={{ gridColumn: "1 / -1" }}>
                <legend title="suggestions match these against what the evidence says happened (Memes step)">For moments of…</legend>
                {EMOTIONS.map(([k, l]) => (
                  <label key={k} className="radio">
                    <input type="checkbox" checked={d.emotions.includes(k)}
                      onChange={(e) => setD({ ...d, emotions: e.target.checked ? [...d.emotions, k] : d.emotions.filter((x) => x !== k) })} /> {l}
                  </label>
                ))}
                {!d.emotions.length && (it.emotions_auto?.length ?? 0) > 0 && <div className="muted">from the tags: {it.emotions_auto!.map((e) => EMOTIONS.find(([k]) => k === e)?.[1] ?? e).join(", ")}</div>}
              </fieldset>
            )}
          </div>
        ) : (
          <>
            <b>{it.name}</b> <span className="muted small">{LIBRARY_KINDS.find(([k]) => k === it.kind)?.[1]} · {fmtBytes(it.size_bytes)}{it.duration_ms ? ` · ${fmtMs(it.duration_ms)}` : ""}{it.width ? ` · ${it.width}×${it.height}` : ""}{it.kind === "music" ? ` · ${musicMeta(it)}` : ""}</span>
            <div className="small">
              Licence: <b>{it.licence}</b>
              {it.attribution && <> · credit: {it.attribution}</>}
              {it.source_url && <> · <a href={it.source_url} target="_blank" rel="noreferrer">source</a></>}
            </div>
            {it.tags.length > 0 && <div className="tags">{it.tags.map((t) => <span key={t} className="tag">{t}</span>)}</div>}
            {(it.emotions?.length || it.emotions_auto?.length) ? (
              <div className="small muted">for: {(it.emotions?.length ? it.emotions : it.emotions_auto ?? []).map((e) => EMOTIONS.find(([k]) => k === e)?.[1] ?? e).join(", ")}{it.emotions?.length ? "" : " (from tags)"}{it.transparent === false ? " · no transparency" : ""}</div>
            ) : ["meme_image", "meme_video"].includes(it.kind) ? <div className="small warn">not matched to any moment yet: add tags or pick what it's for</div> : null}
          </>
        )}
        {err && <p className="error small">{err}</p>}
      </div>
      <div className="col">
        {edit ? (
          <>
            <button
              onClick={async () => {
                try {
                  onChange(await api.libraryUpdate(it.id, { ...d, attribution: d.attribution || null, source_url: d.source_url || null, description: d.description || null }));
                  setEdit(false);
                  setErr(null);
                } catch (x) {
                  setErr(String((x as Error).message));
                }
              }}
            >
              Save
            </button>
            <button className="link small" onClick={() => setEdit(false)}>cancel</button>
          </>
        ) : (
          <>
            <button className="secondary" onClick={() => setEdit(true)}>Edit</button>
            <button className="link small danger" onClick={onDelete}>delete</button>
          </>
        )}
      </div>
    </li>
  );
}

export function LibraryPage() {
  const [kind, setKind] = useState("");
  const [q, setQ] = useState("");
  const { data, error, reload } = useLoad(() => api.library(kind || undefined, q || undefined), [kind, q]);
  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState<LibraryItem | null>(null);
  return (
    <div>
      {deleting && <DeleteItem it={deleting} onDone={() => { setDeleting(null); reload(); }} />}
      <div className="row between">
        <h1>Asset library</h1>
        <button onClick={() => setAdding((a) => !a)}>{adding ? "Close" : "Add to library"}</button>
      </div>
      <p className="muted small">
        Memes, sound effects, music and logos you can reuse in every Short. Keep the licence honest: renders list the credits of everything they use.
      </p>
      {adding && (
        <div className="panel">
          <LibraryAdd onAdded={() => { setAdding(false); reload(); }} />
        </div>
      )}
      <div className="row">
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">all kinds</option>
          {LIBRARY_KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <input placeholder="search name or tag" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {error && <p className="error">{error}</p>}
      {data && data.length === 0 && <p className="muted">Nothing here yet.</p>}
      <ul className="lib-list">
        {data?.map((it) => (
          <ItemRow key={it.id} it={it} onChange={reload} onDelete={() => setDeleting(it)} />
        ))}
      </ul>
    </div>
  );
}

/** E4: a library file is deleted only when nothing uses it any more. Shows what does, with the
 * fixes that can be done here (delete old saved versions / a preset); projects and the brand
 * kit are changed where they are edited. */
function DeleteItem({ it, onDone }: { it: LibraryItem; onDone: () => void }) {
  const { data: deps, error, reload } = useLoad(() => api.libraryDependents(it.id), [it.id]);
  const [msg, setMsg] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>) => {
    setMsg(null);
    try { await fn(); reload(); } catch (e) { setMsg((e as Error).message); }
  };
  if (error) return <div className="panel error">{error}</div>;
  if (!deps) return <div className="panel muted">Checking where {it.name} is used…</div>;
  const used = deps.projects.length + deps.presets.length + deps.versions.length + deps.brand_kit.length;
  return (
    <div className="panel">
      <h3>Delete “{it.name}”?</h3>
      {used === 0 ? (
        <p>Nothing uses it. The file is removed from the library for good.</p>
      ) : (
        <>
          <p className="warn">It is still used, so it can't be deleted yet: these would break (a project that no longer validates, a preset or version that can't be applied).</p>
          {deps.projects.length > 0 && (
            <div>
              <b>Projects</b> (remove it in the editor):
              <ul>{deps.projects.map((p) => <li key={p.id}><a href={`#/p/${p.id}`}>{p.title}</a></li>)}</ul>
            </div>
          )}
          {deps.presets.length > 0 && (
            <div>
              <b>Presets</b>:
              <ul>{deps.presets.map((p) => (
                <li key={p.id}>{p.name} <button className="link small danger" onClick={() => confirm(`Delete the preset “${p.name}”?`) && run(() => api.del(`/presets/${p.id}`))}>delete preset</button></li>
              ))}</ul>
            </div>
          )}
          {deps.versions.length > 0 && (
            <div>
              <b>Saved versions</b> ({deps.versions.length}, in {[...new Set(deps.versions.map((v) => v.project_title))].join(", ")})
              <button className="link small danger" onClick={() => confirm(`Delete ${deps.versions.length} saved version(s) that use it? You can't restore them afterwards.`) && run(async () => { for (const v of deps.versions) await api.del(`/versions/${v.id}`); })}>
                delete these versions
              </button>
            </div>
          )}
          {deps.brand_kit.length > 0 && <p><b>Brand kit</b>: change it on the <a href="#/brand">Brand kit</a> page.</p>}
        </>
      )}
      {msg && <p className="error">{msg}</p>}
      <div className="row">
        <button className="danger" disabled={used > 0} onClick={() => run(async () => { await api.libraryDelete(it.id); onDone(); })}>Delete from the library</button>
        <button className="secondary" onClick={onDone}>Cancel</button>
        {used > 0 && <button className="link small" onClick={reload}>check again</button>}
      </div>
    </div>
  );
}
