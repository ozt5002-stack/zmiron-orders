// Records the demo from the running product, following demo/script.md: same scenes, same times.
// Usage, with the app already running in demo mode on a fresh database:
//   node demo/record.mjs http://127.0.0.1:8000 demo/out
// Needs Playwright with Chromium, and ffmpeg. Options: --without 6 leaves scene 6 out; --only 3,4 records a part.
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const { chromium } = createRequire(process.env.PLAYWRIGHT_FROM || import.meta.url)("playwright");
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
    await wait(29000);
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
    await wait(9000);
    await open("m35");
  },
  6: async () => {
    await open("r01");
    await wait(4000);
    await page.evaluate(() => document.querySelector("#message audio").play());
    sound = { file: fileURLToPath(new URL("../data/recordings/r01.ogg", import.meta.url)), at: (Date.now() - begin) / 1000 - lead };
  },
  7: async () => {
    await open("m43");
    await wait(6000);
    await click(draft().locator("article, li, .line").getByRole("button", { name: /אורז/ }), 3500);
    await click(page.getByRole("button", { name: "לזכור" }), 3000);
  },
  8: async () => {
    await open("m04");
    await wait(3000);
    await click(button("אישור והעברה ל-Priority"), 7000);
    await open("m25");
  },
  9: () => card("102 מתוך 103 מוצרים נכונים", "0 טעויות שקטות ב-145 שורות", "נבדק על 58 הודעות שכתבנו בעצמנו"),
  10: () => card("ארבעה שלבים, 90 יום", "מ-10 הזמנות שגויות ביום ל-5", "הקמה 85,000 ₪ · עד 9,000 ₪ בחודש · לפני מע\"מ", "הצעד הבא: 20 הודעות אמיתיות, בלי שמות וטלפונים"),
};

// ---- captions: the narration in short pieces, each for as long as its share of the words
const stamp = (t) => `${Math.floor(t / 3600)}:${String(Math.floor(t / 60) % 60).padStart(2, "0")}:${(t % 60).toFixed(2).padStart(5, "0")}`;
function pieces(text) {
  const found = [];
  for (const sentence of text.match(/[^.?!]+[.?!]*/g)) {
    let line = "";
    for (const word of sentence.trim().split(/\s+/)) {
      if (line && `${line} ${word}`.length > 70) { found.push(line); line = ""; }
      line = `${line} ${word}`.trim();
    }
    if (line) found.push(line);
  }
  return found;
}
function captions(starts) {
  const rows = script.flatMap(({ text, length }, n) => {
    const parts = pieces(text), all = parts.join("").length;
    let at = starts[n];
    return parts.map((part) => {
      const from = at;
      at += (length - 0.5) * part.length / all;
      return `Dialogue: 0,${stamp(from)},${stamp(at)},Main,,0,0,0,,\u202B${part}\u202C`;
    });
  });
  return `[Script Info]\nPlayResX: ${WIDTH}\nPlayResY: ${HEIGHT + BAND}\nWrapStyle: 0\n\n[V4+ Styles]\n`
    + "Format: Name, Fontname, Fontsize, PrimaryColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
    + "Style: Main,Arial,30,&H00FFFFFF,&H00000000,0,1,0,0,2,40,40,22,177\n\n[Events]\n"
    + "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + rows.join("\n") + "\n";
}

const { mode } = await (await fetch(new URL("/health", url))).json();
if (mode !== "replay") throw new Error("the app is not in demo mode, and this script approves an order");
mkdirSync(out, { recursive: true });
for (const name of readdirSync(out)) if (/^(scene-\d+\.png|page@.*\.webm|captions\.ass|demo\.mp4)$/.test(name)) rmSync(join(out, name)); // only its own earlier files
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
const starts = [];
let planned = 0;
for (const { id, length } of script) {
  starts.push(planned);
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

writeFileSync(join(out, "captions.ass"), captions(starts));
const film = readdirSync(out).find((name) => name.endsWith(".webm"));
execFileSync("ffmpeg", ["-v", "error", "-y", "-ss", String(lead), "-i", film,
  ...(sound ? ["-i", sound.file, "-filter_complex", `[1:a]adelay=${Math.round(sound.at * 1000)}:all=1,apad[a]`, "-map", "0:v", "-map", "[a]", "-c:a", "aac"] : []),
  "-t", String(planned), "-vf", `pad=${WIDTH}:${HEIGHT + BAND}:0:0:black,ass=captions.ass`,
  "-r", "25", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "demo.mp4"], { cwd: out, stdio: "inherit" });
console.log(execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration,size", "-of", "default=nw=1", join(out, "demo.mp4")]).toString().trim());
