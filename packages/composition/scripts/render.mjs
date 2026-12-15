#!/usr/bin/env node
// Headless renderer used by backend/studio/render/remotion_bridge.py.
//
//   node scripts/render.mjs --props props.json --out out.mp4 --assets <dir> \
//        [--bundle-cache <dir>] [--concurrency N] [--crf 18] [--still <frame> --out x.png]
//
// - "asset:<name>" strings anywhere in the props are rewritten to URLs of a tiny local HTTP
//   server that serves --assets (with Range support), so the webpack bundle can be cached and
//   reused across renders regardless of where the media lives.
// - Progress is printed as JSON lines on stdout: {"type":"progress","progress":0.42,...}
import { bundle } from "@remotion/bundler";
import { ensureBrowser, renderMedia, renderStill, selectComposition } from "@remotion/renderer";
import { createHash } from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgDir = path.resolve(here, "..");

function arg(name, def = undefined) {
  const i = process.argv.indexOf(`--${name}`);
  return i > 0 ? process.argv[i + 1] : def;
}
const emit = (o) => process.stdout.write(JSON.stringify(o) + "\n");

const MIME = {
  ".mp4": "video/mp4", ".webm": "video/webm", ".wav": "audio/wav", ".m4a": "audio/mp4",
  ".mp3": "audio/mpeg", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
  ".svg": "image/svg+xml", ".webp": "image/webp",
};

function serve(dir) {
  const root = path.resolve(dir);
  const server = http.createServer((req, res) => {
    const rel = decodeURIComponent(new URL(req.url, "http://x").pathname).replace(/^\/+/, "");
    const file = path.resolve(root, rel);
    if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      res.writeHead(404).end();
      return;
    }
    const size = fs.statSync(file).size;
    const type = MIME[path.extname(file).toLowerCase()] ?? "application/octet-stream";
    const headers = { "content-type": type, "accept-ranges": "bytes", "access-control-allow-origin": "*" };
    const m = /bytes=(\d*)-(\d*)/.exec(req.headers.range ?? "");
    if (m) {
      const start = m[1] ? parseInt(m[1], 10) : size - parseInt(m[2], 10);
      const end = m[1] && m[2] ? Math.min(parseInt(m[2], 10), size - 1) : size - 1;
      res.writeHead(206, { ...headers, "content-range": `bytes ${start}-${end}/${size}`, "content-length": end - start + 1 });
      fs.createReadStream(file, { start, end }).pipe(res);
    } else {
      res.writeHead(200, { ...headers, "content-length": size });
      if (req.method === "HEAD") res.end();
      else fs.createReadStream(file).pipe(res);
    }
  });
  return new Promise((resolve) => server.listen(0, "127.0.0.1", () => resolve(server)));
}

function rewriteAssets(obj, base) {
  if (typeof obj === "string") return obj.startsWith("asset:") ? `${base}/${encodeURIComponent(obj.slice(6))}` : obj;
  if (Array.isArray(obj)) return obj.map((v) => rewriteAssets(v, base));
  if (obj && typeof obj === "object") return Object.fromEntries(Object.entries(obj).map(([k, v]) => [k, rewriteAssets(v, base)]));
  return obj;
}

function srcHash() {
  const h = createHash("sha256");
  const walk = (d) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) walk(p);
      else h.update(p.slice(pkgDir.length)).update(fs.readFileSync(p));
    }
  };
  walk(path.join(pkgDir, "src"));
  h.update(fs.readFileSync(path.join(pkgDir, "package.json")));
  return h.digest("hex").slice(0, 16);
}

async function getBundle(cacheDir) {
  const out = path.join(cacheDir, `bundle-${srcHash()}`);
  if (fs.existsSync(path.join(out, "index.html"))) {
    emit({ type: "stage", stage: "bundle", cached: true });
    return out;
  }
  emit({ type: "stage", stage: "bundle", cached: false });
  fs.mkdirSync(cacheDir, { recursive: true });
  const tmp = `${out}.tmp-${process.pid}`;
  await bundle({ entryPoint: path.join(pkgDir, "src", "entry.ts"), outDir: tmp, onProgress: () => {} });
  fs.rmSync(out, { recursive: true, force: true });
  fs.renameSync(tmp, out);
  return out;
}

async function main() {
  const propsFile = arg("props");
  const out = arg("out");
  const assets = arg("assets");
  if (!propsFile || !out || !assets) throw new Error("usage: --props p.json --out o.mp4 --assets dir");
  const cache = arg("bundle-cache", path.join(pkgDir, ".remotion", "bundles"));
  const concurrency = parseInt(arg("concurrency", "0"), 10) || null;
  const crf = parseInt(arg("crf", "18"), 10);
  const still = arg("still");

  // A pre-installed Chrome / headless shell (offline machines, Docker images built without
  // network): REMOTION_BROWSER_EXECUTABLE. Otherwise Remotion downloads its own once.
  const browserExecutable = process.env.REMOTION_BROWSER_EXECUTABLE || null;
  emit({ type: "stage", stage: "browser" });
  await ensureBrowser({ browserExecutable });
  const serveUrl = await getBundle(cache);
  const server = await serve(assets);
  const base = `http://127.0.0.1:${server.address().port}`;
  try {
    const inputProps = rewriteAssets(JSON.parse(fs.readFileSync(propsFile, "utf8")), base);
    const composition = await selectComposition({ serveUrl, id: "Short", inputProps, browserExecutable });
    emit({ type: "stage", stage: "render", frames: composition.durationInFrames, fps: composition.fps });
    if (still !== undefined) {
      await renderStill({ composition, serveUrl, output: out, inputProps, frame: parseInt(still, 10), imageFormat: "png", browserExecutable });
    } else {
      let last = 0;
      await renderMedia({
        composition, serveUrl, codec: "h264", outputLocation: out, inputProps, crf,
        muted: true, concurrency, imageFormat: "jpeg", jpegQuality: 92, pixelFormat: "yuv420p",
        colorSpace: "bt709", x264Preset: "medium", overwrite: true, browserExecutable,
        onProgress: ({ progress, renderedFrames, encodedFrames }) => {
          const now = Date.now();
          if (now - last > 400 || progress === 1) {
            last = now;
            emit({ type: "progress", progress, renderedFrames, encodedFrames });
          }
        },
      });
    }
    emit({ type: "done", out });
  } finally {
    server.close();
  }
}

main().catch((e) => {
  emit({ type: "error", message: String(e?.stack ?? e) });
  process.exit(1);
});
