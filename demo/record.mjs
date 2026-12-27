// Records the demo from the running product, following demo/script.md: same scenes, same times.
// Usage, with the app already running in demo mode on a fresh database:
//   node demo/record.mjs http://127.0.0.1:8000 demo/out
// Needs Playwright with Chromium, and ffmpeg. Options: --without 6 leaves scene 6 out; --only 3,4 records a part;
// --mix keeps the last recording and only adds the captions and the sound again.
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const { chromium } = process.argv.includes("--mix") ? {} : createRequire(process.env.PLAYWRIGHT_FROM || import.meta.url)("playwright");
const [url, out, ...rest] = process.argv.slice(2);
const option = (name) => (rest.includes(name) ? rest[rest.indexOf(name) + 1].split(",").map(Number) : null);
const WIDTH = 1280, HEIGHT = 640, BAND = 80; // the captions get their own band, so they never hide the screen

// ---- the script: | # | from-to | screen | narration |
const seconds = (text) => text.split(":").reduce((sum, part) => sum * 60 + Number(part), 0);
const script = readFileSync(fileURLToPath(new URL("script.md", import.meta.url)), "utf8").split("\n")
  .filter((line) => /^\| \d+ \|/.test(line)).map((line) => line.split("|").map((cell) => cell.trim()))
  .map(([, id, time, , text]) => {
    const [from, to] = time.split("-").map(seconds);
    return { id: Number(id), length: to - from, text: text.replace(/\s*\*\*.*?\*\*/g, "") };
  })
  .filter(({ id }) => !(option("--without") || []).includes(id) && (option("--only") || [id]).includes(id));

// ---- the voice: demo/narration/<scene>.mp3, in parts: heard at this second of the scene, from and to in the file, and its sentences
const voice = {
  1: [[0.8]], 2: [[1]], 3: [[1]],
  4: [[0.5, 0, 4.4, 2], [7.5, 4.4, 9.4, 1], [18.8, 9.4]],
  5: [[1]],
  6: [[0.3, 0, 2.15, 1], [11.4, 2.15]],
  7: [[1]],
  8: [[3, 0, 12.3, 2], [18, 12.3]],
  9: [[0.8]], 10: [[0.8]],
};
const clip = (id) => fileURLToPath(new URL(`narration/${id}.mp3`, import.meta.url));
const duration = (file) => Number(execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", file]));
const spoken = script.flatMap(({ id, length, text }, n) => {
  if (!existsSync(clip(id))) throw new Error(`the narration of scene ${id} is missing: ${clip(id)}`);
  const sentences = text.match(/[^.?!]+[.?!]*["”]?[.?!]*/g);
  const start = script.slice(0, n).reduce((sum, scene) => sum + scene.length, 0);
  let next = 0;
  return voice[id].map(([at, from = 0, to = duration(clip(id)), count = sentences.length], part) => {
    if (at + to - from > (voice[id][part + 1]?.[0] ?? length)) throw new Error(`the narration of scene ${id} is longer than its place`);
    const said = sentences.slice(next, next += count).join("");
    return { file: clip(id), from, to, at: start + at, text: said };
  });
});

const wait = (ms) => new Promise((done) => setTimeout(done, ms));
let page, begin, lead, sound; // sound: the customer's recording, heard at the moment it is played
const card = (title, ...lines) => page.evaluate(([title, lines]) => {
  const box = document.createElement("div");
  box.id = "demo-card";
  Object.assign(box.style, { position: "fixed", inset: 0, zIndex: 99, background: "#1f4d3a", color: "white", display: "grid", placeContent: "center", textAlign: "center", gap: "1rem" });
  for (const [text, size] of [[title, "3rem"], ...lines.map((line) => [line, "1.7rem"])]) {
    const row = document.createElement("div");
    Object.assign(row.style, { fontSize: size, fontWeight: size === "3rem" ? 700 : 400 });
    row.textContent = text;
    box.append(row);
  }
  document.querySelector("#demo-card")?.remove();
  document.body.append(box);
}, [title, lines]);
const noCard = () => page.evaluate(() => document.querySelector("#demo-card")?.remove());
const open = async (id) => {
  const row = page.locator("#queue button", { hasText: new RegExp(`${id}\\b`) });
  await row.scrollIntoViewIfNeeded();
  await wait(600);
  await row.click();
  await wait(1500);
};
const click = async (where, pause = 2000) => {
  const target = where.first();
  await target.scrollIntoViewIfNeeded();
  await target.hover();
  await wait(700);
  await target.click();
  await wait(pause);
};
const draft = () => page.locator("#draft");
const button = (text) => draft().getByRole("button", { name: text });

const login = async () => {
  await noCard();
  await page.selectOption("#login-name", { index: 1 });
  await page.locator("#login-password").pressSequentially("zmiron-demo", { delay: 90 });
  await click(page.getByRole("button", { name: "כניסה" }), 4000);
  const waiting = await page.evaluate(async () => (await (await fetch("/api/messages?done=false")).json()).messages.filter((m) => !["ready", "manual"].includes(m.status)).length);
  if (waiting) throw new Error(`${waiting} drafts are not ready yet, try again in a minute`);
};

const scenes = {
  1: () => card("10 הזמנות שגויות ביום", "180 ₪ כל אחת", "זמירון הפצה · כל השמות והנתונים בסרטון מומצאים"),
  2: async () => {
    await login();
    await page.locator("#queue").hover();
    await page.mouse.wheel(0, 500);
    await wait(2500);
    await page.mouse.wheel(0, -500);
  },
  3: async () => {
    await open("m02");
    await wait(17500);
    await click(button("בדקתי, זה נכון"), 3000);
  },
  4: async () => {
    await open("m03");
    await wait(9000);
    await click(button("גבינת מוצרלה מגורדת"), 3000);
    await click(button("תיקון"), 500);
    await draft().locator("form.edit input[type=number]").pressSequentially("2", { delay: 200 });
    await click(button("שמירה"), 2500);
    await open("m21");
    await draft().getByText("לא נמצא בקטלוג").first().scrollIntoViewIfNeeded();
  },
  5: async () => {
    await open("m32");
    await wait(4500);
    await open("m35");
  },
  6: async () => {
    await open("r01");
    await wait(1500);
    await page.evaluate(() => document.querySelector("#message audio").play());
    sound = { file: fileURLToPath(new URL("../data/recordings/r01.ogg", import.meta.url)), at: (Date.now() - begin) / 1000 - lead };
  },
  7: async () => {
    await open("m43");
    await wait(3500);
    await click(draft().locator("article, li, .line").getByRole("button", { name: /אורז/ }), 3500);
    await click(page.getByRole("button", { name: "לזכור" }), 3000);
  },
  8: async () => {
    await open("m04");
    await wait(3000);
    await click(button("אישור והעברה ל-Priority"), 9500);
    await open("m25");
  },
  9: () => card("102 מתוך 103 מוצרים נכונים", "0 טעויות שקטות ב-145 שורות", "נבדק על 58 הודעות שכתבנו בעצמנו"),
  10: () => card("ארבעה שלבים, 90 יום", "מ-10 הזמנות שגויות ביום ל-5", "הקמה 85,000 ₪ · עד 9,000 ₪ בחודש · לפני מע\"מ", "הצעד הבא: 20 הודעות אמיתיות, בלי שמות וטלפונים", "קריינות: elevenlabs.io"),
};

// ---- captions: the narration in short pieces, shown while they are heard
const stamp = (t) => `${Math.floor(t / 3600)}:${String(Math.floor(t / 60) % 60).padStart(2, "0")}:${(t % 60).toFixed(2).padStart(5, "0")}`;
function pieces(text) {
  const found = [];
  for (const sentence of text.match(/[^.?!]+[.?!]*/g)) {
    const width = sentence.trim().length / Math.ceil(sentence.trim().length / 70); // equal parts, so no word is left alone
    let line = "";
    for (const word of sentence.trim().split(/\s+/)) {
      if (line && line.length + word.length / 2 > width) { found.push(line); line = ""; }
      line = `${line} ${word}`.trim();
    }
    if (line) found.push(line);
  }
  return found;
}
function captions() {
  const rows = spoken.flatMap(({ text, at, from: first, to }) => {
    const parts = pieces(text), all = parts.join("").length, length = to - first;
    return parts.map((part) => {
      const from = at;
      at += length * part.length / all;
      return `Dialogue: 0,${stamp(from)},${stamp(at)},Main,,0,0,0,,\u202B${part}\u202C`;
    });
  });
  return `[Script Info]\nPlayResX: ${WIDTH}\nPlayResY: ${HEIGHT + BAND}\nWrapStyle: 0\n\n[V4+ Styles]\n`
    + "Format: Name, Fontname, Fontsize, PrimaryColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
    + "Style: Main,Arial,30,&H00FFFFFF,&H00000000,0,1,0,0,2,40,40,22,177\n\n[Events]\n"
    + "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + rows.join("\n") + "\n";
}

if (!rest.includes("--mix")) {
const { mode } = await (await fetch(new URL("/health", url))).json();
if (mode !== "replay") throw new Error("the app is not in demo mode, and this script approves an order");
mkdirSync(out, { recursive: true });
for (const name of readdirSync(out)) if (/^(scene-\d+\.png|page@.*\.webm|captions\.ass|timeline\.json|voice\.wav|demo\.mp4)$/.test(name)) rmSync(join(out, name)); // only its own earlier files
const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: WIDTH, height: HEIGHT }, locale: "he-IL", timezoneId: "Asia/Jerusalem", recordVideo: { dir: out, size: { width: WIDTH, height: HEIGHT } } });
const errors = [];
begin = Date.now();
page = await context.newPage();
page.on("pageerror", (error) => errors.push(String(error)));
await page.goto(url);
await page.locator("#login-name option").nth(1).waitFor({ state: "attached" });
if (script.every(({ id }) => id > 2)) await login(); // a part of the film starts after the login
else await card(" ");
lead = (Date.now() - begin) / 1000 + 0.5; // cut from the start of the film
await wait(500);
let planned = 0;
for (const { id, length } of script) {
  await noCard();
  await scenes[id]();
  planned += length;
  const left = (lead + planned) * 1000 - (Date.now() - begin);
  if (left < 0) throw new Error(`scene ${id} is ${(-left / 1000).toFixed(1)} seconds longer than in the script`);
  await page.screenshot({ path: join(out, `scene-${id}.png`) });
  await wait(Math.max(0, (lead + planned) * 1000 - (Date.now() - begin)));
}
await context.close();
await browser.close();
if (errors.length) throw new Error(errors.join("\n"));
writeFileSync(join(out, "timeline.json"), JSON.stringify({ lead, sound }));
}
const { lead: cut, sound: customer } = JSON.parse(readFileSync(join(out, "timeline.json"), "utf8"));
const total = script.reduce((sum, { length }) => sum + length, 0);
writeFileSync(join(out, "captions.ass"), captions());
const film = readdirSync(out).find((name) => name.endsWith(".webm"));
const tracks = [...spoken, ...(customer ? [{ file: customer.file, from: 0, to: duration(customer.file), at: customer.at }] : [])].sort((a, b) => a.at - b.at);
tracks.forEach((track, n) => { if (n && tracks[n - 1].at + tracks[n - 1].to - tracks[n - 1].from > track.at) throw new Error(`two voices at once at ${track.at.toFixed(1)} seconds`); });
const mix = tracks.map(({ from, to, at }, n) => `[${n}:a]atrim=${from}:${to},asetpts=PTS-STARTPTS,aresample=44100,aformat=channel_layouts=mono,loudnorm=I=-16:TP=-1.5,aresample=44100,adelay=${Math.round(at * 1000)}:all=1[t${n}]`).join(";")
  + `;${tracks.map((_, n) => `[t${n}]`).join("")}amix=inputs=${tracks.length}:normalize=0,apad[a]`;
execFileSync("ffmpeg", ["-v", "error", "-y", ...tracks.flatMap(({ file }) => ["-i", file]), "-filter_complex", mix, "-map", "[a]", "-t", String(total), "voice.wav"], { cwd: out, stdio: "inherit" });
execFileSync("ffmpeg", ["-v", "error", "-y", "-ss", String(cut), "-i", film, "-i", "voice.wav", "-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "128k",
  "-t", String(total), "-vf", `tpad=stop_mode=clone:stop_duration=2,pad=${WIDTH}:${HEIGHT + BAND}:0:0:black,ass=captions.ass`,
  "-r", "25", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "demo.mp4"], { cwd: out, stdio: "inherit" });
console.log(execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration,size", "-of", "default=nw=1", join(out, "demo.mp4")]).toString().trim());
