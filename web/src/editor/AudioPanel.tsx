import type { AudioTrack, Composition } from "@studio/composition";
import { useState } from "react";
import { api, type Job, type Media } from "../api";
import { useJob } from "../hooks";
import { JobBar } from "../components/JobBar";
import { Slider } from "./fields";
import { FilePicker } from "./FilePicker";
import { MusicSection } from "./MusicSection";
import { AudioSuggestions } from "./AudioSuggestions";

const AUDIO_EXTS = [".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus"];

function trackName(t: AudioTrack, media: Media) {
  if (t.kind === "source") {
    const s = media.audio_streams.find((a) => a.stream_index === t.stream_index);
    return `${t.label ?? "unlabelled"} · track ${(s?.audio_index ?? 0) + 1}${s?.title ? ` "${s.title}"` : ""}`;
  }
  return `${t.kind}${t.start_ms ? ` @ ${(t.start_ms / 1000).toFixed(1)} s` : ""}`;
}

export function AudioPanel({
  comp,
  media,
  projectId,
  update,
  playheadOutMs,
  flush,
  seek,
  seekOut,
}: {
  comp: Composition;
  media: Media;
  projectId: string;
  update: (fn: (c: Composition) => Composition) => void;
  playheadOutMs: () => number;
  flush: () => Promise<void>;
  seek: (clipMs: number) => void;
  seekOut: (outMs: number) => void;
}) {
  const [picking, setPicking] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const job = useJob(jobId, (j: Job) => {
    if (j.status === "succeeded" && j.result) {
      const id = String(j.result.asset_id);
      update((c) => {
        c.audio.music = {
          asset_id: id, path: null, start_ms: 0, source_offset_ms: 0, loop: true,
          fade_in_ms: 500, fade_out_ms: 1500, licence_note: null, bpm: null, beat_offset_ms: null, drops: c.audio.music?.drops ?? [], end_ms: c.audio.music?.end_ms ?? null,
        };
        return c;
      });
    }
  });

  const addMusic = async (path: string) => {
    setPicking(false);
    setErr(null);
    try {
      const m = await api.post<Media & { job: Job }>(`/projects/${projectId}/media/local`, {
        path, kind: "music",
      });
      setJobId(m.job.id);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const setTrack = (id: string, patch: Partial<AudioTrack>) =>
    update((c) => {
      c.audio.tracks = c.audio.tracks.map((t) => (t.id === id ? { ...t, ...patch } : t));
      return c;
    });

  const d = comp.audio.ducking;
  return (
    <div className="panel-body">
      <table className="tracks">
        <tbody>
          {comp.audio.tracks.map((t) => (
            <tr key={t.id} className={t.mute ? "muted-row" : ""}>
              <td>
                <label>
                  <input type="checkbox" checked={!t.mute} onChange={(e) => setTrack(t.id, { mute: !e.target.checked })} />{" "}
                  {trackName(t, media)}
                </label>
              </td>
              <td style={{ width: "45%" }}>
                <Slider label="" value={t.gain_db} min={-30} max={12} step={0.5}
                  onChange={(v) => setTrack(t.id, { gain_db: v })} fmt={(v) => `${v > 0 ? "+" : ""}${v.toFixed(1)} dB`} />
              </td>
              <td>
                {t.kind !== "source" && (
                  <button className="link small" onClick={() => update((c) => {
                    c.audio.tracks = c.audio.tracks.filter((x) => x.id !== t.id);
                    if (c.narration?.track_id === t.id) c.narration = null;
                    return c;
                  })}>remove</button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">
        The preview mixes tracks with these gains. Ducking and loudness normalisation (−14 LUFS)
        are applied in the export.
      </p>
      <AudioSuggestions comp={comp} update={update} projectId={projectId} flush={flush} seek={seek} seekOut={seekOut} />
      <MusicSection comp={comp} update={update} projectId={projectId} flush={flush} playheadOutMs={playheadOutMs}
        addFile={() => setPicking((p) => !p)} />
      {picking && <FilePicker exts={AUDIO_EXTS} onPick={addMusic} />}
      <JobBar job={job} />
      {err && <p className="error">{err}</p>}
      <label className="row">
        <input type="checkbox" checked={d.enabled} onChange={(e) => update((c) => ((c.audio.ducking.enabled = e.target.checked), c))} />
        Duck music under comms and narration
      </label>
      {d.enabled && (
        <>
          <Slider label="Music level" value={d.music_gain_normal} min={0} max={1} step={0.05}
            onChange={(v) => update((c) => ((c.audio.ducking.music_gain_normal = v), c))} />
          <Slider label="Music when ducked" value={d.music_gain_ducked} min={0} max={1} step={0.05}
            onChange={(v) => update((c) => ((c.audio.ducking.music_gain_ducked = v), c))} />
        </>
      )}
    </div>
  );
}
