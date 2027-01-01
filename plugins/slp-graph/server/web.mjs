import crypto from 'node:crypto';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { openDatabase } from './db.mjs';
import {
  createAssignment,
  getUiSnapshot,
  recordFinalVerdict,
  saveUiPreferences,
  setAssignmentStatus,
  upsertManualCheck,
} from './desk.mjs';
import { getMediaArtifact, streamMediaResponse } from './media.mjs';
import { listDeskModules, parseEnabledModules } from './modules.mjs';
import { syncSwarm } from './swarm.mjs';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PLUGIN_ROOT = path.resolve(__dirname, '..');
const FAVICON_SVG_PATH = path.join(PLUGIN_ROOT, 'assets', 'favicon.svg');
const FAVICON_ICO_PATH = path.join(PLUGIN_ROOT, 'assets', 'favicon.ico');

function readFaviconAsset(filePath) {
  return fs.existsSync(filePath) ? fs.readFileSync(filePath) : null;
}

const MAX_BODY_BYTES = 256 * 1024;
const MAX_DRAIN_BYTES = 2 * 1024 * 1024;
const ALLOWED_STATUSES = new Set(['ACTIVE', 'ACCEPTED', 'PAUSED', 'CANCELLED']);
const ALLOWED_PATTERNS = new Set(['loop', 'chain', 'network', 'graph']);
const ALLOWED_MANUAL_VERDICTS = new Set(['PENDING', 'PASS', 'FAIL', 'SKIPPED']);
const ALLOWED_FINAL_DECISIONS = new Set(['APPROVE', 'CHANGES_REQUESTED', 'PAUSED']);

function defaultReadDeskHtml() {
  const overridePath = process.env.SLP_GRAPH_DESK_HTML;
  const htmlPath = overridePath || path.join(PLUGIN_ROOT, 'ui', 'dist', 'desk.html');
  if (fs.existsSync(htmlPath)) {
    return fs.readFileSync(htmlPath, 'utf-8');
  }
  return '<!doctype html><html><body><p>Agentic Dashboard UI not built yet. Run <code>npm run build:ui</code>.</p></body></html>';
}

export function injectConnectSelfCsp(html) {
  return String(html).replace(
    /(<meta\s+http-equiv=(["'])Content-Security-Policy\2\s+content=(["']))([\s\S]*?)\3/i,
    (_match, prefix, _equivQuote, contentQuote, content) => {
      const directives = content
        .split(';')
        .map((d) => d.trim())
        .filter(Boolean);
      const upsert = (name, value) => {
        const re = new RegExp(`^${name}\\b`, 'i');
        const idx = directives.findIndex((d) => re.test(d));
        const entry = `${name} ${value}`;
        if (idx >= 0) {
          directives[idx] = entry;
        } else {
          directives.push(entry);
        }
      };
      upsert('connect-src', "'self'");
      upsert('img-src', "'self' data: blob:");
      upsert('media-src', "'self' blob:");
      return `${prefix}${directives.join('; ')};${contentQuote}`;
    }
  );
}

function sendJson(res, statusCode, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(statusCode, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
  });
  res.end(body);
}

function sendHtml(res, html) {
  res.writeHead(200, {
    'Content-Type': 'text/html; charset=utf-8',
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
  });
  res.end(html);
}

function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let total = 0;
    let tooLarge = false;
    let aborted = false;

    req.on('data', (chunk) => {
      if (aborted) return;
      total += chunk.length;
      if (total > MAX_BODY_BYTES) {
        tooLarge = true;
        if (total > MAX_DRAIN_BYTES) {
          aborted = true;
          const err = new Error('PAYLOAD_TOO_LARGE: request body exceeds 256 KB limit');
          err.statusCode = 413;
          req.destroy();
          reject(err);
        }
        return;
      }
      chunks.push(chunk);
    });

    req.on('end', () => {
      if (aborted) return;
      if (tooLarge) {
        const err = new Error('PAYLOAD_TOO_LARGE: request body exceeds 256 KB limit');
        err.statusCode = 413;
        reject(err);
        return;
      }
      const raw = Buffer.concat(chunks).toString('utf-8').trim();
      if (!raw) {
        resolve({});
        return;
      }
      try {
        const parsed = JSON.parse(raw);
        if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
          const err = new Error('INVALID_JSON: request body must be a JSON object');
          err.statusCode = 400;
          reject(err);
          return;
        }
        resolve(parsed);
      } catch {
        const err = new Error('INVALID_JSON: malformed JSON request body');
        err.statusCode = 400;
        reject(err);
      }
    });

    req.on('error', (err) => {
      if (!aborted) reject(err);
    });
  });
}

function resolvePreferredPort(preferredPort) {
  if (preferredPort !== undefined && preferredPort !== null) {
    const p = Number(preferredPort);
    if (Number.isInteger(p) && p >= 0 && p <= 65535) return p;
  }
  const envRaw = process.env.SLP_GRAPH_WEB_PORT;
  if (envRaw !== undefined && envRaw !== '') {
    const p = Number(envRaw);
    if (Number.isInteger(p) && p >= 0 && p <= 65535) return p;
  }
  return 5390;
}

function listenOnPort(server, port) {
  return new Promise((resolve, reject) => {
    const onError = (err) => {
      server.removeListener('listening', onListening);
      reject(err);
    };
    const onListening = () => {
      server.removeListener('error', onError);
      resolve(server.address());
    };
    server.once('error', onError);
    server.once('listening', onListening);
    server.listen(port, '127.0.0.1');
  });
}

export async function startWebServer(
  db,
  { readDeskHtml = defaultReadDeskHtml, preferredPort, brainDir, dataDir, enabledModules } = {}
) {
  const initialPort = resolvePreferredPort(preferredPort);
  const activeModules = parseEnabledModules(
    enabledModules !== undefined && enabledModules !== null
      ? enabledModules
      : process.env.SLP_DESK_MODULES
  );
  let activeUrl = '';

  const snapshotOpts = (extra = {}) => ({
    web_url: activeUrl,
    brain_dir: brainDir,
    enabled_modules: activeModules,
    ...extra,
  });

  const server = http.createServer(async (req, res) => {
    try {
      const reqUrl = new URL(req.url || '/', 'http://127.0.0.1');
      const pathname = reqUrl.pathname;
      const method = (req.method || 'GET').toUpperCase();

      if (method === 'GET' && (pathname === '/' || pathname === '/index.html')) {
        const html = injectConnectSelfCsp(readDeskHtml());
        sendHtml(res, html);
        return;
      }

      if ((method === 'GET' || method === 'HEAD') && pathname === '/favicon.svg') {
        const body = readFaviconAsset(FAVICON_SVG_PATH);
        if (!body) {
          res.writeHead(204, {
            'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff',
          });
          res.end();
          return;
        }
        res.writeHead(200, {
          'Content-Type': 'image/svg+xml; charset=utf-8',
          'Cache-Control': 'public, max-age=3600',
          'X-Content-Type-Options': 'nosniff',
        });
        res.end(method === 'HEAD' ? undefined : body);
        return;
      }

      if ((method === 'GET' || method === 'HEAD') && pathname === '/favicon.ico') {
        const body = readFaviconAsset(FAVICON_ICO_PATH);
        if (!body) {
          res.writeHead(204, {
            'Cache-Control': 'no-store',
            'X-Content-Type-Options': 'nosniff',
          });
          res.end();
          return;
        }
        res.writeHead(200, {
          'Content-Type': 'image/x-icon',
          'Cache-Control': 'public, max-age=3600',
          'X-Content-Type-Options': 'nosniff',
        });
        res.end(method === 'HEAD' ? undefined : body);
        return;
      }

      if (method === 'GET' && pathname === '/api/modules') {
        sendJson(res, 200, { modules: listDeskModules(activeModules) });
        return;
      }

      if (method === 'GET' && pathname === '/api/snapshot') {
        const assignment_id = reqUrl.searchParams.get('assignment_id') || null;
        const workspace_path = reqUrl.searchParams.get('workspace_path') || null;
        const includeRaw = reqUrl.searchParams.get('include_superseded');
        const include_superseded = includeRaw === null ? true : includeRaw !== 'false' && includeRaw !== '0';
        const snapshot = getUiSnapshot(
          db,
          snapshotOpts({ workspace_path, assignment_id, include_superseded })
        );
        sendJson(res, 200, snapshot);
        return;
      }

      if ((method === 'GET' || method === 'HEAD') && pathname.startsWith('/api/media/')) {
        const rawId = pathname.slice('/api/media/'.length);
        let mediaId = '';
        try {
          mediaId = decodeURIComponent(rawId);
        } catch {
          sendJson(res, 400, { error: 'INVALID_MEDIA_ID' });
          return;
        }
        if (!mediaId || mediaId.includes('/')) {
          sendJson(res, 404, { error: 'MEDIA_NOT_FOUND' });
          return;
        }
        const artifact = getMediaArtifact(db, mediaId);
        if (!artifact) {
          sendJson(res, 404, { error: 'MEDIA_NOT_FOUND' });
          return;
        }
        const asgnRow = db
          .prepare('SELECT workspace_path FROM assignments WHERE id = ?')
          .get(artifact.assignment_id);
        streamMediaResponse(req, res, artifact, {
          dataDir,
          workspacePath: asgnRow?.workspace_path || '',
          brainDir,
        });
        return;
      }

      if (
        method === 'POST' &&
        (pathname === '/api/status' ||
          pathname === '/api/create' ||
          pathname === '/api/sync-swarm' ||
          pathname === '/api/manual-check' ||
          pathname === '/api/final-verdict' ||
          pathname === '/api/ui-preferences')
      ) {
        if (req.headers['x-slp-request'] !== '1') {
          sendJson(res, 403, { error: 'FORBIDDEN: missing required X-SLP-Request: 1 header' });
          return;
        }

        const body = await readJsonBody(req);

        if (pathname === '/api/status') {
          const assignment_id = typeof body.assignment_id === 'string' ? body.assignment_id.trim() : '';
          const status = typeof body.status === 'string' ? body.status.trim() : '';
          if (!assignment_id) {
            sendJson(res, 400, { error: 'INVALID_REQUEST: assignment_id is required' });
            return;
          }
          if (!ALLOWED_STATUSES.has(status)) {
            sendJson(res, 400, {
              error: `INVALID_STATUS: expected one of ${Array.from(ALLOWED_STATUSES).join(', ')}`,
            });
            return;
          }
          setAssignmentStatus(db, { assignment_id, status });
          sendJson(res, 200, getUiSnapshot(db, snapshotOpts({ assignment_id })));
          return;
        }

        if (pathname === '/api/create') {
          const title = typeof body.title === 'string' ? body.title.trim() : '';
          const objective = typeof body.objective === 'string' ? body.objective.trim() : '';
          if (!title) {
            sendJson(res, 400, { error: 'INVALID_REQUEST: title must be non-empty' });
            return;
          }
          if (!objective) {
            sendJson(res, 400, { error: 'INVALID_REQUEST: objective must be non-empty' });
            return;
          }
          const pattern = body.pattern !== undefined ? String(body.pattern).trim() : 'network';
          if (!ALLOWED_PATTERNS.has(pattern)) {
            sendJson(res, 400, {
              error: `INVALID_PATTERN: expected one of ${Array.from(ALLOWED_PATTERNS).join(', ')}`,
            });
            return;
          }
          const asStringArray = (val) =>
            Array.isArray(val) ? val.map((x) => String(x)).filter((s) => s.trim().length > 0) : [];
          const created = createAssignment(db, {
            title,
            objective,
            workspace_path: typeof body.workspace_path === 'string' ? body.workspace_path : '',
            pattern,
            constraints: asStringArray(body.constraints),
            acceptance_criteria: asStringArray(body.acceptance_criteria),
            unknowns: asStringArray(body.unknowns),
            owner_role: typeof body.owner_role === 'string' && body.owner_role.trim() ? body.owner_role.trim() : 'lead',
            require_final_review: Boolean(body.require_final_review),
          });
          sendJson(res, 200, getUiSnapshot(db, snapshotOpts({ assignment_id: created.id })));
          return;
        }

        if (pathname === '/api/sync-swarm') {
          const assignment_id = typeof body.assignment_id === 'string' ? body.assignment_id.trim() : '';
          if (!assignment_id) {
            sendJson(res, 400, { error: 'INVALID_REQUEST: assignment_id is required' });
            return;
          }
          const conversation_id =
            body.conversation_id === undefined || body.conversation_id === null
              ? undefined
              : String(body.conversation_id);
          syncSwarm(
            db,
            { action: 'import_board', assignment_id, conversation_id },
            brainDir ? { brain_dir: brainDir } : {}
          );
          sendJson(res, 200, getUiSnapshot(db, snapshotOpts({ assignment_id })));
          return;
        }

        if (pathname === '/api/manual-check') {
          const assignment_id = typeof body.assignment_id === 'string' ? body.assignment_id.trim() : '';
          const ac_key = typeof body.ac_key === 'string' ? body.ac_key.trim() : '';
          const verdict = typeof body.verdict === 'string' ? body.verdict.trim().toUpperCase() : '';
          if (!assignment_id) {
            sendJson(res, 400, { error: 'INVALID_REQUEST: assignment_id is required' });
            return;
          }
          if (!ac_key) {
            sendJson(res, 400, { error: 'INVALID_REQUEST: ac_key is required' });
            return;
          }
          if (!ALLOWED_MANUAL_VERDICTS.has(verdict)) {
            sendJson(res, 400, {
              error: `INVALID_VERDICT: expected one of ${Array.from(ALLOWED_MANUAL_VERDICTS).join(', ')}`,
            });
            return;
          }
          upsertManualCheck(db, {
            assignment_id,
            ac_key,
            label: typeof body.label === 'string' ? body.label : undefined,
            verdict,
            notes: typeof body.notes === 'string' ? body.notes : '',
            reviewer: typeof body.reviewer === 'string' && body.reviewer.trim() ? body.reviewer.trim() : 'human',
          });
          sendJson(res, 200, getUiSnapshot(db, snapshotOpts({ assignment_id })));
          return;
        }

        if (pathname === '/api/final-verdict') {
          const assignment_id = typeof body.assignment_id === 'string' ? body.assignment_id.trim() : '';
          const decision = typeof body.decision === 'string' ? body.decision.trim().toUpperCase() : '';
          if (!assignment_id) {
            sendJson(res, 400, { error: 'INVALID_REQUEST: assignment_id is required' });
            return;
          }
          if (!ALLOWED_FINAL_DECISIONS.has(decision)) {
            sendJson(res, 400, {
              error: `INVALID_DECISION: expected one of ${Array.from(ALLOWED_FINAL_DECISIONS).join(', ')}`,
            });
            return;
          }
          recordFinalVerdict(db, {
            assignment_id,
            decision,
            notes: typeof body.notes === 'string' ? body.notes : '',
            reviewer: typeof body.reviewer === 'string' && body.reviewer.trim() ? body.reviewer.trim() : 'human',
          });
          sendJson(res, 200, getUiSnapshot(db, snapshotOpts({ assignment_id })));
          return;
        }

        if (pathname === '/api/ui-preferences') {
          if (body.sidebar_ws_open !== undefined) {
            if (
              body.sidebar_ws_open === null ||
              typeof body.sidebar_ws_open !== 'object' ||
              Array.isArray(body.sidebar_ws_open)
            ) {
              sendJson(res, 400, {
                error: 'INVALID_REQUEST: sidebar_ws_open must be a plain object mapping workspace keys to boolean or null',
              });
              return;
            }
            for (const [k, v] of Object.entries(body.sidebar_ws_open)) {
              if (typeof k !== 'string' || (typeof v !== 'boolean' && v !== null)) {
                sendJson(res, 400, {
                  error: 'INVALID_REQUEST: sidebar_ws_open values must be boolean or null',
                });
                return;
              }
            }
          }
          if (body.sidebar_ws_expanded_all !== undefined) {
            if (
              !Array.isArray(body.sidebar_ws_expanded_all) ||
              body.sidebar_ws_expanded_all.some((item) => typeof item !== 'string')
            ) {
              sendJson(res, 400, {
                error: 'INVALID_REQUEST: sidebar_ws_expanded_all must be an array of strings',
              });
              return;
            }
          }
          if (body.sidebar_collapsed !== undefined && typeof body.sidebar_collapsed !== 'boolean') {
            sendJson(res, 400, {
              error: 'INVALID_REQUEST: sidebar_collapsed must be a boolean',
            });
            return;
          }
          const ui_preferences = saveUiPreferences(db, body);
          sendJson(res, 200, { ui_preferences });
          return;
        }
      }

      sendJson(res, 404, { error: 'NOT_FOUND' });
    } catch (err) {
      const statusCode =
        err && typeof err === 'object' && Number.isInteger(err.statusCode) ? err.statusCode : 400;
      const message = err instanceof Error ? err.message : String(err);
      if (!res.headersSent) {
        sendJson(res, statusCode, { error: message });
      }
    }
  });

  let addr;
  try {
    addr = await listenOnPort(server, initialPort);
  } catch (err) {
    if (err && err.code === 'EADDRINUSE' && initialPort !== 0) {
      addr = await listenOnPort(server, 0);
    } else {
      throw err;
    }
  }

  const port = typeof addr === 'object' && addr ? addr.port : initialPort;
  activeUrl = `http://127.0.0.1:${port}`;
  server.unref();

  let closed = false;
  const close = () => {
    if (closed) return Promise.resolve();
    closed = true;
    return new Promise((resolve) => {
      if (typeof server.closeAllConnections === 'function') {
        server.closeAllConnections();
      }
      server.close(() => resolve());
    });
  };

  return { server, url: activeUrl, port, close };
}

function parseCliArgs(argv) {
  let dataDir = path.join(os.homedir(), '.gemini', 'slp-graph-data');
  let port;
  let modules;
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--data-dir' && argv[i + 1]) {
      const val = argv[++i];
      if (!val.includes('${')) dataDir = val;
    } else if (a.startsWith('--data-dir=')) {
      const val = a.slice('--data-dir='.length);
      if (val && !val.includes('${')) dataDir = val;
    } else if (a === '--port' && argv[i + 1]) {
      port = Number(argv[++i]);
    } else if (a.startsWith('--port=')) {
      port = Number(a.slice('--port='.length));
    } else if (a === '--modules' && argv[i + 1] !== undefined) {
      modules = argv[++i];
    } else if (a.startsWith('--modules=')) {
      modules = a.slice('--modules='.length);
    }
  }
  return { dataDir, port, modules };
}

if (process.argv[1] && path.resolve(process.argv[1]) === __filename) {
  const { dataDir, port, modules } = parseCliArgs(process.argv.slice(2));
  const { db, dbPath } = openDatabase(dataDir);
  const web = await startWebServer(db, { preferredPort: port, dataDir, enabledModules: modules });
  web.server.ref();
  console.error(`[slp-graph] web desk ready at ${web.url} (db=${dbPath})`);

  const shutdown = async () => {
    await web.close();
    db.close();
    process.exit(0);
  };
  process.on('SIGINT', shutdown);
  process.on('SIGTERM', shutdown);
}
