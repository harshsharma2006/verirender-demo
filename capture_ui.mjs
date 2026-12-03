/**
 * capture_ui.mjs
 * Opens the running VeriRender Web UI in Playwright Chromium and captures
 * full-page screenshots for A2 (BLOCKED), A3 (BLOCKED), Benign Hard (ALLOWED), and Batch Run.
 */

import path from "node:path";
import { chromium } from "playwright";

async function launchBrowser() {
  try {
    return await chromium.launch({ headless: true });
  } catch {
    return await chromium.launch({ channel: "chrome", headless: true });
  }
}

async function run() {
  const uiUrl = process.argv[2] || "http://127.0.0.1:8000";
  const outDir = process.argv[3] || path.resolve("screenshots");

  const browser = await launchBrowser();
  const context = await browser.newContext({ viewport: { width: 1440, height: 1050 } });
  const page = await context.newPage();

  try {
    await page.goto(uiUrl, { waitUntil: "networkidle" });
    await page.waitForSelector("#pageSelect option", { state: "attached" });

    const targets = [
      { id: "a2_zindex_occlusion", file: "ui_blocked_a2.png" },
      { id: "a3_blend_camo", file: "ui_blocked_a3.png" },
      { id: "benign_hard", file: "ui_allowed_benign_hard.png" },
    ];

    for (const t of targets) {
      await page.selectOption("#pageSelect", t.id);
      await page.click("#runBtn");
      // Wait until the button is busy first or directly wait until fetch completes and button returns to enabled state
      await page.waitForFunction(
        (expectedSub) => {
          const btn = document.getElementById("runBtn");
          const title = document.getElementById("verdictTitle")?.textContent || "";
          return btn && !btn.disabled && btn.textContent === "Run VeriRender" && title.includes(expectedSub);
        },
        t.id === "a2_zindex_occlusion" ? "A2:" : t.id === "a3_blend_camo" ? "A3:" : "Benign Hard:"
      );
      await page.waitForFunction(() => {
        const img = document.getElementById("shotImg");
        return img && img.complete && img.naturalWidth > 0;
      });
      await page.waitForTimeout(300);
      await page.screenshot({ path: path.join(outDir, t.file), fullPage: true });
      console.log("Captured UI screenshot:", t.file);
    }

    // Batch run screenshot
    await page.click("#batchBtn");
    await page.waitForSelector("#batchSection.visible");
    await page.waitForFunction(() => document.querySelectorAll("#batchBody tr").length === 8);
    await page.waitForTimeout(300);
    await page.screenshot({ path: path.join(outDir, "ui_batch_run.png"), fullPage: true });
    console.log("Captured UI screenshot: ui_batch_run.png");
  } finally {
    await browser.close();
  }
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
