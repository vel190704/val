import type { CaptionSegment, Composition } from "@studio/composition";
import { useEffect, useState } from "react";
import { api, fmtMs, type Job } from "../api";
import { useJob } from "../hooks";
import { JobBar } from "../components/JobBar";
import { TimeInput } from "./fields";

interface Voice { id: string; name: string; locale: string }
interface TtsResult {
  asset_id: string; duration_ms: number; provider: string; voice: string; rate: string;
  text: string; segments: CaptionSegment[]; word_timing: string;
}

export function NarrationPanel({
  comp,
  projectId,
  update,
}: {
  comp: Composition;
  projectId: string;
  update: (fn: (c: Composition) => Composition) => void;
}) {
  const [text, setText] = useState(comp.narration?.text ?? "");
  const [provider, setProvider] = useState<"edge" | "espeak">(
    (comp.narration?.provider as "edge" | "espeak") ?? "edge");
  const [voices, setVoices] = useState<Voice[]>([]);
  const [voice, setVoice] = useState(comp.narration?.voice ?? "");
  const [rate, setRate] = useState(comp.narration?.rate ?? "+0%");
  const [startMs, setStartMs] = useState(0);
  const [captions, setCaptions] = useState(true);
  const [jobId, setJobId] = useState<string | null>(null);
  const [result, setResult] = useState<TtsResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const job = useJob(jobId, (j: Job) => j.status === "succeeded" && setResult(j.result as unknown as TtsResult));
  const dur = comp.clip.out_ms - comp.clip.in_ms;

  useEffect(() => {
    api.get<Voice[]>(`/tts/voices?provider=${provider}`).then((v) => {
      setVoices(v);
      setVoice((cur) => (v.some((x) => x.id === cur) ? cur : (v[0]?.id ?? "")));
    }).catch(() => setVoices([]));
  }, [provider]);

  const generate = async () => {
    setErr(null);
    setResult(null);
    try {
      const j = await api.post<Job>(`/projects/${projectId}/tts`, { text, provider, voice, rate });
      setJobId(j.id);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const apply = (r: TtsResult) =>
    update((c) => {
      c.audio.tracks = c.audio.tracks.filter((t) => t.kind !== "narration");
      c.audio.tracks.push({
        id: "a_narr", kind: "narration", source_id: null, stream_index: null,
        asset_id: r.asset_id, path: null, label: null, start_ms: startMs, gain_db: 0,
        mute: false, fade_in_ms: 0, fade_out_ms: 0, sync_offset_ms: 0,
      });
      c.narration = { text: r.text, provider: r.provider, voice: r.voice, rate: r.rate,
        track_id: "a_narr", duration_ms: r.duration_ms };
      if (captions) {
        c.captions.source = "tts_script";
        c.captions.segments = r.segments
          .map((s) => ({
            ...s, start_ms: s.start_ms + startMs, end_ms: Math.min(dur, s.end_ms + startMs),
            words: s.words.map((w) => ({ ...w, s: w.s + startMs, e: w.e + startMs })),
          }))
          .filter((s) => s.start_ms < dur && s.end_ms > s.start_ms);
      }
      return c;
    });

  const over = result ? startMs + result.duration_ms - dur : 0;
  return (
    <div className="panel-body">
      <p className="muted small">
        Type the exact script. TTS reads it word for word, and captions are built from the script,
        not re-transcribed. Leave this empty for a comms-only Short.
      </p>
      <textarea rows={4} value={text} onChange={(e) => setText(e.target.value)}
        placeholder="Wait for it… he really thought the Sage wall would save him." />
      <div className="row wrap">
        <select value={provider} onChange={(e) => setProvider(e.target.value as "edge" | "espeak")}>
          <option value="edge">edge (online, natural)</option>
          <option value="espeak">espeak (offline, robotic)</option>
        </select>
        <select value={voice} onChange={(e) => setVoice(e.target.value)} aria-label="Voice">
          {voices.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
        </select>
        <select value={rate} onChange={(e) => setRate(e.target.value)} aria-label="Speed">
          {["-20%", "-10%", "+0%", "+10%", "+20%", "+30%"].map((r) => <option key={r} value={r}>speed {r}</option>)}
        </select>
        <button onClick={generate} disabled={!text.trim()}>Generate</button>
      </div>
      <JobBar job={job} onRetry={(j) => setJobId(j.id)} />
      {err && <p className="error">{err}</p>}
      {result && (
        <div className="draft">
          <audio controls src={`/api/media/${result.asset_id}/file`} />
          <p>
            Narration <b>{fmtMs(result.duration_ms)}</b> · clip <b>{fmtMs(dur)}</b>
            {over > 0 ? (
              <span className="error"> · runs {fmtMs(over)} past the end. Shorten the script, speed it up, or start earlier.</span>
            ) : (
              <span className="ok"> · fits</span>
            )}
          </p>
          <div className="row wrap">
            <label>start at <TimeInput value={startMs} max={dur} onChange={setStartMs} /></label>
            <label><input type="checkbox" checked={captions} onChange={(e) => setCaptions(e.target.checked)} /> replace captions with the script</label>
          </div>
          <button onClick={() => apply(result)}>Use this narration</button>
        </div>
      )}
      {comp.narration && (
        <p className="small muted">
          Current narration: “{comp.narration.text.slice(0, 80)}” · {comp.narration.voice} {comp.narration.rate}
        </p>
      )}
    </div>
  );
}
