// What the product does in each "screen" scene. Scene ids are those of public/video.json.
// Actions wait for the voice: at(seconds) holds until that second of the scene. Run against a fresh database in demo mode.
const row = (page, id) => page.locator("#queue button", { hasText: new RegExp(`${id}\\b`) });
const open = async (page, id, wait) => {
  await row(page, id).scrollIntoViewIfNeeded();
  await row(page, id).hover();
  await wait(500);
  await row(page, id).click();
  await page.locator("#message .bubble").waitFor();
};
const press = async (page, name, wait) => {
  const target = page.getByRole("button", { name, exact: true }).first();
  await target.hover();
  await wait(600);
  await target.click();
};
const clock = (wait) => {
  const begin = Date.now();
  return (seconds) => wait(Math.max(0, seconds * 1000 - (Date.now() - begin)));
};

export default {
  width: 1440,
  locale: "he-IL",
  setup: async ({ page, wait, url }) => {
    const { mode } = await (await fetch(new URL("/health", url))).json();
    if (mode !== "replay") throw new Error("the app is not in demo mode, and these scenes approve an order");
    await page.locator("#login-name option").nth(1).waitFor({ state: "attached" });
    await page.selectOption("#login-name", { index: 1 });
    await page.locator("#login-password").fill("zmiron-demo");
    await page.getByRole("button", { name: "כניסה" }).click();
    await page.locator("#queue button").first().waitFor();
    // every draft must be ready, or a scene shows an empty order while the voice describes it
    await page.waitForFunction(() => !document.querySelector("#queue").innerText.includes("ממתינה"), null, { timeout: 120000 });
    await wait(1000);
  },
  ready: async ({ page, wait }) => {
    await page.locator("#queue button").first().waitFor();
    await wait(600);
  },
  // `cue` gives the second (in the scene) when words of the narration are spoken
  scenes: {
    2: async ({ page, wait, cue }) => {
      const at = clock(wait);
      await open(page, "m45", wait);
      await page.getByRole("button", { name: "אישור והעברה ל-Priority", exact: true }).waitFor({ timeout: 1500 });
      await at(cue("ומאשרת") - 0.6);
      await press(page, "אישור והעברה ל-Priority", wait);
    },
    4: async ({ page, wait, cue }) => {
      const at = clock(wait);
      await open(page, "m02", wait);
      await at(cue("והמוקדנית מחליטה") - 0.6);
      await press(page, "בדקתי, זה נכון", wait);
    },
    5: async ({ page, wait, cue }) => {
      const at = clock(wait);
      await open(page, "m03", wait);
      await at(cue("בוחרת גבינה") - 0.6);
      await press(page, "גבינה בולגרית 5% דלי", wait);
    },
    6: async ({ page, wait, cue }) => {
      const at = clock(wait);
      await open(page, "m32", wait);
      await at(cue("וגם הקלטה") - 0.5);
      await open(page, "r03", wait);
    },
    7: async ({ page, wait, cue }) => {
      const at = clock(wait);
      await open(page, "m07", wait);
      await at(cue("הוקלד ידנית") - 0.6);
      await press(page, "הוקלד ידנית", wait);
      await at(cue("ומאשרת") - 0.4);
      await press(page, "כן, הקלדתי", wait);
    },
    8: async ({ page, wait, cue }) => {
      const at = clock(wait);
      await open(page, "m25", wait);
      await at(cue("ולוחצת") - 0.6);
      await press(page, "טופל", wait);
      await wait(700);
      await press(page, "כן, סיימתי", wait);
      await at(cue("שתי ההודעות") - 0.5);
      await press(page, "טופלו", wait);
      await at(cue("מחזירים אותה") - 0.4);
      await press(page, "להחזיר לרשימה", wait);
    },
  },
};
