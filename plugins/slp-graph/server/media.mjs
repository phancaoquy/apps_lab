import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { newId, nowIso, safeJsonParse } from './db.mjs';
import { upsertNode } from './graph.mjs';
import { resolveBrainDir } from './swarm.mjs';

export const ALLOWED_MEDIA_MIME = Object.freeze({
  '.png': Object.freeze({ mime: 'image/png', kind: 'image' }),
  '.jpg': Object.freeze({ mime: 'image/jpeg', kind: 'image' }),
  '.jpeg': Object.freeze({ mime: 'image/jpeg', kind: 'image' }),
  '.webp': Object.freeze({ mime: 'image/webp', kind: 'image' }),
  '.webm': Object.freeze({ mime: 'video/webm', kind: 'video' }),
  '.mp4': Object.freeze({ mime: 'video/mp4', kind: 'video' }),
});

const SAFE_SEGMENT_RE = /^[a-zA-Z0-9._-]+$/;

function makeHttpError(statusCode, message) {
  const err = new Error(message);
  err.statusCode = statusCode;
  return err;
}

function normalizeForCompare(p) {
  const resolved = path.resolve(p);
  return process.platform === 'win32' ? resolved.toLowerCase() : resolved;
}

function isStrictlyInside(candidateRealPath, rootRealPath) {
  const normCandidate = normalizeForCompare(candidateRealPath);
  const normRoot = normalizeForCompare(rootRealPath);
  const prefix = normRoot.endsWith(path.sep) ? normRoot : normRoot + path.sep;
  return normCandidate.startsWith(prefix);
}

function getAllowedRoots({ dataDir, workspacePath, brainDir } = {}) {
  const roots = [];
  if (dataDir && String(dataDir).trim()) {
    roots.push(path.resolve(String(dataDir), 'media'));
  }
  if (workspacePath && String(workspacePath).trim()) {
    const ws = path.resolve(String(workspacePath));
    roots.push(path.join(ws, '.harness', 'evidence'));
    roots.push(path.join(ws, '.harness', 'runs'));
  }
  const resolvedBrain = resolveBrainDir(brainDir ? { brain_dir: brainDir } : {});
  if (resolvedBrain) {
    roots.push(resolvedBrain);
  }
  return roots;
}

function checkAllowedExtension(filePath) {
  const ext = path.extname(String(filePath ?? '')).toLowerCase();
  const spec = ALLOWED_MEDIA_MIME[ext];
  if (!spec) {
    throw makeHttpError(
      403,
      `MEDIA_TYPE_FORBIDDEN: extension ${JSON.stringify(ext)} is not in whitelist`
    );
  }
  return { ext, ...spec };
}

function computeFileSha256Sync(filePath) {
  const hash = crypto.createHash('sha256');
  const fd = fs.openSync(filePath, 'r');
  try {
    const buf = Buffer.allocUnsafe(64 * 1024);
    let bytesRead = 0;
    while ((bytesRead = fs.readSync(fd, buf, 0, buf.length, null)) > 0) {
      hash.update(bytesRead === buf.length ? buf : buf.subarray(0, bytesRead));
    }
  } finally {
    fs.closeSync(fd);
  }
  return hash.digest('hex');
}

export function resolveContainedMediaPath(filePath, { dataDir, workspacePath, brainDir } = {}) {
  if (typeof filePath !== 'string' || !filePath.trim()) {
    throw makeHttpError(403, 'MEDIA_PATH_FORBIDDEN: empty media file path');
  }

  checkAllowedExtension(filePath);

  let realPath;
  try {
    realPath = fs.realpathSync(filePath);
  } catch (err) {
    if (err && err.code === 'ENOENT') {
      throw makeHttpError(404, `MEDIA_FILE_NOT_FOUND: ${filePath}`);
    }
    throw makeHttpError(403, `MEDIA_PATH_FORBIDDEN: unable to resolve media path`);
  }

  const realSpec = checkAllowedExtension(realPath);

  let stat;
  try {
    stat = fs.statSync(realPath);
  } catch {
    throw makeHttpError(404, `MEDIA_FILE_NOT_FOUND: ${filePath}`);
  }
  if (!stat.isFile()) {
    throw makeHttpError(403, 'MEDIA_PATH_FORBIDDEN: target is not a regular file');
  }

  const roots = getAllowedRoots({ dataDir, workspacePath, brainDir });
  let contained = false;
  for (const root of roots) {
    let realRoot;
    try {
      realRoot = fs.realpathSync(root);
    } catch {
      continue;
    }
    if (isStrictlyInside(realPath, realRoot)) {
      contained = true;
      break;
    }
  }

  if (!contained) {
    throw makeHttpError(403, 'MEDIA_PATH_FORBIDDEN: resolved path escapes allowed media roots');
  }

  return {
    realPath,
    ext: realSpec.ext,
    mime_type: realSpec.mime,
    kind: realSpec.kind,
    byte_size: stat.size,
  };
}

export function serializeMediaArtifact(row) {
  if (!row) return null;
  return {
    id: row.id,
    assignment_id: row.assignment_id,
    task_id: row.task_id,
    ac_key: row.ac_key,
    kind: row.kind,
    mime_type: row.mime_type,
    file_path: row.file_path,
    url: `/api/media/${encodeURIComponent(row.id)}`,
    caption: row.caption,
    sha256: row.sha256,
    byte_size: Number(row.byte_size ?? 0),
    metadata: safeJsonParse(row.metadata_json, {}),
    created_at: row.created_at,
  };
}

export function registerMediaArtifact(db, params) {
  const {
    assignment_id,
    file_path,
    caption = '',
    ac_key = null,
    task_id = null,
    copy_to_managed = false,
    metadata = {},
    dataDir = null,
    brainDir = null,
  } = params ?? {};

  const asgnRow = db
    .prepare('SELECT id, workspace_path FROM assignments WHERE id = ?')
    .get(assignment_id);
  if (!asgnRow) {
    throw new Error(`ASSIGNMENT_NOT_FOUND: ${assignment_id}`);
  }
  if (typeof file_path !== 'string' || !file_path.trim()) {
    throw makeHttpError(400, 'INVALID_MEDIA_PATH: file_path is required');
  }

  checkAllowedExtension(file_path);

  let realSource;
  try {
    realSource = fs.realpathSync(file_path);
  } catch (err) {
    if (err && err.code === 'ENOENT') {
      throw makeHttpError(404, `MEDIA_FILE_NOT_FOUND: ${file_path}`);
    }
    throw err;
  }

  const realSpec = checkAllowedExtension(realSource);
  const srcStat = fs.statSync(realSource);
  if (!srcStat.isFile()) {
    throw makeHttpError(403, 'MEDIA_PATH_FORBIDDEN: source path is not a regular file');
  }

  const id = newId('med');
  let storedPath = path.resolve(file_path).replaceAll('\\', '/');

  if (copy_to_managed) {
    if (!dataDir || !String(dataDir).trim()) {
      throw new Error('DATA_DIR_REQUIRED: dataDir is required when copy_to_managed=true');
    }
    if (!SAFE_SEGMENT_RE.test(assignment_id)) {
      throw makeHttpError(403, `INVALID_ASSIGNMENT_ID: ${assignment_id}`);
    }
    const managedRoot = path.resolve(String(dataDir), 'media');
    const targetDir = path.join(managedRoot, assignment_id);
    fs.mkdirSync(targetDir, { recursive: true });
    const destPath = path.join(targetDir, `${id}${realSpec.ext}`);
    const realManagedRoot = fs.realpathSync(managedRoot);
    const realTargetDir = fs.realpathSync(targetDir);
    if (!isStrictlyInside(realTargetDir, realManagedRoot)) {
      throw makeHttpError(403, 'MEDIA_PATH_FORBIDDEN: managed target escapes media root');
    }
    fs.copyFileSync(realSource, destPath);
    storedPath = path.resolve(destPath).replaceAll('\\', '/');
  }

  const hashSource = copy_to_managed ? storedPath : realSource;
  const stat = fs.statSync(hashSource);
  const sha256 = computeFileSha256Sync(hashSource);
  const ts = nowIso();
  const cleanCaption = String(caption ?? '').trim();
  const cleanAcKey = ac_key ? String(ac_key).trim() : null;
  const cleanTaskId = task_id ? String(task_id).trim() : null;
  const metaObj = metadata && typeof metadata === 'object' && !Array.isArray(metadata) ? metadata : {};

  db.prepare(
    `INSERT INTO media_artifacts
      (id, assignment_id, task_id, ac_key, kind, mime_type, file_path, caption, sha256, byte_size, metadata_json, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
  ).run(
    id,
    assignment_id,
    cleanTaskId,
    cleanAcKey,
    realSpec.kind,
    realSpec.mime,
    storedPath,
    cleanCaption,
    sha256,
    stat.size,
    JSON.stringify(metaObj),
    ts
  );
  db.prepare('UPDATE assignments SET updated_at = ? WHERE id = ?').run(ts, assignment_id);

  upsertNode(db, {
    assignment_id,
    node_type: 'Source',
    canonical_key: `media:${id}`,
    label: cleanCaption || path.basename(storedPath),
    payload: {
      media_id: id,
      kind: realSpec.kind,
      mime_type: realSpec.mime,
      file_path: storedPath,
      sha256,
      byte_size: stat.size,
      ac_key: cleanAcKey,
      task_id: cleanTaskId,
      copied_to_managed: Boolean(copy_to_managed),
      brain_dir_hint: brainDir ? true : undefined,
      metadata: metaObj,
    },
    author_role: 'lead',
  });

  const row = db.prepare('SELECT * FROM media_artifacts WHERE id = ?').get(id);
  return serializeMediaArtifact(row);
}

export function listMediaArtifacts(db, assignmentId, { ac_key = null } = {}) {
  if (ac_key && String(ac_key).trim()) {
    return db
      .prepare(
        'SELECT * FROM media_artifacts WHERE assignment_id = ? AND ac_key = ? ORDER BY created_at ASC, id ASC'
      )
      .all(assignmentId, String(ac_key).trim())
      .map(serializeMediaArtifact);
  }
  return db
    .prepare('SELECT * FROM media_artifacts WHERE assignment_id = ? ORDER BY created_at ASC, id ASC')
    .all(assignmentId)
    .map(serializeMediaArtifact);
}

export function getMediaArtifact(db, id) {
  const row = db.prepare('SELECT * FROM media_artifacts WHERE id = ?').get(id);
  return serializeMediaArtifact(row);
}

function sendMediaError(res, statusCode, message) {
  res.writeHead(statusCode, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
  });
  res.end(JSON.stringify({ error: message }));
}

function parseByteRange(rangeHeader, totalSize) {
  const match = String(rangeHeader).trim().match(/^bytes=(\d*)-(\d*)$/i);
  if (!match) return null;
  const [, rawStart, rawEnd] = match;
  if (rawStart === '' && rawEnd === '') return null;
  if (totalSize === 0) return { unsatisfiable: true };

  let start;
  let end;
  if (rawStart === '') {
    const suffix = Number(rawEnd);
    if (!Number.isInteger(suffix) || suffix <= 0) return { unsatisfiable: true };
    start = Math.max(0, totalSize - suffix);
    end = totalSize - 1;
  } else {
    start = Number(rawStart);
    end = rawEnd === '' ? totalSize - 1 : Number(rawEnd);
    if (!Number.isInteger(start) || !Number.isInteger(end)) return { unsatisfiable: true };
    if (start < 0 || start >= totalSize || end < start) return { unsatisfiable: true };
    end = Math.min(end, totalSize - 1);
  }
  return { start, end };
}

export function streamMediaResponse(req, res, artifact, { dataDir, workspacePath, brainDir } = {}) {
  let resolved;
  try {
    resolved = resolveContainedMediaPath(artifact.file_path, { dataDir, workspacePath, brainDir });
  } catch (err) {
    const code =
      err && typeof err === 'object' && Number.isInteger(err.statusCode) ? err.statusCode : 403;
    const message = err instanceof Error ? err.message : String(err);
    sendMediaError(res, code, message);
    return;
  }

  const totalSize = resolved.byte_size;
  const isHead = (req.method || 'GET').toUpperCase() === 'HEAD';
  const baseHeaders = {
    'Content-Type': resolved.mime_type,
    'Accept-Ranges': 'bytes',
    'X-Content-Type-Options': 'nosniff',
    'Cache-Control': 'no-store',
  };

  const rangeHeader = req.headers?.range;
  if (rangeHeader) {
    const parsed = parseByteRange(rangeHeader, totalSize);
    if (!parsed || parsed.unsatisfiable) {
      res.writeHead(416, {
        ...baseHeaders,
        'Content-Range': `bytes */${totalSize}`,
      });
      res.end();
      return;
    }
    const chunkLen = parsed.end - parsed.start + 1;
    res.writeHead(206, {
      ...baseHeaders,
      'Content-Range': `bytes ${parsed.start}-${parsed.end}/${totalSize}`,
      'Content-Length': String(chunkLen),
    });
    if (isHead) {
      res.end();
      return;
    }
    const stream = fs.createReadStream(resolved.realPath, { start: parsed.start, end: parsed.end });
    stream.on('error', () => {
      if (!res.headersSent) {
        sendMediaError(res, 500, 'MEDIA_READ_ERROR');
      } else {
        res.destroy();
      }
    });
    res.on('close', () => stream.destroy());
    stream.pipe(res);
    return;
  }

  res.writeHead(200, {
    ...baseHeaders,
    'Content-Length': String(totalSize),
  });
  if (isHead) {
    res.end();
    return;
  }
  const stream = fs.createReadStream(resolved.realPath);
  stream.on('error', () => {
    if (!res.headersSent) {
      sendMediaError(res, 500, 'MEDIA_READ_ERROR');
    } else {
      res.destroy();
    }
  });
  res.on('close', () => stream.destroy());
  stream.pipe(res);
}
