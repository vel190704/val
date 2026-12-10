#!/usr/bin/env bash
# Generate tiny deterministic test clips with ffmpeg (testsrc2 video + sine tones).
# Usage: scripts/make_fixtures.sh [out_dir] [-f]   (-f regenerates existing files)
#
#   cfr_720p30_2a.mkv   1280x720 @30 CFR, 2 AAC tracks (440 Hz "game", 880 Hz "voice_chat")  ~ OBS MKV
#   cfr_1080p60_2a.mp4  1920x1080 @60 CFR, 2 AAC tracks (330 Hz, 660 Hz)
#   vfr_720p_2a.mkv     1280x720, VFR: 30 fps for t<2s then 60 fps, 2 AAC tracks
set -euo pipefail

OUT="${1:-backend/tests/fixtures}"
FORCE="${2:-}"
DUR=4
mkdir -p "$OUT"

ff() { ffmpeg -hide_banner -loglevel error -y "$@"; }
need() { [[ "$FORCE" == "-f" || ! -s "$1" ]]; }

VENC=(-c:v libx264 -preset veryfast -crf 38 -pix_fmt yuv420p -g 30)
AENC=(-c:a aac -b:a 64k -ac 2)
tones() {  # $1 $2 = frequencies; emits two lavfi audio inputs
  echo -f lavfi -i "sine=frequency=$1:sample_rate=48000:duration=$DUR"
  echo -f lavfi -i "sine=frequency=$2:sample_rate=48000:duration=$DUR"
}

f="$OUT/cfr_720p30_2a.mkv"
if need "$f"; then
  # shellcheck disable=SC2046
  ff -f lavfi -i "testsrc2=size=1280x720:rate=30:duration=$DUR" $(tones 440 880) \
     -map 0:v -map 1:a -map 2:a "${VENC[@]}" "${AENC[@]}" \
     -metadata:s:a:0 title=game -metadata:s:a:1 title=voice_chat "$f"
  echo "wrote $f"
fi

f="$OUT/cfr_1080p60_2a.mp4"
if need "$f"; then
  # shellcheck disable=SC2046
  ff -f lavfi -i "testsrc2=size=1920x1080:rate=60:duration=$DUR" $(tones 330 660) \
     -map 0:v -map 1:a -map 2:a "${VENC[@]}" -g 60 "${AENC[@]}" -movflags +faststart "$f"
  echo "wrote $f"
fi

f="$OUT/vfr_720p_2a.mkv"
if need "$f"; then
  # Start from 60 fps, drop every other frame during the first 2 s -> frame gaps of 33 ms then 16.7 ms.
  # shellcheck disable=SC2046
  ff -f lavfi -i "testsrc2=size=1280x720:rate=60:duration=$DUR" $(tones 440 880) \
     -map 0:v -map 1:a -map 2:a \
     -vf "select='if(lt(t,2),not(mod(n,2)),1)'" -fps_mode passthrough \
     "${VENC[@]}" "${AENC[@]}" "$f"
  echo "wrote $f"
fi

# Speech fixture (offline TTS comms on the voice_chat track) for transcription/e2e tests.
uv --directory backend run --quiet python -m studio.devtools.speech_fixture \
  "$(cd "$OUT" && pwd)" $FORCE

# Tiny music loop (chord) to exercise music + ducking.
f="$OUT/music_loop.m4a"
if need "$f"; then
  ff -f lavfi -i "aevalsrc=0.15*sin(2*PI*220*t)+0.1*sin(2*PI*277.18*t)+0.1*sin(2*PI*329.63*t):s=48000:d=4" \
     -ac 2 -c:a aac -b:a 64k "$f"
  echo "wrote $f"
fi

# Meme fixtures (M2): a PNG sticker and a 1.5 s video meme with a beep.
f="$OUT/meme.png"
if need "$f"; then
  ff -f lavfi -i "color=c=0xFFD60A:s=320x240:d=1,drawbox=x=20:y=20:w=280:h=200:color=0xE5383B:t=fill" \
     -frames:v 1 "$f"
  echo "wrote $f"
fi
f="$OUT/meme_clip.mp4"
if need "$f"; then
  ff -f lavfi -i "testsrc2=size=320x320:rate=30:duration=1.5" \
     -f lavfi -i "aevalsrc=0.3*sin(2*PI*1320*t):s=48000:d=1.5" \
     -c:v libx264 -preset ultrafast -pix_fmt yuv420p -c:a aac -b:a 64k -shortest "$f"
  echo "wrote $f"
fi
