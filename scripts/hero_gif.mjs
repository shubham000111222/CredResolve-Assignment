/**
 * Records the hero GIF: the chat UI, driven for real, captured frame by frame.
 *
 * `scripts/screenshots.py` starts the app and then calls this. Frames come from Chrome DevTools
 * Protocol screencast (no ffmpeg, no screen recorder): every visual change emits a PNG plus a
 * timestamp, and the Python side rebuilds the animation with those real timings. That is why the
 * typing looks fast and the thinking looks slow — because it was.
 */

import fs from "node:fs";
import path from "node:path";

import chromium from "@sparticuz/chromium";
import puppeteer from "puppeteer-core";

const config = JSON.parse(process.argv[2]);
const { url, outDir, framesJson } = config;

fs.rmSync(outDir, { recursive: true, force: true });
fs.mkdirSync(outDir, { recursive: true });

const log = (...args) => console.log("[gif]", ...args);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function main() {
  const executablePath = await chromium.executablePath();
  const browser = await puppeteer.launch({
    args: [...chromium.args, "--no-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none"],
    executablePath,
    headless: true,
  });

  const frames = [];
  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 1200, height: 800, deviceScaleFactor: 1 });
    await page.goto(url, { waitUntil: "networkidle2", timeout: 45000 });
    await page.waitForSelector("#lead-list .lead", { timeout: 20000 });
    await sleep(600);

    const client = await page.createCDPSession();
    let index = 0;
    client.on("Page.screencastFrame", async (event) => {
      const name = `f${String(index++).padStart(5, "0")}.png`;
      fs.writeFileSync(path.join(outDir, name), Buffer.from(event.data, "base64"));
      frames.push({ name, at: Date.now() });
      try {
        await client.send("Page.screencastFrameAck", { sessionId: event.sessionId });
      } catch {
        /* the session closes at the end; a late frame is not an error */
      }
    });
    await client.send("Page.startScreencast", {
      format: "png",
      everyNthFrame: 1,
      maxWidth: 1200,
      maxHeight: 800,
    });

    const clickSuggestion = async (text) => {
      const handle = await page.evaluateHandle((wanted) => {
        const chips = Array.from(document.querySelectorAll(".suggestions button, .chip, button"));
        return chips.find((node) => (node.textContent || "").trim().toLowerCase().includes(wanted));
      }, text.toLowerCase());
      const element = handle.asElement();
      if (!element) throw new Error(`suggestion "${text}" not found`);
      const box = await element.boundingBox();
      if (box) {
        // Move the pointer there first so the hover state is part of the recording.
        await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 12 });
        await sleep(280);
      }
      // The chips only fill the composer, so the recording shows the text land and then send.
      await element.click();
      await sleep(650);
      await page.keyboard.press("Enter");
    };

    // Turn 1 — the primary conversion.
    await clickSuggestion("test ride tomorrow");
    await page.waitForFunction(() => document.querySelectorAll("#messages .bubble").length >= 2, {
      timeout: 45000,
    });
    await sleep(2200);

    // Turn 2 — the refusal, which is the compliance story in four seconds.
    await clickSuggestion("10% discount");
    await page.waitForFunction(() => document.querySelectorAll("#messages .bubble").length >= 4, {
      timeout: 45000,
    });
    await sleep(2600);

    try {
      await client.send("Page.stopScreencast");
    } catch {
      /* already closed */
    }
    log(`captured ${frames.length} frames`);
  } finally {
    await browser.close();
  }

  fs.writeFileSync(framesJson, JSON.stringify({ frames }, null, 0));
}

main().catch((error) => {
  console.error("[gif] FAILED", error.message);
  process.exit(1);
});
