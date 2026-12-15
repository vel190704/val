import { useState } from "react";
import { api } from "../api";
import { useLoad } from "../hooks";

export function ProjectList() {
  const { data, error, reload } = useLoad(() => api.projects(), []);
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);

  const create = async () => {
    if (!title.trim()) return;
    setBusy(true);
    try {
      const p = await api.createProject(title.trim());
      window.location.hash = `#/p/${p.id}`;
    } finally {
      setBusy(false);
      reload();
    }
  };

  return (
    <section className="panel narrow">
      <h1>Projects</h1>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          create();
        }}
      >
        <input
          placeholder="New Short title, e.g. 'Sage walls herself in'"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          aria-label="Project title"
        />
        <button disabled={busy || !title.trim()}>Create</button>
      </form>
      {error && <p className="error">{error}</p>}
      <ul className="list">
        {data?.map((p) => (
          <li key={p.id}>
            <a href={`#/p/${p.id}`}>{p.title}</a>
            {p.origin === "watch" && <span className="tag" title="made from a watched folder"> draft</span>}
            <span className="muted"> · {new Date(p.created_at).toLocaleString()}</span>
          </li>
        ))}
        {data?.length === 0 && <li className="muted">No projects yet.</li>}
      </ul>
    </section>
  );
}
