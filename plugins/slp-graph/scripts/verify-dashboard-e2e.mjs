#!/usr/bin/env node
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { chromium } from 'playwright-core';
import { openDatabase } from '../server/db.mjs';
import {
  createAssignment,
  createTask,
  recordObservation,
  submitHandback,
} from '../server/desk.mjs';
import { upsertNode } from '../server/graph.mjs';
import { registerMediaArtifact } from '../server/media.mjs';
import { startWebServer } from '../server/web.mjs';

function parseArgs(argv) {
  const args = {
    outDir: path.resolve('./review-e2e-artifacts'),
    channel: 'auto',
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--out-dir' && argv[i + 1]) {
      args.outDir = path.resolve(argv[++i]);
    } else if (a.startsWith('--out-dir=')) {
      args.outDir = path.resolve(a.slice('--out-dir='.length));
    } else if (a === '--channel' && argv[i + 1]) {
      args.channel = argv[++i];
    } else if (a.startsWith('--channel=')) {
      args.channel = a.slice('--channel='.length);
    }
  }
  return args;
}

async function launchBrowser(channelPref) {
  const pref = String(channelPref || 'auto').toLowerCase();
  const candidates =
    pref === 'chrome' ? ['chrome'] : pref === 'msedge' ? ['msedge'] : ['chrome', 'msedge'];
  let lastErr = null;
  for (const ch of candidates) {
    try {
      const browser = await chromium.launch({ headless: true, channel: ch });
      return { browser, channel: ch };
    } catch (err) {
      lastErr = err;
    }
  }
  throw new Error(
    `Unable to launch local browser (${candidates.join(', ')}): ${lastErr instanceof Error ? lastErr.message : String(lastErr)}`
  );
}

function createSampleFixtureServer() {
  const html = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Anniversary Remind Fixture</title>
  <style>
    body { margin: 0; font-family: system-ui, sans-serif; background: #fafafa; color: #18181b; display: flex; flex-direction: column; height: 100vh; }
    header { padding: 14px 20px; border-bottom: 1px solid #e4e4e7; display: flex; justify-content: space-between; align-items: center; }
    .badge { font-family: ui-monospace, monospace; font-size: 12px; padding: 2px 8px; border-radius: 999px; background: #dcfce7; color: #15803d; }
    main { padding: 24px 20px; flex: 1; display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
    .panel { border: 1px solid #e4e4e7; border-radius: 8px; background: #fff; padding: 16px; }
    .row { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid #f4f4f5; font-size: 13px; }
    .row:last-child { border-bottom: 0; }
    canvas { width: 100%; height: 180px; border: 1px solid #e4e4e7; border-radius: 6px; display: block; background: #0c0d10; }
  </style>
</head>
<body>
  <header>
    <strong>anniversary_remind · Kanban &amp; Digest Preview</strong>
    <span class="badge" id="frame-badge">Frame 0</span>
  </header>
  <main>
    <section class="panel">
      <h3 style="margin:0 0 10px;font-size:14px;">Upcoming Anniversaries</h3>
      <div class="row"><span>Ada Lovelace</span><span>10 yr · 2026-12-31</span></div>
      <div class="row"><span>Grace Hopper</span><span>5 yr · 2027-01-02</span></div>
      <div class="row"><span>Linus Torvalds</span><span>15 yr · 2027-01-05</span></div>
      <div class="row"><span>Margaret Hamilton</span><span>3 yr · 2027-01-09</span></div>
    </section>
    <section class="panel">
      <h3 style="margin:0 0 10px;font-size:14px;">Live Digest Dispatch Timeline</h3>
      <canvas id="stage" width="520" height="180"></canvas>
    </section>
  </main>
  <script>
    const canvas = document.getElementById('stage');
    const ctx = canvas.getContext('2d');
    const badge = document.getElementById('frame-badge');
    let frame = 0;
    function draw() {
      frame++;
      badge.textContent = 'Frame ' + frame;
      ctx.fillStyle = '#0c0d10';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      for (let i = 0; i < 6; i++) {
        const y = 18 + i * 26;
        const w = 120 + Math.round((Math.sin(frame * 0.14 + i * 0.8) + 1) * 165);
        ctx.fillStyle = i % 2 === 0 ? '#4ade80' : '#60a5fa';
        ctx.fillRect(24, y, w, 14);
        ctx.fillStyle = '#a1a1aa';
        ctx.font = '11px ui-monospace, monospace';
        ctx.fillText('AC-0' + ((i % 4) + 1), w + 34, y + 11);
      }
      requestAnimationFrame(draw);
    }
    requestAnimationFrame(draw);
  </script>
</body>
</html>`;

  const server = http.createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end(html);
  });

  return new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const addr = server.address();
      resolve({
        url: `http://127.0.0.1:${addr.port}/`,
        close: () => new Promise((r) => server.close(() => r())),
      });
    });
  });
}

async function generateSampleMedia(browser, sampleDir) {
  fs.mkdirSync(sampleDir, { recursive: true });
  const fixture = await createSampleFixtureServer();
  const vidTmp = path.join(sampleDir, 'vid-tmp');
  fs.mkdirSync(vidTmp, { recursive: true });

  const png1 = path.join(sampleDir, 'ac01-kanban.png');
  const png2 = path.join(sampleDir, 'ac01-timeline.png');
  const png3 = path.join(sampleDir, 'ac02-digest.png');
  const pngTall = path.join(sampleDir, 'ac01-tall-fullpage.png');
  const webmPath = path.join(sampleDir, 'ac01-demo.webm');

  const ctx = await browser.newContext({
    viewport: { width: 1280, height: 720 },
    colorScheme: 'light',
    recordVideo: { dir: vidTmp, size: { width: 960, height: 540 } },
  });
  let videoObj = null;
  try {
    const page = await ctx.newPage();
    videoObj = page.video();
    await page.goto(fixture.url, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(700);
    await page.screenshot({ path: png1 });
    await page.waitForTimeout(800);
    await page.screenshot({ path: png2 });
    await page.waitForTimeout(700);
    await page.screenshot({ path: png3 });
    await page.setViewportSize({ width: 1200, height: 2800 });
    await page.waitForTimeout(150);
    await page.screenshot({ path: pngTall });
  } finally {
    await ctx.close();
    await fixture.close();
  }

  const rawWebm = await videoObj.path();
  fs.copyFileSync(rawWebm, webmPath);
  fs.rmSync(vidTmp, { recursive: true, force: true });

  assert.ok(fs.statSync(png1).size > 0, 'Sample PNG 1 must be non-empty');
  assert.ok(fs.statSync(png2).size > 0, 'Sample PNG 2 must be non-empty');
  assert.ok(fs.statSync(pngTall).size > 0, 'Sample tall PNG must be non-empty');
  assert.ok(fs.statSync(webmPath).size > 0, 'Sample WebM must be non-empty');

  return { png1, png2, png3, pngTall, webmPath };
}

async function seedDatabase(dataDir, samples) {
  const { db, dbPath } = openDatabase(dataDir);
  const asgn = createAssignment(db, {
    title: 'anniversary_remind Final Review',
    objective: 'Verify milestone reminder UI, cron digest idempotency, and multi-company ACLs before sign-off.',
    workspace_path: dataDir,
    pattern: 'network',
    constraints: ['Zero inline styles', 'Multi-company record isolation'],
    acceptance_criteria: [
      'AC-01 Kanban preview renders upcoming employee anniversaries with avatars and tenure badge',
      'AC-02 Cron digest handles timezone edge cases without duplicate email dispatch',
      'AC-03 Multi-company record rule isolates milestone visibility across companies',
      'AC-04 Manager opt-out preference hides reminders in daily digest export',
    ],
  });

  const task = createTask(db, {
    assignment_id: asgn.id,
    title: 'Implement digest cron & preview UI',
    disposition: 'engineer',
    outcome: 'All 4 ACs implemented with Stage 1 verification',
    write_scope: ['02_modules/apps/anniversary_remind'],
  });

  submitHandback(db, {
    task_id: task.id,
    status: 'COMPLETED',
    summary: 'Implemented AC-01, AC-02, AC-03, and AC-04. Manual visual review pending for edge cases.',
    claimed_files: ['02_modules/apps/anniversary_remind/models/hr_anniversary.py'],
    claimed_checks: ['AC-02 timezone cron claimed green', 'AC-04 opt-out toggle claimed green'],
  });

  recordObservation(db, {
    assignment_id: asgn.id,
    task_id: task.id,
    command: 'uv run odoo-harness verify anniversary_remind --scoped --ac AC-01',
    exit_code: 0,
    output_excerpt: 'PASS AC-01: Kanban preview assertions passed (12/12 checks).',
    git_head: 'a1b2c3d4e5f67890',
  });

  recordObservation(db, {
    assignment_id: asgn.id,
    task_id: task.id,
    command: 'uv run odoo-harness verify anniversary_remind --scoped --ac AC-03',
    exit_code: 0,
    output_excerpt: 'PASS AC-03: Multi-company rule verified across company_a and company_b.',
    git_head: 'a1b2c3d4e5f67890',
  });

  const m1 = registerMediaArtifact(db, {
    assignment_id: asgn.id,
    task_id: task.id,
    ac_key: 'AC-01',
    file_path: samples.png1,
    caption: 'Kanban preview (light)',
    copy_to_managed: true,
    dataDir,
  });
  const m2 = registerMediaArtifact(db, {
    assignment_id: asgn.id,
    task_id: task.id,
    ac_key: 'AC-01',
    file_path: samples.png2,
    caption: 'Timeline dispatch state',
    copy_to_managed: true,
    dataDir,
  });
  const mTall = registerMediaArtifact(db, {
    assignment_id: asgn.id,
    task_id: task.id,
    ac_key: 'AC-01',
    file_path: samples.pngTall,
    caption: 'Full-page tall capture',
    copy_to_managed: true,
    dataDir,
  });
  const m3 = registerMediaArtifact(db, {
    assignment_id: asgn.id,
    task_id: task.id,
    ac_key: 'AC-02',
    file_path: samples.png3,
    caption: 'Digest cron preview',
    copy_to_managed: true,
    dataDir,
  });
  const mVid = registerMediaArtifact(db, {
    assignment_id: asgn.id,
    task_id: task.id,
    ac_key: 'AC-01',
    file_path: samples.webmPath,
    caption: 'AC-01 interactive session recording',
    copy_to_managed: true,
    dataDir,
  });

  upsertNode(db, {
    assignment_id: asgn.id,
    node_type: 'Artifact',
    canonical_key: 'harness:aadr06',
    label: 'AADR-06 Sign-Off Context',
    payload: {
      unit: 'anniversary_remind',
      task_id: 'T-042',
      commit_sha: 'a1b2c3d4e5f678901234567890abcdef',
      proof_status: 'STAGE1_PASSED',
      ui_probe_mode: 'playwright_local',
      security_changed: true,
      approve_cmd:
        'uv run odoo-harness review decide anniversary_remind --tid T-042 --decision APPROVED --release-approved --sign-key ~/.ssh/id_ed25519',
      reject_cmd:
        'uv run odoo-harness review decide anniversary_remind --tid T-042 --decision REJECTED --feedback "Fix AC-02 TZ edge case" --sign-key ~/.ssh/id_ed25519',
      report_path: '.harness/evidence/latest-anniversary_remind.md',
    },
    author_role: 'lead',
  });

  return { db, dbPath, assignmentId: asgn.id, mediaIds: { m1: m1.id, m2: m2.id, m3: m3.id, mVid: mVid.id } };
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  fs.mkdirSync(args.outDir, { recursive: true });

  const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'slp-fr-e2e-'));
  const dataDir = path.join(tmpRoot, 'data');
  const sampleDir = path.join(tmpRoot, 'samples');
  const e2eVideoTmp = path.join(tmpRoot, 'e2e-video');
  fs.mkdirSync(e2eVideoTmp, { recursive: true });

  let browser = null;
  let db = null;
  let web = null;
  let e2eVideoObj = null;

  const consoleErrors = [];
  const pageErrors = [];
  const httpErrors = [];
  const screenshots = {};

  try {
    const launched = await launchBrowser(args.channel);
    browser = launched.browser;
    const channel = launched.channel;

    const samples = await generateSampleMedia(browser, sampleDir);
    const seeded = await seedDatabase(dataDir, samples);
    db = seeded.db;

    web = await startWebServer(db, {
      preferredPort: 0,
      dataDir,
      enabledModules: ['live-board', 'slp', 'final-review'],
    });

    // Verify HTTP 206 Range request directly on video URL
    const videoUrl = `${web.url}/api/media/${encodeURIComponent(seeded.mediaIds.mVid)}`;
    const rangeResp = await fetch(videoUrl, {
      headers: { Range: 'bytes=0-1023' },
    });
    assert.equal(rangeResp.status, 206, `Expected HTTP 206 Range response on ${videoUrl}, got ${rangeResp.status}`);
    const contentRange = rangeResp.headers.get('content-range') || '';
    assert.match(contentRange, /^bytes 0-\d+\/\d+$/, `Invalid Content-Range header: ${contentRange}`);
    await rangeResp.arrayBuffer();

    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      colorScheme: 'light',
      recordVideo: { dir: e2eVideoTmp, size: { width: 1440, height: 900 } },
    });

    try {
      const page = await context.newPage();
      e2eVideoObj = page.video();

      page.on('console', (msg) => {
        if (msg.type() === 'error') consoleErrors.push(msg.text());
      });
      page.on('pageerror', (err) => {
        pageErrors.push(err instanceof Error ? err.message : String(err));
      });
      page.on('response', (resp) => {
        if (resp.status() >= 400) {
          httpErrors.push(`${resp.status()} ${resp.url()}`);
        }
      });

      const targetUrl = `${web.url}/?assignment_id=${encodeURIComponent(seeded.assignmentId)}&tab=final-review`;
      await page.goto(targetUrl, { waitUntil: 'domcontentloaded', timeout: 30000 });
      await page.waitForSelector('.fr-shell', { timeout: 15000 });
      await page.waitForSelector('.fr-thumb-img', { timeout: 10000 });
      await page.waitForSelector('video.fr-video', { timeout: 10000 });

      // Assert Agentic Dashboard brand & 3 independent menu group labels
      const brandText = await page.locator('.sidebar .brand').innerText();
      assert.ok(brandText.includes('Agentic Dashboard'), `Expected Agentic Dashboard brand, got: ${brandText}`);
      const groupLabels = await page.locator('.sidebar .sb-group-label').allInnerTexts();
      const normGroups = groupLabels.map((s) => s.trim().toUpperCase());
      assert.deepEqual(
        normGroups.slice(0, 3),
        ['LIVE BOARD', 'SLP', 'FINAL REVIEW'],
        `Unexpected sidebar group labels: ${JSON.stringify(groupLabels)}`
      );

      // Assert images loaded (naturalWidth > 0)
      await page.waitForFunction(() => {
        const imgs = Array.from(document.querySelectorAll('img.fr-thumb-img'));
        return imgs.length >= 2 && imgs.every((img) => img.complete && img.naturalWidth > 0);
      }, null, { timeout: 10000 });

      // Assert video frame loaded (readyState >= 2 && videoWidth > 0)
      await page.waitForFunction(() => {
        const vid = document.querySelector('video.fr-video');
        return Boolean(vid && vid.readyState >= 2 && vid.videoWidth > 0);
      }, null, { timeout: 10000 });

      const videoDims = await page.evaluate(() => {
        const vid = document.querySelector('video.fr-video');
        return vid ? { readyState: vid.readyState, videoWidth: vid.videoWidth, videoHeight: vid.videoHeight } : null;
      });

      // 1. Light theme screenshot
      const pLight = path.join(args.outDir, '01-final-review-light.png');
      await page.screenshot({ path: pLight, fullPage: false });
      screenshots.light = pLight;

      // 1b. Project collapse/open persistence across reload
      const wsToggle = page.locator('[data-toggle-ws]').first();
      await wsToggle.waitFor({ state: 'visible', timeout: 5000 });
      assert.equal(await wsToggle.getAttribute('aria-expanded'), 'true');
      const collapseRespPromise = page.waitForResponse(
        (r) => r.url().includes('/api/ui-preferences') && r.request().method() === 'POST',
        { timeout: 10000 }
      );
      await wsToggle.click();
      await collapseRespPromise;
      await page.waitForFunction(() => {
        const btn = document.querySelector('[data-toggle-ws]');
        return btn && btn.getAttribute('aria-expanded') === 'false';
      }, null, { timeout: 5000 });
      await page.reload({ waitUntil: 'domcontentloaded', timeout: 30000 });
      await page.waitForSelector('.fr-shell', { timeout: 15000 });
      assert.equal(
        await page.locator('[data-toggle-ws]').first().getAttribute('aria-expanded'),
        'false',
        'Project collapsed state must persist across reload'
      );
      // Verify brand-new tab (empty window.name) reads collapsed state from SQLite
      const tab2 = await context.newPage();
      try {
        await tab2.goto(targetUrl, { waitUntil: 'domcontentloaded', timeout: 30000 });
        await tab2.waitForSelector('[data-toggle-ws]', { timeout: 15000 });
        assert.equal(
          await tab2.locator('[data-toggle-ws]').first().getAttribute('aria-expanded'),
          'false',
          'Project collapsed state must persist in a new tab via SQLite'
        );
      } finally {
        await tab2.close();
      }
      const expandRespPromise = page.waitForResponse(
        (r) => r.url().includes('/api/ui-preferences') && r.request().method() === 'POST',
        { timeout: 10000 }
      );
      await page.locator('[data-toggle-ws]').first().click();
      await expandRespPromise;
      await page.waitForFunction(() => {
        const btn = document.querySelector('[data-toggle-ws]');
        return btn && btn.getAttribute('aria-expanded') === 'true';
      }, null, { timeout: 5000 });
      await page.reload({ waitUntil: 'domcontentloaded', timeout: 30000 });
      await page.waitForSelector('.fr-shell', { timeout: 15000 });
      assert.equal(
        await page.locator('[data-toggle-ws]').first().getAttribute('aria-expanded'),
        'true',
        'Project expanded state must persist across reload'
      );

      // Verify stale/un-restarted backend fallback (404 /api/ui-preferences & no ui_preferences in snapshot)
      const stalePage = await context.newPage();
      try {
        await stalePage.route('**/api/ui-preferences', async (route) => {
          await route.fulfill({
            status: 404,
            contentType: 'application/json',
            body: JSON.stringify({ error: 'NOT_FOUND' }),
          });
        });
        await stalePage.route('**/api/snapshot**', async (route) => {
          const response = await route.fetch();
          const data = await response.json();
          delete data.ui_preferences;
          await route.fulfill({
            response,
            contentType: 'application/json',
            body: JSON.stringify(data),
          });
        });
        await stalePage.goto(targetUrl, { waitUntil: 'domcontentloaded', timeout: 30000 });
        await stalePage.waitForSelector('[data-toggle-ws]', { timeout: 15000 });
        assert.equal(await stalePage.locator('[data-toggle-ws]').first().getAttribute('aria-expanded'), 'true');
        const staleSaveResp = stalePage.waitForResponse(
          (r) => r.url().includes('/api/ui-preferences') && r.request().method() === 'POST',
          { timeout: 10000 }
        );
        await stalePage.locator('[data-toggle-ws]').first().click();
        await staleSaveResp;
        await stalePage.reload({ waitUntil: 'domcontentloaded', timeout: 30000 });
        await stalePage.waitForSelector('[data-toggle-ws]', { timeout: 15000 });
        assert.equal(
          await stalePage.locator('[data-toggle-ws]').first().getAttribute('aria-expanded'),
          'false',
          'Project collapsed state must survive reload via window.name even when backend returns 404 on /api/ui-preferences'
        );
      } finally {
        await stalePage.close();
      }
      await page.waitForSelector('.fr-thumb-img', { timeout: 10000 });

      // 2. Open Lightbox on tall capture -> verify unlimited scroll, 1:1, Fit -> screenshot -> Escape
      await page.locator('button.fr-thumb', { hasText: 'Full-page tall capture' }).click();
      await page.waitForSelector('#media-lightbox-backdrop', { timeout: 5000 });
      await page.waitForFunction(() => {
        const img = document.querySelector('img.fr-lightbox-img');
        return Boolean(img && img.complete && img.naturalHeight >= 2000);
      }, null, { timeout: 10000 });

      const scrollMetrics = await page.evaluate(() => {
        const frame = document.getElementById('fr-lightbox-frame');
        const img = document.querySelector('img.fr-lightbox-img');
        const frameRect = frame.getBoundingClientRect();
        const imgRect = img.getBoundingClientRect();
        const beforeTop = imgRect.top - frameRect.top;
        frame.scrollTop = frame.scrollHeight;
        return {
          imgHeight: imgRect.height,
          clientHeight: frame.clientHeight,
          scrollHeight: frame.scrollHeight,
          beforeTop,
          scrolledTop: frame.scrollTop,
        };
      });
      assert.ok(
        scrollMetrics.imgHeight > scrollMetrics.clientHeight + 400,
        `Expected tall image to exceed lightbox frame height in Scroll mode: ${JSON.stringify(scrollMetrics)}`
      );
      assert.ok(
        scrollMetrics.scrollHeight > scrollMetrics.clientHeight + 400,
        `Expected unlimited vertical scrollHeight in Scroll mode: ${JSON.stringify(scrollMetrics)}`
      );
      assert.ok(
        scrollMetrics.beforeTop >= -2,
        `Top of tall image must not be clipped by flex centering: ${JSON.stringify(scrollMetrics)}`
      );
      assert.ok(
        scrollMetrics.scrolledTop > 400,
        `Lightbox frame must scroll vertically: ${JSON.stringify(scrollMetrics)}`
      );

      // Reset to top for clear screenshot
      await page.evaluate(() => {
        const frame = document.getElementById('fr-lightbox-frame');
        if (frame) frame.scrollTop = 0;
      });
      const pLightbox = path.join(args.outDir, '02-media-lightbox.png');
      await page.screenshot({ path: pLightbox, fullPage: false });
      screenshots.lightbox = pLightbox;

      // 2b. Wheel zoom IN & OUT anchored to cursor
      const frameBox = await page.locator('#fr-lightbox-frame').boundingBox();
      assert.ok(frameBox, 'Expected #fr-lightbox-frame boundingBox');
      const cx = frameBox.x + frameBox.width / 2;
      const cy = frameBox.y + frameBox.height / 2;
      await page.mouse.move(cx, cy);
      const beforeZoom = await page.evaluate(() => {
        const img = document.querySelector('img.fr-lightbox-img');
        const label = document.getElementById('fr-lightbox-zoom-label');
        return {
          width: img.getBoundingClientRect().width,
          pct: Number.parseInt((label?.textContent || '0').replace('%', ''), 10),
        };
      });
      await page.mouse.wheel(0, -400);
      await page.mouse.wheel(0, -400);
      await page.waitForSelector('img.fr-lightbox-img.is-zoomed', { timeout: 5000 });
      const afterZoomIn = await page.evaluate(() => {
        const img = document.querySelector('img.fr-lightbox-img');
        const label = document.getElementById('fr-lightbox-zoom-label');
        return {
          width: img.getBoundingClientRect().width,
          pct: Number.parseInt((label?.textContent || '0').replace('%', ''), 10),
        };
      });
      assert.ok(
        afterZoomIn.width > beforeZoom.width * 1.3 && afterZoomIn.pct > beforeZoom.pct,
        `Wheel zoom IN failed: before=${JSON.stringify(beforeZoom)} after=${JSON.stringify(afterZoomIn)}`
      );

      await page.mouse.wheel(0, 900);
      await page.mouse.wheel(0, 900);
      const afterZoomOut = await page.evaluate(() => {
        const img = document.querySelector('img.fr-lightbox-img');
        const label = document.getElementById('fr-lightbox-zoom-label');
        return {
          width: img.getBoundingClientRect().width,
          pct: Number.parseInt((label?.textContent || '0').replace('%', ''), 10),
        };
      });
      assert.ok(
        afterZoomOut.width < afterZoomIn.width * 0.6 && afterZoomOut.pct < afterZoomIn.pct,
        `Wheel zoom OUT failed: in=${JSON.stringify(afterZoomIn)} out=${JSON.stringify(afterZoomOut)}`
      );

      // 2c. + / - toolbar buttons
      await page.locator('[data-lightbox-zoom="in"]').click();
      const afterBtnIn = await page.evaluate(() => document.querySelector('img.fr-lightbox-img').getBoundingClientRect().width);
      assert.ok(
        afterBtnIn > afterZoomOut.width,
        `Zoom + button failed: out=${afterZoomOut.width} btnIn=${afterBtnIn}`
      );
      await page.locator('[data-lightbox-zoom="out"]').click();
      const afterBtnOut = await page.evaluate(() => document.querySelector('img.fr-lightbox-img').getBoundingClientRect().width);
      assert.ok(
        afterBtnOut < afterBtnIn,
        `Zoom - button failed: btnIn=${afterBtnIn} btnOut=${afterBtnOut}`
      );

      // 2d. 1:1, Fit, Scroll presets + double-click toggle
      await page.locator('[data-lightbox-mode="actual"]').click();
      await page.waitForSelector('img.fr-lightbox-img.is-zoomed', { timeout: 5000 });
      await page.locator('[data-lightbox-mode="fit"]').click();
      await page.waitForSelector('img.fr-lightbox-img.is-fit', { timeout: 5000 });
      const fitMetrics = await page.evaluate(() => {
        const frame = document.getElementById('fr-lightbox-frame');
        const img = document.querySelector('img.fr-lightbox-img');
        return { imgHeight: img.getBoundingClientRect().height, clientHeight: frame.clientHeight };
      });
      assert.ok(
        fitMetrics.imgHeight <= fitMetrics.clientHeight + 4,
        `Fit mode should fit image height inside frame: ${JSON.stringify(fitMetrics)}`
      );

      // Double-click Fit -> 1:1 (is-zoomed), double-click again -> Fit
      await page.mouse.dblclick(cx, cy);
      await page.waitForSelector('img.fr-lightbox-img.is-zoomed', { timeout: 5000 });
      await page.mouse.dblclick(cx, cy);
      await page.waitForSelector('img.fr-lightbox-img.is-fit', { timeout: 5000 });

      // 2e. Scroll mode + drag-to-pan
      await page.locator('[data-lightbox-mode="scroll"]').click();
      await page.waitForSelector('img.fr-lightbox-img:not(.is-zoomed):not(.is-fit)', { timeout: 5000 });
      const topBeforeDrag = await page.evaluate(() => document.getElementById('fr-lightbox-frame').scrollTop);
      await page.mouse.move(cx, cy + 120);
      await page.mouse.down();
      await page.mouse.move(cx, cy - 180, { steps: 6 });
      await page.mouse.up();
      const topAfterDrag = await page.evaluate(() => document.getElementById('fr-lightbox-frame').scrollTop);
      assert.ok(
        topAfterDrag > topBeforeDrag + 100,
        `Drag-to-pan failed: before=${topBeforeDrag} after=${topAfterDrag}`
      );

      await page.keyboard.press('Escape');
      await page.waitForFunction(() => !document.getElementById('media-lightbox-backdrop'), null, { timeout: 5000 });

      // 3. Mark AC-01 PASS with note "Verified UI & video"
      await page.locator('#fr-note-input').fill('Verified UI & video');
      await page.locator('[data-fr-save-note="AC-01"]').click();
      await page.waitForFunction(() => {
        const st = document.querySelector('.status-bar');
        return Boolean(st && st.textContent && st.textContent.includes('AC-01'));
      }, null, { timeout: 10000 });
      await page.locator('[data-fr-verdict="PASS"][data-fr-target="AC-01"]').click();
      await page.waitForFunction(() => {
        const row = document.querySelector('[data-fr-ac="AC-01"] .status-glyph-pass');
        return Boolean(row);
      }, null, { timeout: 10000 });

      // 4. Select AC-02, add note "Edge case follow-up", mark FAIL
      await page.locator('[data-fr-ac="AC-02"]').click();
      await page.waitForFunction(() => {
        const keyEl = document.querySelector('.fr-stage-key');
        return Boolean(keyEl && keyEl.textContent?.trim() === 'AC-02');
      }, null, { timeout: 10000 });
      await page.locator('#fr-note-input').fill('Edge case follow-up');
      await page.locator('[data-fr-save-note="AC-02"]').click();
      await page.waitForFunction(() => {
        const st = document.querySelector('.status-bar');
        return Boolean(st && st.textContent && st.textContent.includes('AC-02'));
      }, null, { timeout: 10000 });
      await page.locator('[data-fr-verdict="FAIL"][data-fr-target="AC-02"]').click();
      await page.waitForFunction(() => {
        const row = document.querySelector('[data-fr-ac="AC-02"] .status-glyph-fail');
        return Boolean(row);
      }, null, { timeout: 10000 });

      // 5. Reload and assert persistence from SQLite
      await page.reload({ waitUntil: 'domcontentloaded', timeout: 30000 });
      await page.waitForSelector('.fr-shell', { timeout: 15000 });
      await page.waitForFunction(() => {
        const ac1Pass = Boolean(document.querySelector('[data-fr-ac="AC-01"] .status-glyph-pass'));
        const ac2Fail = Boolean(document.querySelector('[data-fr-ac="AC-02"] .status-glyph-fail'));
        return ac1Pass && ac2Fail;
      }, null, { timeout: 10000 });

      const ac1Note = await page.locator('#fr-note-input').inputValue();
      assert.equal(ac1Note, 'Verified UI & video', `AC-01 note mismatch after reload: ${ac1Note}`);

      await page.locator('[data-fr-ac="AC-02"]').click();
      await page.waitForFunction(() => {
        const keyEl = document.querySelector('.fr-stage-key');
        return Boolean(keyEl && keyEl.textContent?.trim() === 'AC-02');
      }, null, { timeout: 10000 });
      const ac2Note = await page.locator('#fr-note-input').inputValue();
      assert.equal(ac2Note, 'Edge case follow-up', `AC-02 note mismatch after reload: ${ac2Note}`);

      // Select AC-01 for richer dark/mobile captures (video + filmstrip visible)
      await page.locator('[data-fr-ac="AC-01"]').click();
      await page.waitForSelector('video.fr-video', { timeout: 10000 });
      await page.waitForFunction(() => {
        const vid = document.querySelector('video.fr-video');
        const imgs = Array.from(document.querySelectorAll('img.fr-thumb-img'));
        return Boolean(
          vid &&
            vid.readyState >= 2 &&
            vid.videoWidth > 0 &&
            imgs.length >= 2 &&
            imgs.every((img) => img.complete && img.naturalWidth > 0)
        );
      }, null, { timeout: 10000 });

      // 6. Toggle Dark theme -> screenshot
      await page.locator('[data-action="toggle-theme"]').click();
      await page.waitForFunction(() => document.documentElement.getAttribute('data-theme') === 'dark', null, { timeout: 5000 });
      await page.waitForTimeout(200);
      const pDark = path.join(args.outDir, '03-final-review-dark.png');
      await page.screenshot({ path: pDark, fullPage: false });
      screenshots.dark = pDark;

      // 7. Mobile viewport 390x844 -> screenshot
      await page.setViewportSize({ width: 390, height: 844 });
      await page.waitForTimeout(250);
      const pMobile = path.join(args.outDir, '04-final-review-mobile.png');
      await page.screenshot({ path: pMobile, fullPage: false });
      screenshots.mobile = pMobile;

      // 8. Opt-in Final Review gating assertions (desktop viewport)
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.waitForTimeout(150);

      const routineAsgn = createAssignment(db, {
        title: 'Routine SLP Opt-In Check',
        objective: 'Routine assignment without review/media/harness signals',
        workspace_path: dataDir,
        pattern: 'loop',
        acceptance_criteria: ['AC-01: Unit tests pass', 'AC-02: Zero lint warnings'],
      });
      const optInAsgn = createAssignment(db, {
        title: 'Explicit Opt-In Zero Media',
        objective: 'Assignment with require_final_review true and zero media',
        workspace_path: dataDir,
        pattern: 'loop',
        require_final_review: true,
        acceptance_criteria: ['AC-01: Manual text review', 'AC-02: Policy check'],
      });

      // Switch from Final-Review deck to routine deck via sidebar -> redirects to Live Board
      await page.goto(targetUrl, { waitUntil: 'domcontentloaded', timeout: 30000 });
      await page.waitForSelector('.fr-shell', { timeout: 15000 });
      await page.locator(`[data-select-deck="${routineAsgn.id}"]`).click();
      await page.waitForSelector('.sb-item[data-tab="board"].is-active', { timeout: 10000 });
      assert.equal(await page.locator('.fr-shell').count(), 0, 'Routine deck must hide .fr-shell');
      assert.equal(
        await page.locator('[data-tab="final-review"]').count(),
        0,
        'Routine deck must hide Final Review nav item'
      );
      const routineGroups = (await page.locator('.sidebar .sb-group-label').allInnerTexts()).map((s) =>
        s.trim().toUpperCase()
      );
      assert.deepEqual(
        routineGroups.slice(0, 2),
        ['LIVE BOARD', 'SLP'],
        `Unexpected routine sidebar groups: ${JSON.stringify(routineGroups)}`
      );
      assert.equal(
        routineGroups.includes('FINAL REVIEW'),
        false,
        `Routine deck must not render FINAL REVIEW group: ${JSON.stringify(routineGroups)}`
      );

      // Direct navigation with ?tab=final-review on routine deck falls back to Live Board
      const routineUrl = `${web.url}/?assignment_id=${encodeURIComponent(routineAsgn.id)}&tab=final-review`;
      await page.goto(routineUrl, { waitUntil: 'domcontentloaded', timeout: 30000 });
      await page.waitForSelector('.sb-item[data-tab="board"].is-active', { timeout: 10000 });
      assert.equal(await page.locator('[data-tab="final-review"]').count(), 0);
      const directRoutineGroups = (await page.locator('.sidebar .sb-group-label').allInnerTexts()).map((s) =>
        s.trim().toUpperCase()
      );
      assert.deepEqual(directRoutineGroups.slice(0, 2), ['LIVE BOARD', 'SLP']);
      assert.equal(directRoutineGroups.includes('FINAL REVIEW'), false);

      // Shortcut '6' is a no-op when Final Review is disabled
      await page.keyboard.press('6');
      await page.waitForTimeout(150);
      assert.equal(await page.locator('.sb-item[data-tab="board"].is-active').count(), 1);
      assert.equal(await page.locator('.fr-shell').count(), 0);

      // Explicit opt-in assignment with 0 media renders Final Review cleanly
      const optInUrl = `${web.url}/?assignment_id=${encodeURIComponent(optInAsgn.id)}&tab=final-review`;
      await page.goto(optInUrl, { waitUntil: 'domcontentloaded', timeout: 30000 });
      await page.waitForSelector('.fr-shell', { timeout: 15000 });
      const optInGroups = (await page.locator('.sidebar .sb-group-label').allInnerTexts()).map((s) =>
        s.trim().toUpperCase()
      );
      assert.deepEqual(
        optInGroups.slice(0, 3),
        ['LIVE BOARD', 'SLP', 'FINAL REVIEW'],
        `Unexpected opt-in sidebar groups: ${JSON.stringify(optInGroups)}`
      );

      // Assert zero runtime errors
      assert.equal(consoleErrors.length, 0, `Console errors detected: ${consoleErrors.join(' | ')}`);
      assert.equal(pageErrors.length, 0, `Page errors detected: ${pageErrors.join(' | ')}`);
      assert.equal(httpErrors.length, 0, `HTTP >= 400 errors detected: ${httpErrors.join(' | ')}`);

      // Close context BEFORE copying recorded .webm
      await context.close();

      const rawE2eVideo = await e2eVideoObj.path();
      const outVideo = path.join(args.outDir, 'final-review-e2e.webm');
      fs.copyFileSync(rawE2eVideo, outVideo);
      const videoBytes = fs.statSync(outVideo).size;
      assert.ok(videoBytes > 0, 'E2E WebM video file must be non-empty');

      const receipt = {
        status: 'PASS',
        channel,
        assignment_id: seeded.assignmentId,
        out_dir: args.outDir,
        screenshots,
        video: {
          path: outVideo,
          bytes: videoBytes,
          range_206_header: contentRange,
          metadata: videoDims,
        },
        persistence_verified: {
          ac01_verdict: 'PASS',
          ac01_note: ac1Note,
          ac02_verdict: 'FAIL',
          ac02_note: ac2Note,
        },
        opt_in_verified: true,
        counts: {
          console_errors: consoleErrors.length,
          page_errors: pageErrors.length,
          http_errors: httpErrors.length,
          screenshots: Object.keys(screenshots).length,
          videos: 1,
        },
      };
      console.log(JSON.stringify(receipt, null, 2));
    } catch (err) {
      await context.close().catch(() => {});
      throw err;
    }
  } finally {
    if (browser) await browser.close().catch(() => {});
    if (web) await web.close().catch(() => {});
    if (db) db.close();
    fs.rmSync(tmpRoot, { recursive: true, force: true });
  }
}

main().catch((err) => {
  console.error(err instanceof Error ? err.stack || err.message : String(err));
  process.exit(1);
});
