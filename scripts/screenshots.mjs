/**
 * Drives a real Chromium against the running app and writes PNGs.
 *
 * Called by `scripts/screenshots.py`, which starts the server, the dashboard, and passes the
 * config as argv[2]. Two things this deliberately does not do: fake a UI state (every bubble in
 * these images comes from a real HTTP turn against the real agent) and hide the environment
 * (the mode badge in the sidebar is whatever the app reports).
 */

import fs from "node:fs";
import path from "node:path";

import chromium from "@sparticuz/chromium";
import puppeteer from "puppeteer-core";

const config = JSON.parse(process.argv[2]);
const { chatUrl, dndUrl, inboxUrl, dashboardUrl, outDir, adminToken } = config;

fs.mkdirSync(outDir, { recursive: true });

const log = (...args) => console.log("[shots]", ...args);

async function settle(page, ms = 400) {
  await page.evaluate(() => document.fonts && document.fonts.ready);
  await new Promise((resolve) => setTimeout(resolve, ms));
}

async function shoot(page, name, options = {}) {
  const target = path.join(outDir, name);
  await page.screenshot({ path: target, ...options });
  log("wrote", name);
}

async function sendMessage(page, text) {
  await page.waitForSelector("#input", { visible: true });
  await page.click("#input");
  await page.type("#input", text, { delay: 8 });
  const bubblesBefore = await page.$$eval("#messages .bubble", (nodes) => nodes.length);
  await page.keyboard.press("Enter");
  await page.waitForFunction(
    (count) => document.querySelectorAll("#messages .bubble").length >= count + 2,
    { timeout: 45000 },
    bubblesBefore,
  );
  // the reply streams in; give the trace panel a moment to fill as well
  await page.waitForFunction(
    () => {
      const body = document.querySelector("#trace-body");
      return body && body.textContent.trim().length > 40;
    },
    { timeout: 45000 },
  );
}

async function main() {
  const executablePath = await chromium.executablePath();
  const browser = await puppeteer.launch({
    args: [...chromium.args, "--no-sandbox", "--disable-dev-shm-usage", "--font-render-hinting=none"],
    executablePath,
    headless: true,
  });

  try {
    const page = await browser.newPage();
    await page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 2 });

    log("chat", chatUrl);
    await page.goto(chatUrl, { waitUntil: "networkidle2", timeout: 45000 });
    await page.waitForSelector("#lead-list .lead", { timeout: 20000 });
    await settle(page, 600);

    // Turn 1: a product question, so the trace panel shows retrieval and a catalogue tool call.
    await sendMessage(
      page,
      "Hi, I'm comparing the 450X and the Rizta. What does the 450X cost, and what range do owners actually get?",
    );
    await settle(page, 900);
    await shoot(page, "console-product-qa.png");

    // Turn 2: qualification + a test-ride request, so the booking tool and the guardrail show up.
    await sendMessage(
      page,
      "Bengaluru. I can do a test ride this Saturday morning. My number is 98765 43210.",
    );
    await settle(page, 900);
    await shoot(page, "console-booking.png");

    // Turn 3: the refusal. Discount and hold requests are the compliance story.
    await sendMessage(
      page,
      "Before I decide — can you give me a 10% discount and hold one for me until Monday?",
    );
    await settle(page, 900);
    await shoot(page, "console-discount-refusal.png");

    // The compliance story on its own: a customer who opted out gets no second message.
    if (dndUrl) {
      await page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 2 });
      await page.goto(dndUrl, { waitUntil: "networkidle2", timeout: 45000 });
      await page.waitForSelector("#lead-list .lead", { timeout: 20000 });
      await settle(page, 500);
      await page.click("#input");
      await page.type("#input", "Actually, what would the EMI be on the Rizta?", { delay: 8 });
      await page.keyboard.press("Enter");
      await settle(page, 1500);
      await shoot(page, "console-dnd-block.png");
    }

    log("inbox", inboxUrl);
    await page.setViewport({ width: 1280, height: 900, deviceScaleFactor: 2 });
    await page.goto(inboxUrl, { waitUntil: "networkidle2", timeout: 30000 });
    await settle(page, 600);
    await shoot(page, "simulated-inbox.png");

    log("dashboard", dashboardUrl);
    await page.setViewport({ width: 1440, height: 1000, deviceScaleFactor: 2 });
    await page.goto(dashboardUrl, { waitUntil: "networkidle2", timeout: 60000 });
    await page.mouse.move(2, 2);
    await page.waitForFunction(
      () => !document.querySelector('[data-testid="stStatusWidget"]'),
      { timeout: 60000 },
    );
    await settle(page, 4000);
    // Streamlit keeps its own scroll container; reset it so the header is not clipped.
    await page.evaluate(() => {
      for (const node of document.querySelectorAll("section.main, [data-testid=\"stAppViewContainer\"]")) {
        node.scrollTop = 0;
      }
      window.scrollTo(0, 0);
    });
    await settle(page, 800);
    await shoot(page, "dashboard.png");

    fs.writeFileSync(
      path.join(outDir, "manifest.json"),
      JSON.stringify({ token: Boolean(adminToken), shots: fs.readdirSync(outDir) }, null, 2),
    );
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error("[shots] FAILED", error.message);
  process.exit(1);
});
