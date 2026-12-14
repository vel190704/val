"""H1: exports of a finished render: presets, resolution / fps / quality, a chosen cover frame,
organised folders, validation against the master, history, and comparing renders.

A render is the master (1080×1920, the project's fps, loudness-normalised AAC with the true peak
checked after encoding: E1). An export is made *from* it:
- the "master" quality copies the streams (bit-exact, no generation loss);
- other settings re-encode the video (scale with lanczos, fps filter), and the audio is copied
  whenever its bitrate allows, so the loudness stays exactly the master's. When it must be
  re-encoded it is measured again and turned down if AAC pushed the true peak over the ceiling.

Exports go under `export_dir` (default `<storage>/exports`), never next to a source recording:
    <export_dir>/<project-slug>/<YYYY-MM-DD>_<title-slug>[_<variant-slug>]_<preset>[_<n>].mp4
with the cover (`.jpg`) and a sidecar (`.json`: settings, checks, credits) beside it.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

Quality = Literal["master", "high", "standard", "small"]
HEIGHT_FOR = {1080: 1920, 720: 1280, 540: 960}
# CRF (x264) / CQ (NVENC), max video bitrate (kbit/s), audio bitrate (kbit/s, None = copy)
QUALITY = {"high": (17, 20000, None), "standard": (20, 12000, None), "small": (24, 5000, 160)}


@dataclass(frozen=True)
class Settings:
    width: int = 1080  # 1080 | 720 | 540 (height follows: 9:16)
    fps: int | None = None  # None = the master's; else 30 / 60 (never above the master's)
    quality: Quality = "master"

    @property
    def height(self) -> int:
        return HEIGHT_FOR[self.width]


PRESETS: dict[str, tuple[str, str, Settings]] = {
    "youtube": ("YouTube Shorts", "the render as is (no re-encode): best for uploading",
                Settings()),
    "youtube_30": ("YouTube Shorts · 30 fps", "1080×1920 at 30 fps, high quality",
                   Settings(fps=30, quality="high")),
    "share_720": ("Share · 720p", "720×1280, 30 fps: small enough for chat apps",
                  Settings(width=720, fps=30, quality="standard")),
    "preview_540": ("Preview · 540p", "540×960, 30 fps, small: to send for feedback",
                    Settings(width=540, fps=30, quality="small")),
}


def resolve(preset: str | None, width: int | None = None, fps: int | None = None,
            quality: str | None = None, master_fps: float = 30) -> tuple[str, Settings]:
    """(preset id or "custom", settings). Raises ValueError for unsupported values."""
    base = PRESETS[preset][2] if preset in PRESETS else Settings()
    if preset is not None and preset not in PRESETS:
        raise ValueError(f"unknown export preset {preset!r}")
    w = width if width is not None else base.width
    if w not in HEIGHT_FOR:
        raise ValueError(f"width must be one of {sorted(HEIGHT_FOR)}")
    q = quality if quality is not None else base.quality
    if q not in ("master", *QUALITY):
        raise ValueError(f"unknown quality {q!r}")
    f = fps if fps is not None else base.fps
    if f is not None and f not in (30, 60):
        raise ValueError("fps must be 30 or 60")
    if f is not None and f > round(master_fps) + 0.01:
        raise ValueError(f"the render is {master_fps:g} fps: an export can't add frames")
    if f is not None and abs(f - master_fps) < 0.01:
        f = None
    s = Settings(w, f, q)  # type: ignore[arg-type]
    if q == "master" and (w != 1080 or f is not None):
        s = Settings(w, f, "high")  # a copy can't scale or drop frames
    custom = preset is None or (width, fps, quality) != (None, None, None) and s != base
    return ("custom" if custom else preset or "custom"), s


def is_copy(s: Settings) -> bool:
    return s.quality == "master"


def ffmpeg_args(src: Path, out: Path, s: Settings, encoder: str, master_audio_kbps: int
                ) -> list[str]:
    """Args after `ffmpeg` for one export (built here, run by the worker)."""
    if is_copy(s):
        return ["-i", str(src), "-map", "0", "-c", "copy", "-movflags", "+faststart", str(out)]
    from studio.media.encoder import h264_args

    crf, maxrate, akbps = QUALITY[s.quality]
    vf = [f"scale={s.width}:{s.height}:flags=lanczos"] if s.width != 1080 else []
    if s.fps:
        vf.append(f"fps={s.fps}")
    args = ["-i", str(src), "-map", "0:v:0", "-map", "0:a?"]
    if vf:
        args += ["-vf", ",".join(vf)]
    args += h264_args(encoder, crf)  # type: ignore[arg-type]
    args += ["-maxrate", f"{maxrate}k", "-bufsize", f"{maxrate * 2}k"]
    if akbps is None or akbps >= master_audio_kbps:
        args += ["-c:a", "copy"]
    else:
        args += ["-c:a", "aac", "-b:a", f"{akbps}k"]
    return [*args, "-movflags", "+faststart", str(out)]


def audio_copied(s: Settings, master_audio_kbps: int) -> bool:
    if is_copy(s):
        return True
    akbps = QUALITY[s.quality][2]
    return akbps is None or akbps >= master_audio_kbps


# ---------- organised folders ----------


def slug(text: str, n: int = 40) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    t = re.sub(r"[^A-Za-z0-9]+", "-", t).strip("-").lower()
    return t[:n].strip("-") or "short"


def target_path(export_dir: Path, project_title: str, short_title: str | None,
                variant_name: str | None, preset: str, when: datetime) -> Path:
    """A free path in the project's folder (a number is added rather than overwriting)."""
    folder = export_dir / slug(project_title)
    stem = f"{when:%Y-%m-%d}_{slug(short_title or project_title)}"
    if variant_name:
        stem += f"_{slug(variant_name, 24)}"
    stem += f"_{preset}"
    p = folder / f"{stem}.mp4"
    n = 2
    while p.exists() or p.with_suffix(".part.mp4").exists():
        p = folder / f"{stem}_{n}.mp4"
        n += 1
    return p


# ---------- checks against the master ----------


def loudness_checks(master: dict | None, export: dict | None, ceiling_db: float | None,
                    copied: bool) -> list[dict]:
    """The export must sound like the master: same integrated loudness (±0.1 LU when the audio
    was copied, ±0.5 LU re-encoded) and the true peak under the ceiling."""
    from studio.render.validate import Check

    if not master or master.get("integrated_lufs") is None:
        return []
    mi = master["integrated_lufs"]
    ei = (export or {}).get("integrated_lufs")
    tol = 0.1 if copied else 0.5
    out = [Check(name="loudness_as_master", ok=ei is not None and abs(ei - mi) <= tol,
                 expected=f"{mi}±{tol} LUFS (the master)", actual=f"{ei} LUFS")]
    tp = (export or {}).get("true_peak_dbtp")
    if ceiling_db is not None:
        out.append(Check(name="true_peak", ok=tp is None or tp <= ceiling_db + 0.1,
                         expected=f"≤{ceiling_db} dBTP", actual=f"{tp} dBTP"))
    return [c.model_dump() for c in out]


# ---------- comparing renders ----------


@dataclass
class Row:
    what: str
    a: str
    b: str
    note: str = ""


def _mb(n: int | None) -> str:
    return "?" if n is None else f"{n / 1e6:.1f} MB"


def _kbps(size: int | None, ms: int | None) -> int | None:
    return None if not size or not ms else round(size * 8 / ms)


def compare(a: dict, b: dict) -> list[dict]:
    """Side by side: what each render is, how long, how big, how loud, what QA said. Facts only:
    which one is *better* is the creator's call."""
    def val(r: dict) -> dict:
        rep = r.get("report") or {}
        v = rep.get("validation") or {}
        ln = v.get("loudness") or {}
        checks = v.get("checks") or []
        return {
            "variant": r.get("variant_name") or "as edited",
            "duration": rep.get("duration_ms"),
            "size": v.get("size_bytes"),
            "lufs": ln.get("integrated_lufs"), "tp": ln.get("true_peak_dbtp"),
            "warn": [c["name"] for c in checks if not c.get("ok") and c.get("warning")],
            "fail": [c["name"] for c in checks if not c.get("ok") and not c.get("warning")],
            "encoder": rep.get("encoder"),
            "time": sum((rep.get("timings_s") or {}).values()) or None,
            "sha": rep.get("composition_sha1"),
            "when": str(r.get("created_at") or "")[:16].replace("T", " "),
        }
    x, y = val(a), val(b)
    rows = [Row("variant", x["variant"], y["variant"]),
            Row("rendered", x["when"], y["when"])]
    d1, d2 = x["duration"], y["duration"]
    rows.append(Row("length", f"{(d1 or 0) / 1000:.2f} s", f"{(d2 or 0) / 1000:.2f} s",
                    "" if d1 is None or d2 is None or d1 == d2 else
                    f"{(d2 - d1) / 1000:+.2f} s"))
    k1, k2 = _kbps(x["size"], d1), _kbps(y["size"], d2)
    rows.append(Row("file size", _mb(x["size"]), _mb(y["size"])))
    rows.append(Row("average bitrate", f"{k1} kbit/s" if k1 else "?",
                    f"{k2} kbit/s" if k2 else "?"))
    rows.append(Row("loudness", f"{x['lufs']} LUFS", f"{y['lufs']} LUFS",
                    "" if x["lufs"] is None or y["lufs"] is None or
                    abs(x["lufs"] - y["lufs"]) < 0.5 else "differs by ≥ 0.5 LU"))
    rows.append(Row("true peak", f"{x['tp']} dBTP", f"{y['tp']} dBTP"))
    rows.append(Row("warnings", ", ".join(x["warn"]) or "none", ", ".join(y["warn"]) or "none"))
    rows.append(Row("failed checks", ", ".join(x["fail"]) or "none",
                    ", ".join(y["fail"]) or "none"))
    rows.append(Row("encoder", str(x["encoder"]), str(y["encoder"])))
    rows.append(Row("render time", f"{x['time']:.0f} s" if x["time"] else "?",
                    f"{y['time']:.0f} s" if y["time"] else "?"))
    rows.append(Row("edit", (x["sha"] or "?")[:8], (y["sha"] or "?")[:8],
                    "same edit" if x["sha"] and x["sha"] == y["sha"] else "different edits"))
    return [asdict(r) for r in rows]
