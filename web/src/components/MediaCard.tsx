import { api, fmtMs, type Media } from "../api";

const LABELS = ["game", "my_mic", "voice_chat", "music", "ignore"];

export function MediaInfo({ media, onChange }: { media: Media; onChange: (m: Media) => void }) {
  const relabel = async (streamId: string, value: string) => {
    let label: string | null = value || null;
    if (value === "player:") {
      const id = window.prompt("Player id for this per-speaker track (letters, digits, _ or -)");
      if (!id) return;
      label = `player:${id}`;
    }
    onChange(await api.labelAudio(media.id, streamId, label));
  };

  return (
    <div className="media-info">
      <h3 title={media.source_path ?? ""}>{media.original_filename}</h3>
      {media.source_status !== "ok" && (
        <p className="error">
          Source {media.source_status}: {media.source_path}.{" "}
          {media.source_status === "missing"
            ? "Is the drive/partition mounted?"
            : "The file changed since it was added — re-add it."}
        </p>
      )}
      {media.status === "error" && <pre className="error small">{media.error}</pre>}
      <dl className="kv">
        <dt>Status</dt>
        <dd>{media.status}</dd>
        <dt>Mode</dt>
        <dd>{media.source_mode === "reference" ? "referenced in place" : "copied to storage"}</dd>
        <dt>Video</dt>
        <dd>
          {media.width ? `${media.width}×${media.height} @ ${media.fps} fps` : "–"}
          {media.is_vfr && <span className="warn"> · variable frame rate (fixed on extract)</span>}
        </dd>
        <dt>Duration</dt>
        <dd>{fmtMs(media.duration_ms)}</dd>
      </dl>
      {media.audio_streams.length > 0 && (
        <table className="tracks">
          <thead>
            <tr>
              <th>#</th>
              <th>Track title</th>
              <th>Format</th>
              <th>Label</th>
            </tr>
          </thead>
          <tbody>
            {media.audio_streams.map((a) => (
              <tr key={a.id}>
                <td>{a.audio_index + 1}</td>
                <td>{a.title ?? <span className="muted">(untitled)</span>}</td>
                <td className="muted small">
                  {a.codec} · {a.channels}ch · {a.sample_rate / 1000} kHz
                </td>
                <td>
                  <select
                    value={a.label?.startsWith("player:") ? a.label : (a.label ?? "")}
                    onChange={(e) => relabel(a.id, e.target.value)}
                    aria-label={`Label for audio track ${a.audio_index + 1}`}
                  >
                    <option value="">— unlabelled —</option>
                    {LABELS.map((l) => (
                      <option key={l} value={l}>
                        {l}
                      </option>
                    ))}
                    {a.label?.startsWith("player:") && <option value={a.label}>{a.label}</option>}
                    <option value="player:">player:… (per-speaker)</option>
                  </select>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {media.contact_sheet_url && (
        <details>
          <summary>Contact sheet</summary>
          <img className="sheet" src={media.contact_sheet_url} alt="contact sheet" />
        </details>
      )}
    </div>
  );
}
