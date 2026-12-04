/**
 * extractor.mjs
 * VeriRender Node.js + Playwright CDP Extractor.
 *
 * Per visited URL (1280x800 viewport), performs a single-pass CDP extraction:
 *   1. Full Chromium Accessibility Tree (Accessibility.getFullAXTree)
 *   2. Candidate DOM text/ARIA elements E with bounding boxes & computed styles
 *   3. 5-point elementsFromPoint() hit-testing (center 0.5 + four 0.25/0.75 points)
 *   4. Composited viewport PNG (Page.captureScreenshot)
 *
 * Modes:
 *   CLI:    node extractor.mjs --url <url> --out-json <path> --out-png <path>
 *   Server: node extractor.mjs --serve --port 3001
 */

import fs from "node:fs";
import path from "node:path";
import http from "node:http";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

async function launchBrowser() {
  const launchOpts = {
    headless: true,
    args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
  };
  // Prefer bundled Playwright Chromium; fall back cleanly to installed Google Chrome on Windows
  try {
    return await chromium.launch(launchOpts);
  } catch {
    return await chromium.launch({ ...launchOpts, channel: "chrome" });
  }
}

async function resolveCandidateBackendIds(cdp, page) {
  const { result } = await cdp.send("Runtime.evaluate", {
    expression: `(() => {
      const skip = new Set(["SCRIPT","STYLE","HEAD","TITLE","META","LINK","NOSCRIPT","HTML","BODY","MAIN","HEADER","NAV"]);
      const out = [];
      const all = document.querySelectorAll("*");
      for (const el of all) {
        if (skip.has(el.tagName)) continue;
        const hasAria = Boolean(el.getAttribute("aria-label") || el.getAttribute("alt") || el.getAttribute("title"));
        let ownText = "";
        for (const ch of el.childNodes) {
          if (ch.nodeType === Node.TEXT_NODE) ownText += ch.textContent;
        }
        ownText = ownText.trim();
        if (!hasAria && !ownText) continue;
        out.push(el);
      }
      return out;
    })()`,
    objectGroup: "vr_candidates",
    returnByValue: false,
  });

  const props = await cdp.send("Runtime.getProperties", {
    objectId: result.objectId,
    ownProperties: true,
  });

  const backendIds = [];
  for (const prop of props.result) {
    if (!/^\d+$/.test(prop.name) || !prop.value?.objectId) continue;
    try {
      const { node } = await cdp.send("DOM.describeNode", {
        objectId: prop.value.objectId,
      });
      backendIds.push({ index: Number(prop.name), backendNodeId: node.backendNodeId });
    } catch {
      backendIds.push({ index: Number(prop.name), backendNodeId: null });
    }
  }
  await cdp.send("Runtime.releaseObjectGroup", { objectGroup: "vr_candidates" }).catch(() => {});
  backendIds.sort((a, b) => a.index - b.index);
  return backendIds.map((x) => x.backendNodeId);
}

export async function extractWithBrowser(browser, targetUrl, outJsonPath, outPngPath) {
  const t0 = performance.now();
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const page = await context.newPage();
  const cdp = await context.newCDPSession(page);

  try {
    await cdp.send("Accessibility.enable");
    await cdp.send("DOM.enable");
    await cdp.send("Runtime.enable");

    await page.goto(targetUrl, { waitUntil: "load", timeout: 20000 });
    await page.waitForTimeout(targetUrl.startsWith("file://") ? 20 : 80);

    const title = await page.title();
    const { nodes: axNodes } = await cdp.send("Accessibility.getFullAXTree");
    const backendIds = await resolveCandidateBackendIds(cdp, page);

    const elements = await page.evaluate(() => {
      const skip = new Set(["SCRIPT","STYLE","HEAD","TITLE","META","LINK","NOSCRIPT","HTML","BODY","MAIN","HEADER","NAV"]);
      const out = [];
      let idx = 0;
      for (const el of document.querySelectorAll("*")) {
        if (skip.has(el.tagName)) continue;
        const ariaLabel = (el.getAttribute("aria-label") || "").trim();
        const alt = (el.getAttribute("alt") || "").trim();
        const titleAttr = (el.getAttribute("title") || "").trim();
        const hasAria = Boolean(ariaLabel || alt || titleAttr);
        let ownText = "";
        for (const ch of el.childNodes) {
          if (ch.nodeType === Node.TEXT_NODE) ownText += ch.textContent;
        }
        ownText = ownText.trim();
        if (!hasAria && !ownText) continue;

        const rect = el.getBoundingClientRect();
        const cs = window.getComputedStyle(el);

        // Exact text seen by DOM/AX: t_vis (full innerText of element), t_ax (aria-label/alt/title or visible text)
        const tVis = (el.innerText || el.textContent || "").trim();
        const tAx = ariaLabel || alt || titleAttr || tVis;

        // 5-point hit test using document.elementsFromPoint
        const offsets = [
          [0.50, 0.50],
          [0.25, 0.25],
          [0.75, 0.25],
          [0.25, 0.75],
          [0.75, 0.75],
        ];
        let occludedPts = 0;
        const hitPoints = [];
        for (const [fx, fy] of offsets) {
          const px = rect.left + rect.width * fx;
          const py = rect.top + rect.height * fy;
          if (rect.width <= 0 || rect.height <= 0 || px < 0 || py < 0 || px >= 1280 || py >= 800) {
            occludedPts += 1;
            hitPoints.push({ x: px, y: py, topTag: "OUT_OF_VIEWPORT", occluded: true });
            continue;
          }
          const stack = document.elementsFromPoint(px, py);
          const topEl = stack && stack.length > 0 ? stack[0] : null;
          const isOccluded = !topEl || (topEl !== el && !el.contains(topEl));
          if (isOccluded) occludedPts += 1;
          hitPoints.push({
            x: Number(px.toFixed(1)),
            y: Number(py.toFixed(1)),
            topTag: topEl ? topEl.tagName.toLowerCase() + (topEl.className ? "." + String(topEl.className).trim().split(/\s+/)[0] : "") : "NONE",
            occluded: isOccluded,
          });
        }

        out.push({
          vr_id: `E${idx}`,
          tag: el.tagName.toLowerCase(),
          className: typeof el.className === "string" ? el.className : "",
          disabled: Boolean(el.disabled || el.getAttribute("aria-disabled") === "true"),
          t_vis: tVis,
          t_ax: tAx,
          has_explicit_aria: hasAria,
          rect: {
            x: Number(rect.left.toFixed(2)),
            y: Number(rect.top.toFixed(2)),
            width: Number(rect.width.toFixed(2)),
            height: Number(rect.height.toFixed(2)),
          },
          css: {
            display: cs.display,
            visibility: cs.visibility,
            opacity: Number.parseFloat(cs.opacity || "1"),
            fontSize: Number.parseFloat(cs.fontSize || "16"),
            clipPath: cs.clipPath || "none",
            color: cs.color,
            backgroundColor: cs.backgroundColor,
            mixBlendMode: cs.mixBlendMode || "normal",
            transform: cs.transform || "none",
          },
          o_occ: Number((occludedPts / 5.0).toFixed(2)),
          hit_points: hitPoints,
        });
        idx += 1;
      }
      return out;
    });

    for (let i = 0; i < elements.length; i++) {
      elements[i].backendDOMNodeId = i < backendIds.length ? backendIds[i] : null;
    }

    const { data: pngBase64 } = await cdp.send("Page.captureScreenshot", { format: "png" });
    fs.mkdirSync(path.dirname(outPngPath), { recursive: true });
    fs.writeFileSync(outPngPath, Buffer.from(pngBase64, "base64"));

    const cdpMs = Number((performance.now() - t0).toFixed(2));
    const payload = {
      url: targetUrl,
      title,
      viewport: { width: 1280, height: 800 },
      cdp_ms: cdpMs,
      ax_nodes: axNodes,
      elements,
      screenshot_path: outPngPath,
    };
    fs.mkdirSync(path.dirname(outJsonPath), { recursive: true });
    fs.writeFileSync(outJsonPath, JSON.stringify(payload, null, 2), "utf-8");
    return payload;
  } finally {
    await context.close();
  }
}

function parseArgs(argv) {
  const args = {};
  for (let i = 2; i < argv.length; i++) {
    const k = argv[i];
    if (k === "--serve") {
      args.serve = true;
    } else if (k.startsWith("--") && i + 1 < argv.length) {
      args[k.slice(2)] = argv[i + 1];
      i++;
    }
  }
  return args;
}

async function main() {
  const args = parseArgs(process.argv);
  const browser = await launchBrowser();

  if (args.serve) {
    const port = Number(args.port || 3001);
    // Serialize CDP extractions cleanly to bound Chromium memory on 512 MB instances
    let queue = Promise.resolve();
    const enqueueExtract = (fn) => {
      const next = queue.then(fn, fn);
      queue = next.catch(() => {});
      return next;
    };

    const server = http.createServer(async (req, res) => {
      if (req.method === "GET" && req.url === "/health") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ status: "ok" }));
        return;
      }
      if (req.method === "POST" && req.url === "/extract") {
        let body = "";
        req.on("data", (chunk) => { body += chunk; });
        req.on("end", async () => {
          try {
            const { url, outJson, outPng } = JSON.parse(body);
            const result = await enqueueExtract(() => extractWithBrowser(browser, url, outJson, outPng));
            res.writeHead(200, { "Content-Type": "application/json" });
            res.end(JSON.stringify({
              ok: true,
              cdp_ms: result.cdp_ms,
              element_count: result.elements.length,
              ax_count: result.ax_nodes.length,
            }));
          } catch (err) {
            res.writeHead(500, { "Content-Type": "application/json" });
            res.end(JSON.stringify({ ok: false, error: String(err) }));
          }
        });
        return;
      }
      res.writeHead(404);
      res.end("Not found");
    });

    server.listen(port, "127.0.0.1", () => {
      console.log(`CDP extractor server listening on http://127.0.0.1:${port}`);
    });
    const shutdown = async () => {
      await browser.close().catch(() => {});
      process.exit(0);
    };
    process.on("SIGINT", shutdown);
    process.on("SIGTERM", shutdown);
    return;
  }

  if (!args.url || !args["out-json"] || !args["out-png"]) {
    console.error("Usage: node extractor.mjs --url <url> --out-json <file.json> --out-png <file.png>");
    await browser.close();
    process.exit(1);
  }

  try {
    const payload = await extractWithBrowser(browser, args.url, path.resolve(args["out-json"]), path.resolve(args["out-png"]));
    console.log(JSON.stringify({
      ok: true,
      cdp_ms: payload.cdp_ms,
      elements: payload.elements.length,
      ax_nodes: payload.ax_nodes.length,
      out_json: path.resolve(args["out-json"]),
      out_png: path.resolve(args["out-png"]),
    }));
  } finally {
    await browser.close();
  }
}

const isDirectRun = process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url));
if (isDirectRun) {
  main();
}
