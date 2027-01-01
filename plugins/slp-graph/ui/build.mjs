import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import esbuild from 'esbuild';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const srcDir = path.join(__dirname, 'src');
const entry = path.join(srcDir, 'app.ts');
const stylesEntry = path.join(srcDir, 'styles.ts');
const outDir = path.join(__dirname, 'dist');
const outFile = path.join(outDir, 'desk.html');
const faviconSvgPath = path.join(__dirname, '..', 'assets', 'favicon.svg');

const MAX_BYTES = 512000;

function sha256Base64(content) {
  return crypto.createHash('sha256').update(content, 'utf-8').digest('base64');
}

// 1. Scan ui/src/*.ts for forbidden inline style attributes and Web Storage APIs.
const srcFiles = fs
  .readdirSync(srcDir)
  .filter((f) => f.endsWith('.ts'))
  .sort();

for (const file of srcFiles) {
  const full = path.join(srcDir, file);
  const text = fs.readFileSync(full, 'utf-8');
  if (/style\s*=\s*["']/i.test(text)) {
    throw new Error(`CSP_ASSERTION_FAILED: inline style attribute found in ui/src/${file}`);
  }
  if (/\b(localStorage|sessionStorage|indexedDB)\b/.test(text)) {
    throw new Error(`SECURITY_ASSERTION_FAILED: forbidden browser storage API in ui/src/${file}`);
  }
}

// 2. Bundle app.ts (JS)
const jsResult = await esbuild.build({
  entryPoints: [entry],
  bundle: true,
  format: 'esm',
  platform: 'browser',
  target: ['es2022'],
  minify: true,
  write: false,
});

const js = jsResult.outputFiles[0].text.replace(/<\/script>/gi, '<\\/script>');

// 3. Bundle & import styles.ts (CSS)
const cssResult = await esbuild.build({
  entryPoints: [stylesEntry],
  bundle: true,
  format: 'esm',
  platform: 'node',
  write: false,
});

const cssModCode = cssResult.outputFiles[0].text;
const cssModUrl = `data:text/javascript;base64,${Buffer.from(cssModCode, 'utf-8').toString('base64')}`;
const cssMod = await import(cssModUrl);
if (typeof cssMod.DESK_CSS !== 'string' || cssMod.DESK_CSS.trim().length === 0) {
  throw new Error('BUILD_FAILED: ui/src/styles.ts must export non-empty DESK_CSS string');
}

const css = cssMod.DESK_CSS.replace(/<\/style>/gi, '<\\/style>');

// 4. CSS assertions before hashing
if (/@import\b/i.test(css)) {
  throw new Error('CSP_ASSERTION_FAILED: @import is forbidden in CSS');
}
if (/https?:\/\//i.test(css)) {
  throw new Error('CSP_ASSERTION_FAILED: external URL (http:// or https://) found in CSS');
}
if (/url\s*\(\s*["']?https?:/i.test(css)) {
  throw new Error('CSP_ASSERTION_FAILED: external url() found in CSS');
}

// 5. Compute SHA-256 CSP hashes over exact byte content placed inside <style> and <script>
const jsHash = sha256Base64(js);
const cssHash = sha256Base64(css);
const csp = `default-src 'none'; script-src 'sha256-${jsHash}'; style-src 'sha256-${cssHash}'; img-src data: blob:; font-src data:;`;
const faviconSvg = fs.readFileSync(faviconSvgPath, 'utf-8');
const faviconB64 = Buffer.from(faviconSvg, 'utf-8').toString('base64');
const faviconTag = `<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,${faviconB64}" />`;

const htmlShellBeforeScript = `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta http-equiv="Content-Security-Policy" content="${csp}" />
  <title>Agentic Dashboard</title>
  ${faviconTag}
  <style>`;

const html = `${htmlShellBeforeScript}${css}</style>
</head>
<body>
  <div id="app"></div>
  <script type="module">${js}</script>
</body>
</html>
`;

// 6. Final HTML bundle assertions
const bytes = Buffer.byteLength(html, 'utf-8');
if (bytes >= MAX_BYTES) {
  throw new Error(`SIZE_ASSERTION_FAILED: desk.html is ${bytes} bytes (must be < ${MAX_BYTES})`);
}

const staticShell = htmlShellBeforeScript + '</style>\n</head>\n<body>\n  <div id="app"></div>\n</body>\n</html>\n';
if (/style\s*=\s*["']/i.test(staticShell)) {
  throw new Error('CSP_ASSERTION_FAILED: inline style attribute found in static HTML shell');
}
if (/https?:\/\//i.test(staticShell)) {
  throw new Error('CSP_ASSERTION_FAILED: external URL found in static HTML shell');
}
if (/<link\b/i.test(staticShell)) {
  const linkTags = staticShell.match(/<link\b[^>]*>/gi) ?? [];
  const allowedRe = /^<link\s+rel="icon"\s+type="image\/svg\+xml"\s+href="data:image\/svg\+xml;base64,[A-Za-z0-9+/=]+"(\s*\/)?>/i;
  if (linkTags.length !== 1 || !allowedRe.test(linkTags[0])) {
    throw new Error('CSP_ASSERTION_FAILED: forbidden <link> tag found in static HTML shell');
  }
}

// Verify exact hash match on extracted tag contents
const styleMatch = html.match(/<style>([\s\S]*?)<\/style>/);
const scriptMatch = html.match(/<script type="module">([\s\S]*?)<\/script>/);
if (!styleMatch || sha256Base64(styleMatch[1]) !== cssHash) {
  throw new Error('CSP_ASSERTION_FAILED: <style> hash mismatch');
}
if (!scriptMatch || sha256Base64(scriptMatch[1]) !== jsHash) {
  throw new Error('CSP_ASSERTION_FAILED: <script> hash mismatch');
}

fs.mkdirSync(outDir, { recursive: true });
fs.writeFileSync(outFile, html, 'utf-8');

const kb = (bytes / 1024).toFixed(1);
console.log(
  `Built ${outFile} (${kb} KB / ${bytes} bytes) | script sha256:${jsHash.slice(0, 12)}… | style sha256:${cssHash.slice(0, 12)}…`
);
