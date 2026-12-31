// One command per step. Run in the video folder:
//   node make.mjs prepare            measure every voice file -> voiceSeconds in public/video.json
//   node make.mjs capture <url>      record each "screen" scene from the running product (actions in capture.actions.mjs)
//   node make.mjs pick               frames of each recording, one per second, and when each phrase starts - to choose zooms
//   node make.mjs draft [--only 3]   a quick half-size render, out/draft.mp4 (only scene 3: a few seconds of work, for a fix)
//   node make.mjs render             render out/video.mp4 (full quality, after Oz OKs the draft)
//   node make.mjs check              length, size, music level, a frame from the middle of each scene and at each zoom
//   node make.mjs clean              delete the working files (out/raw, out/pick, out/frames, out/draft.mp4), keep out/video.mp4
//   node make.mjs all <url>          prepare, capture, render, check
// Options: --only 2,3 (capture only these scenes)
import { execFileSync, execSync, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

const SPEC = "public/video.json";
const read = () => JSON.parse(readFileSync(SPEC, "utf8"));
const write = (v) => writeFileSync(SPEC, JSON.stringify(v, null, 2) + "\n");
const seconds = (file) => Number(execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", file]).toString());
const sceneSeconds = (s, v) => v.lead + s.voiceSeconds + v.tail;
const meanDb = (file) => {
  const r = ffmpegLog(["-i", file, "-af", "volumedetect", "-f", "null", "-"]);
  return Number(/mean_volume: (-?[\d.]+) dB/.exec(r)[1]);
};
// ffmpeg prints its analysis on stderr
function ffmpegLog(args) {
  const r = spawnSync("ffmpeg", ["-hide_banner", ...args], { encoding: "utf8" });
  return r.stderr;
}
// Beats: the narration split at punctuation, each piece timed to the voice by its pauses (silencedetect).
// A beat is { text, from, to, start, end }: characters from-to of scene.text, seconds start-end from the voice start.
function beatsOf(s) {
  const log = ffmpegLog(["-i", join("public", s.voice), "-af", "silencedetect=noise=-35dB:d=0.2", "-f", "null", "-"]);
  const starts = [...log.matchAll(/silence_start: ([\d.]+)/g)].map((m) => Number(m[1]));
  const ends = [...log.matchAll(/silence_end: ([\d.]+)/g)].map((m) => Number(m[1]));
  const dur = s.voiceSeconds;
  // pauses inside the speech (not the silence at the very start or end)
  const pauses = starts.map((a, i) => [a, ends[i] ?? dur]).filter(([a, b]) => a > 0.15 && b < dur - 0.1);
  const lead = ends.length && starts[0] < 0.05 ? ends[0] : 0;
  const tailStart = starts.length && (ends[starts.length - 1] ?? dur) >= dur - 0.1 ? starts[starts.length - 1] : dur;
  const pieces = [];
  const re = /[^,.:?!;]+[,.:?!;]*["”״]?\s*/g;
  let m;
  while ((m = re.exec(s.text))) if (m[0].trim()) pieces.push({ text: m[0].trim(), from: m.index, to: m.index + m[0].length });
  const chars = s.text.length;
  // Match boundaries between pieces to pauses, in order (dynamic programming): a matched pause costs its distance from
  // where the characters say the boundary should be; a boundary with no pause costs 1.2 s; a pause skipped costs 0.4 s.
  // Guess where each boundary falls on the speaking time (pauses hold time but no characters), then back to the clock.
  const speech = tailStart - lead - pauses.reduce((sum, [a, b]) => sum + (b - a), 0);
  const clock = (sp) => {
    let t = lead, left = sp;
    for (const [a, b] of pauses) {
      if (left <= a - t) return t + left;
      left -= a - t;
      t = b;
    }
    return t + left;
  };
  const guesses = pieces.slice(0, -1).map((p) => clock((speech * p.to) / chars));
  const mids = pauses.map(([a, b]) => (a + b) / 2);
  const B = guesses.length, P = pauses.length, NO = 1.2, SKIP = 0.4;
  const cost = Array.from({ length: B + 1 }, () => Array(P + 1).fill(Infinity));
  const from = Array.from({ length: B + 1 }, () => Array(P + 1).fill(null));
  cost[0][0] = 0;
  for (let i = 0; i <= B; i++)
    for (let k = 0; k <= P; k++) {
      const c = cost[i][k];
      if (c === Infinity) continue;
      const step = (ni, nk, add, how) => { if (c + add < cost[ni][nk]) { cost[ni][nk] = c + add; from[ni][nk] = [i, k, how]; } };
      if (i < B && k < P) step(i + 1, k + 1, Math.abs(mids[k] - guesses[i]), "match");
      if (i < B) step(i + 1, k, NO, "none");
      if (k < P) step(i, k + 1, SKIP, "skip");
    }
  const cuts = Array(B);
  for (let i = B, k = P; i > 0 || k > 0; ) {
    const [pi, pk, how] = from[i][k];
    if (how === "match") cuts[pi] = pauses[pk];
    if (how === "none") cuts[pi] = null;
    i = pi; k = pk;
  }
  // a boundary with no pause: share the time between its neighbours by characters
  for (let i = 0; i < B; i++) {
    if (cuts[i]) continue;
    const prevT = i === 0 ? lead : cuts[i - 1][1], prevC = pieces[i].from;
    let j = i + 1;
    while (j < B && !cuts[j]) j++;
    const nextT = j < B ? cuts[j][0] : tailStart, nextC = j < B ? pieces[j].to : chars;
    const t = prevT + ((nextT - prevT) * (pieces[i].to - prevC)) / Math.max(1, nextC - prevC);
    cuts[i] = [t, t];
  }
  return pieces.map((p, i) => ({
    ...p,
    start: Number((i === 0 ? lead : cuts[i - 1][1]).toFixed(2)),
    end: Number((i === pieces.length - 1 ? tailStart : cuts[i][0]).toFixed(2)),
  }));
}
// When a cue (words from the narration) is spoken, in seconds from the voice start
function cueTime(s, cue) {
  const i = s.text.indexOf(cue);
  if (i < 0) throw new Error(`scene ${s.id}: the cue "${cue}" is not in the narration text`);
  const b = s.beats.find((b) => i >= b.from && i < b.to) ?? s.beats[s.beats.length - 1];
  return b.start + ((b.end - b.start) * (i - b.from)) / Math.max(1, b.to - b.from);
}
const beatEnd = (s, cue) => {
  const i = s.text.indexOf(cue);
  return (s.beats.find((b) => i >= b.from && i < b.to) ?? s.beats[s.beats.length - 1]).end;
};

// When each phrase starts in a voice file, in seconds from the scene start
const phrases = (s, v) => {
  const log = ffmpegLog(["-i", join("public", s.voice), "-af", "silencedetect=noise=-35dB:d=0.25", "-f", "null", "-"]);
  const ends = [...log.matchAll(/silence_end: ([\d.]+)/g)].map((m) => Number(m[1]));
  return [0, ...ends].map((x) => Number((x + v.lead).toFixed(1)));
};
const [step, url] = process.argv.slice(2);
const only = process.argv.includes("--only") ? process.argv[process.argv.indexOf("--only") + 1].split(",") : null;

function prepare() {
  const v = read();
  for (const s of v.scenes) {
    const f = join("public", s.voice);
    if (!existsSync(f)) throw new Error(`scene ${s.id}: the voice file is missing: ${f}`);
    s.voiceSeconds = Number(seconds(f).toFixed(3));
    if (s.kind === "screen" && !s.clip) s.clip = `clips/${s.id}.webm`;
    s.beats = beatsOf(s);
    // card items and zooms with a cue get their time (scene seconds) from the voice
    (s.items ?? []).forEach((it, i) => { it.at = it.cue ? Number((v.lead + cueTime(s, it.cue)).toFixed(2)) : i === 0 ? 0 : it.at ?? 0; });
    for (const z of s.zoom ?? []) {
      if (!z.cue) continue;
      z.at = Number(Math.max(0, v.lead + cueTime(s, z.cue) - 0.7).toFixed(2));
      const until = v.lead + (z.until ? cueTime(s, z.until) : beatEnd(s, z.cue)) + 0.3;
      z.hold = Number(Math.max(1, until - z.at - 0.7).toFixed(2));
    }
  }
  if (v.music && !existsSync(join("public", v.music))) {
    console.log(`no file public/${v.music}: the video is made without music`);
    v.music = null;
  }
  if (v.music) {
    // Music level: musicBelowVoice dB under the average voice while speaking, twice as loud between sentences.
    const voiceDb = v.scenes.reduce((sum, s) => sum + meanDb(join("public", s.voice)), 0) / v.scenes.length;
    const musicDb = meanDb(join("public", v.music));
    const below = v.musicBelowVoice ?? 12;
    v.musicVolume = Number(Math.pow(10, (voiceDb - below - musicDb) / 20).toFixed(3));
    console.log(`music: ${below} dB under the voice while speaking, ${(below - 6).toFixed(0)} dB under between sentences (musicVolume ${v.musicVolume})`);
  }
  write(v);
  const total = v.scenes.reduce((sum, s) => sum + sceneSeconds(s, v), 0) - (v.transition / v.fps) * (v.scenes.length - 1);
  console.log(v.scenes.map((s) => `scene ${s.id}: voice ${s.voiceSeconds.toFixed(1)} s, ${s.beats.length} beats, longest ${Math.max(...s.beats.map((b) => b.end - b.start)).toFixed(1)} s`).join("\n"));
  console.log(`video length: ${Math.floor(total / 60)}:${String(Math.round(total % 60)).padStart(2, "0")}`);
}

async function capture() {
  if (!url) throw new Error("give the product's address: node make.mjs capture http://127.0.0.1:8000");
  const { chromium } = await import("playwright");
  const actions = (await import("./capture.actions.mjs")).default;
  const v = read();
  const W = actions.width ?? 1440, H = Math.round((W * 9) / 16);
  const browser = await chromium.launch();
  const base = { viewport: { width: W, height: H }, locale: actions.locale ?? "he-IL", timezoneId: "Asia/Jerusalem", deviceScaleFactor: 1 };
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  // setup once (e.g. log in), and keep its cookies for every scene
  const first = await browser.newContext(base);
  const setupPage = await first.newPage();
  await setupPage.goto(url);
  if (actions.setup) await actions.setup({ page: setupPage, wait, url });
  const storageState = await first.storageState();
  await first.close();
  const tmp = "out/raw";
  mkdirSync(tmp, { recursive: true });
  mkdirSync("public/clips", { recursive: true });
  const errors = [];
  for (const s of v.scenes.filter((s) => s.kind === "screen" && (!only || only.includes(s.id)))) {
    const act = actions.scenes[s.id];
    if (!act) throw new Error(`scene ${s.id} has no actions in capture.actions.mjs`);
    for (const f of readdirSync(tmp)) rmSync(join(tmp, f));
    const ctx = await browser.newContext({ ...base, storageState, recordVideo: { dir: tmp, size: { width: W, height: H } } });
    const created = Date.now();
    const page = await ctx.newPage();
    page.on("pageerror", (e) => errors.push(`scene ${s.id}: ${e}`));
    await page.goto(actions.start?.(s.id, url) ?? url);
    if (actions.ready) await actions.ready({ page, wait });
    const begin = Date.now();
    await act({ page, wait, seconds: sceneSeconds(s, v), cue: (words) => v.lead + cueTime(s, words) });
    const used = (Date.now() - begin) / 1000;
    const length = sceneSeconds(s, v);
    if (used > length) console.warn(`scene ${s.id}: the actions took ${used.toFixed(1)} s, the voice only ${length.toFixed(1)} s - shorten the actions or lengthen the narration`);
    await wait(Math.max(0, (length + 0.5 - used) * 1000));
    await ctx.close();
    const raw = readdirSync(tmp).find((f) => f.endsWith(".webm"));
    renameSync(join(tmp, raw), join("public", s.clip ?? `clips/${s.id}.webm`));
    s.clip = s.clip ?? `clips/${s.id}.webm`;
    s.clipTrim = Number(((begin - created) / 1000).toFixed(2));
    console.log(`scene ${s.id}: recorded, actions ${used.toFixed(1)} of ${length.toFixed(1)} s`);
  }
  await browser.close();
  write(v);
  if (errors.length) throw new Error(errors.join("\n"));
}

// Frames of each recorded scene, one per second of the scene (as it will play), plus when each phrase of the voice starts.
// Choose each zoom from these: x, y = the middle of what to show (pixel / width, pixel / height), at = a phrase start minus 0.7.
// Existing zooms are drawn as a box on the frame at their peak (out/pick/<scene>-zoom<n>.png).
function pick() {
  const v = read();
  for (const s of v.scenes.filter((s) => s.kind === "screen" && (!only || only.includes(s.id)))) {
    const dir = `out/pick/${s.id}`;
    rmSync(dir, { recursive: true, force: true });
    mkdirSync(dir, { recursive: true });
    const clip = join("public", s.clip);
    ffmpegLog(["-y", "-ss", String(s.clipTrim ?? 0), "-i", clip, "-vf", "fps=1", "-start_number", "0", `${dir}/t%02d.png`]);
    console.log(`scene ${s.id}: frames ${dir}/tNN.png (NN = second in the scene). Phrases start at: ${phrases(s, v).join(", ")} s`);
    (s.zoom ?? []).forEach((z, i) => {
      const w = 1 / z.scale, left = Math.min(1 - w, Math.max(0, z.x - w / 2)), top = Math.min(1 - w, Math.max(0, z.y - w / 2));
      const box = `drawbox=x=iw*${left}:y=ih*${top}:w=iw*${w}:h=ih*${w}:color=red:t=6`;
      ffmpegLog(["-y", "-ss", String((s.clipTrim ?? 0) + z.at + 0.7), "-i", clip, "-frames:v", "1", "-vf", box, `out/pick/${s.id}-zoom${i + 1}.png`]);
      console.log(`  zoom ${i + 1}: ${z.at}-${(z.at + 1.4 + z.hold).toFixed(1)} s, shows the red box in out/pick/${s.id}-zoom${i + 1}.png`);
    });
  }
}

const GL = process.env.REMOTION_GL ? ` --gl=${process.env.REMOTION_GL}` : "";
function draft() {
  mkdirSync("out", { recursive: true });
  let frames = "";
  if (only) {
    const v = read();
    let at = 0;
    const range = [];
    for (const s of v.scenes) {
      const len = Math.ceil(sceneSeconds(s, v) * v.fps);
      if (only.includes(s.id)) range.push(at, at + len - 1);
      at += len - v.transition;
    }
    frames = ` --frames=${Math.min(...range)}-${Math.max(...range)}`;
  }
  execSync(`npx remotion render Demo out/draft.mp4 --scale=0.5 --crf=30${frames}${GL}`, { stdio: "inherit" });
  console.log("out/draft.mp4: half size, for notes only. After Oz's OK: node make.mjs render");
}

function render() {
  mkdirSync("out", { recursive: true });
  execSync(`npx remotion render Demo out/video.mp4${GL}`, { stdio: "inherit" });
}

function clean() {
  for (const p of ["out/raw", "out/pick", "out/frames", "out/draft.mp4"]) rmSync(p, { recursive: true, force: true });
  console.log("working files deleted; out/video.mp4 kept");
}

function check() {
  const v = read();
  const file = "out/video.mp4";
  const length = seconds(file);
  console.log(`out/video.mp4: ${Math.floor(length / 60)}:${(length % 60).toFixed(1).padStart(4, "0")}, ${(readFileSync(file).length / 1e6).toFixed(1)} MB`);
  mkdirSync("out/frames", { recursive: true });
  for (const f of readdirSync("out/frames")) rmSync(join("out/frames", f));
  const grab = (t, name) => execFileSync("ffmpeg", ["-v", "error", "-y", "-ss", String(t), "-i", file, "-frames:v", "1", "-q:v", "3", `out/frames/${name}.jpg`]);
  let at = 0;
  for (const s of v.scenes) {
    const len = sceneSeconds(s, v);
    grab(at + len / 2, s.id);
    (s.zoom ?? []).forEach((z, i) => grab(at + z.at + 0.7 + Math.min(1, z.hold / 2), `${s.id}-zoom${i + 1}`));
    at += len - v.transition / v.fps;
  }
  if (v.music) {
    // the music alone, between two scenes' voices (after its fade-in): it must be heard
    const starts = [];
    let t0 = 0;
    for (const s of v.scenes) { starts.push(t0); t0 += sceneSeconds(s, v) - v.transition / v.fps; }
    const gaps = v.scenes.slice(0, -1).map((s, i) => [starts[i] + v.lead + s.voiceSeconds + 0.35, starts[i + 1] + v.lead - 0.35]).filter(([a, b]) => b - a >= 0.3 && a > 2);
    const db = (a, b) => Number(/mean_volume: (-?[\d.]+) dB/.exec(ffmpegLog(["-ss", a.toFixed(2), "-t", (b - a).toFixed(2), "-i", file, "-vn", "-af", "volumedetect", "-f", "null", "-"]))?.[1]);
    const alone = gaps.length ? db(...gaps[0]) : NaN;
    const whole = db(0, length);
    console.log(`sound: whole video ${whole} dB; music alone between scenes ${alone} dB${!(alone > -40) ? " - TOO QUIET, nobody will hear it" : ""}`);
  }
  console.log(`frames: out/frames/<scene>.jpg and <scene>-zoom<n>.jpg - look at every one before showing anyone`);
}

const steps = { prepare, capture, pick, draft, render, check, clean };
if (step === "all") { prepare(); await capture(); render(); check(); }
else if (steps[step]) await steps[step]();
else console.log("steps: prepare | capture <url> | pick | draft | render | check | clean | all <url>");
