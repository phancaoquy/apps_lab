#!/usr/bin/env node
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { chromium } from 'playwright-core';
import { openDatabase } from '../server/db.mjs';
import { recordObservation } from '../server/desk.mjs';
import { registerMediaArtifact } from '../server/media.mjs';

function parseArgs(argv) {
  const args = {
    url: '',
    assignment: '',
    dataDir: path.join(os.homedir(), '.gemini', 'slp-graph-data'),
    ac: '',
    scenario: 'default',
    outDir: path.resolve('./review-capture-artifacts'),
    viewport: '1440x900',
    channel: 'auto',
    port: 5390,
    waitMs: 1200,
    steps: [],
  };

  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const next = () => argv[++i] ?? '';
    if (a === '--url') args.url = next();
    else if (a.startsWith('--url=')) args.url = a.slice('--url='.length);
    else if (a === '--assignment') args.assignment = next();
    else if (a.startsWith('--assignment=')) args.assignment = a.slice('--assignment='.length);
    else if (a === '--data-dir') args.dataDir = next();
    else if (a.startsWith('--data-dir=')) args.dataDir = a.slice('--data-dir='.length);
    else if (a === '--ac') args.ac = next();
    else if (a.startsWith('--ac=')) args.ac = a.slice('--ac='.length);
    else if (a === '--scenario') args.scenario = next();
    else if (a.startsWith('--scenario=')) args.scenario = a.slice('--scenario='.length);
    else if (a === '--out-dir') args.outDir = path.resolve(next());
    else if (a.startsWith('--out-dir=')) args.outDir = path.resolve(a.slice('--out-dir='.length));
    else if (a === '--viewport') args.viewport = next();
    else if (a.startsWith('--viewport=')) args.viewport = a.slice('--viewport='.length);
    else if (a === '--channel') args.channel = next();
    else if (a.startsWith('--channel=')) args.channel = a.slice('--channel='.length);
    else if (a === '--port') args.port = Number(next());
    else if (a.startsWith('--port=')) args.port = Number(a.slice('--port='.length));
    else if (a === '--wait-ms') args.waitMs = Number(next());
    else if (a.startsWith('--wait-ms=')) args.waitMs = Number(a.slice('--wait-ms='.length));
    else if (a === '--step') args.steps.push(next());
    else if (a.startsWith('--step=')) args.steps.push(a.slice('--step='.length));
    else if (a === '--help' || a === '-h') {
      console.log(
        [
          'Usage: node scripts/capture-review.mjs --url <url> --assignment <id> [options]',
          'Options:',
          '  --data-dir <dir>        SLP data directory (default ~/.gemini/slp-graph-data)',
          '  --ac <AC-XX>            Acceptance criterion key to tag captured media',
          '  --scenario <name>       Scenario slug for filenames/captions (default: default)',
          '  --out-dir <dir>         Output directory for captured PNGs & WebM',
          '  --viewport <WxH>        Viewport size (default: 1440x900)',
          '  --channel <mode>        Browser channel: auto | chrome | msedge (default: auto)',
          '  --port <port>           Desk web port used in printed review URL (default: 5390)',
          '  --wait-ms <ms>          Dwell time per step before screenshot (default: 1200)',
          '  --step <label:selector> Optional extra click step + screenshot (repeatable)',
        ].join('\n')
      );
      process.exit(0);
    }
  }
  return args;
}

function parseViewport(raw) {
  const m = String(raw || '').match(/^(\d{2,5})x(\d{2,5})$/i);
  if (!m) {
    throw new Error(`Invalid --viewport "${raw}" (expected WxH, e.g. 1440x900)`);
  }
  return { width: Number(m[1]), height: Number(m[2]) };
}

function safeSlug(raw) {
  return (
    String(raw || '')
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, '-')
      .replace(/^-+|-+$/g, '') || 'default'
  );
}

function sha256File(filePath) {
  return crypto.createHash('sha256').update(fs.readFileSync(filePath)).digest('hex');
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

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (!args.url) throw new Error('--url is required');
  if (!args.assignment) throw new Error('--assignment is required');

  const viewport = parseViewport(args.viewport);
  const scenarioSlug = safeSlug(args.scenario);
  const acKey = args.ac ? args.ac.trim().toUpperCase() : null;
  const videoTmpDir = path.join(args.outDir, '.video-tmp');
  fs.mkdirSync(args.outDir, { recursive: true });
  fs.mkdirSync(videoTmpDir, { recursive: true });

  const { browser, channel } = await launchBrowser(args.channel);
  const capturedPngs = [];
  let recordedVideoObj = null;
  const consoleErrors = [];
  const pageErrors = [];

  const context = await browser.newContext({
    viewport,
    colorScheme: 'light',
    recordVideo: {
      dir: videoTmpDir,
      size: viewport,
    },
  });

  try {
    const page = await context.newPage();
    recordedVideoObj = page.video();
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });
    page.on('pageerror', (err) => {
      pageErrors.push(err instanceof Error ? err.message : String(err));
    });

    await page.goto(args.url, { waitUntil: 'domcontentloaded', timeout: 30000 });
    await page.waitForTimeout(Math.max(400, args.waitMs));

    const initialPng = path.join(args.outDir, `${scenarioSlug}-01-initial.png`);
    await page.screenshot({ path: initialPng, fullPage: false });
    capturedPngs.push({
      path: initialPng,
      caption: `${args.scenario} initial (${viewport.width}x${viewport.height})`,
    });

    for (let i = 0; i < args.steps.length; i++) {
      const spec = args.steps[i];
      const colonIdx = spec.indexOf(':');
      const stepLabel = colonIdx >= 0 ? spec.slice(0, colonIdx).trim() : `step-${i + 2}`;
      const selector = colonIdx >= 0 ? spec.slice(colonIdx + 1).trim() : spec.trim();
      if (selector) {
        await page.locator(selector).first().click({ timeout: 10000 });
        await page.waitForTimeout(Math.max(300, args.waitMs));
      }
      const stepPng = path.join(
        args.outDir,
        `${scenarioSlug}-${String(i + 2).padStart(2, '0')}-${safeSlug(stepLabel)}.png`
      );
      await page.screenshot({ path: stepPng, fullPage: false });
      capturedPngs.push({
        path: stepPng,
        caption: `${args.scenario} ${stepLabel}`,
      });
    }
  } finally {
    await context.close();
    await browser.close();
  }

  let finalVideoPath = null;
  if (recordedVideoObj) {
    const rawVideoPath = await recordedVideoObj.path();
    if (fs.existsSync(rawVideoPath)) {
      finalVideoPath = path.join(args.outDir, `${scenarioSlug}.webm`);
      fs.copyFileSync(rawVideoPath, finalVideoPath);
    }
  }
  fs.rmSync(videoTmpDir, { recursive: true, force: true });

  const { db, dbPath } = openDatabase(args.dataDir);
  const registeredMedia = [];
  let observationId = null;

  try {
    for (const png of capturedPngs) {
      const artifact = registerMediaArtifact(db, {
        assignment_id: args.assignment,
        file_path: png.path,
        caption: png.caption,
        ac_key: acKey,
        copy_to_managed: true,
        dataDir: args.dataDir,
        metadata: {
          scenario: args.scenario,
          viewport: `${viewport.width}x${viewport.height}`,
          channel,
          source_sha256: sha256File(png.path),
        },
      });
      registeredMedia.push(artifact);
    }

    if (finalVideoPath && fs.existsSync(finalVideoPath)) {
      const videoArtifact = registerMediaArtifact(db, {
        assignment_id: args.assignment,
        file_path: finalVideoPath,
        caption: `${args.scenario} session recording`,
        ac_key: acKey,
        copy_to_managed: true,
        dataDir: args.dataDir,
        metadata: {
          scenario: args.scenario,
          viewport: `${viewport.width}x${viewport.height}`,
          channel,
          source_sha256: sha256File(finalVideoPath),
        },
      });
      registeredMedia.push(videoArtifact);
    }

    const obsRes = recordObservation(db, {
      assignment_id: args.assignment,
      command: `capture-review --scenario ${args.scenario}${acKey ? ` --ac ${acKey}` : ''} --url ${args.url}`,
      exit_code: consoleErrors.length === 0 && pageErrors.length === 0 ? 0 : 1,
      output_excerpt: JSON.stringify({
        channel,
        media_count: registeredMedia.length,
        console_errors: consoleErrors,
        page_errors: pageErrors,
      }),
      source_ref: registeredMedia[0]?.id ?? null,
    });
    observationId = obsRes.observation.id;
  } finally {
    db.close();
  }

  const reviewUrl = `http://127.0.0.1:${args.port}/?assignment_id=${encodeURIComponent(args.assignment)}&tab=final-review`;
  const receipt = {
    status: consoleErrors.length === 0 && pageErrors.length === 0 ? 'PASS' : 'WARN',
    assignment_id: args.assignment,
    ac_key: acKey,
    scenario: args.scenario,
    channel,
    db_path: dbPath,
    review_url: reviewUrl,
    observation_id: observationId,
    out_dir: args.outDir,
    screenshots: capturedPngs.map((p) => p.path),
    video: finalVideoPath,
    media_ids: registeredMedia.map((m) => m.id),
    media_count: registeredMedia.length,
    console_errors: consoleErrors,
    page_errors: pageErrors,
  };
  console.log(JSON.stringify(receipt, null, 2));
}

main().catch((err) => {
  console.error(err instanceof Error ? err.stack || err.message : String(err));
  process.exit(1);
});
