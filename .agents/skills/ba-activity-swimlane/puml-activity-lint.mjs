#!/usr/bin/env node
/*
 * puml-activity-lint.mjs — Static structural linter for PlantUML swimlane activity diagrams.
 * Usage: node puml-activity-lint.mjs <file.puml> [--warn-only]
 * Exit codes: 0 PASS | 1 structural error | 2 unreadable file/args
 */

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

export function lintActivity(text) {
  const errors = [];
  const warnings = [];
  const lines = text.split(/\r?\n/);

  const lanes = new Map();
  let hasStart = false;
  let stops = 0;
  const ifStack = [];

  lines.forEach((raw, i) => {
    const ln = i + 1;
    const line = raw.replace(/'.*$/, '').trim();
    if (!line || /^@(start|end)uml/.test(line)) return;
    if (/^(skinparam|title|header|footer|legend|note|hide|show|scale|!theme)/i.test(line)) return;

    const lane = line.match(/^\|(?:#[\w]+\|)?([^|]+)\|$/);
    if (lane) {
      const nm = lane[1].trim();
      if (!lanes.has(nm)) lanes.set(nm, ln);
      return;
    }

    if (/^start\b/.test(line)) {
      hasStart = true;
      return;
    }
    if (/^(stop|end)\b/.test(line)) {
      stops++;
      return;
    }

    let m = line.match(/^if\s*\((.*?)\)\s*then\s*(?:\((.*?)\))?/i);
    if (m) {
      const cond = (m[1] || '').trim();
      const thenLabel = (m[2] || '').trim();
      if (!cond) {
        errors.push({ ln, msg: '`if ()` requires an explicit condition question, e.g. `if (Valid?) then (yes)`' });
      }
      ifStack.push({ ln, cond, hasThenLabel: !!thenLabel, hasElse: false });
      if (!thenLabel) {
        warnings.push({ ln, msg: `"then" branch for \`if (${cond})\` has no label; add e.g. \`then (yes)\`` });
      }
      return;
    }
    if (/^elseif\s*\(/i.test(line)) {
      if (ifStack.length) ifStack[ifStack.length - 1].hasElse = true;
      return;
    }
    m = line.match(/^else\s*(?:\((.*?)\))?/i);
    if (m && /^else\b/.test(line)) {
      if (!ifStack.length) {
        errors.push({ ln, msg: '`else` without matching `if`' });
        return;
      }
      const top = ifStack[ifStack.length - 1];
      top.hasElse = true;
      if (!(m[1] || '').trim()) {
        warnings.push({ ln, msg: `"else" branch for \`if (${top.cond})\` has no label; add e.g. \`else (no)\`` });
      }
      return;
    }
    if (/^endif\b/i.test(line)) {
      if (!ifStack.length) {
        errors.push({ ln, msg: 'Unmatched `endif` without an open `if`' });
        return;
      }
      const top = ifStack.pop();
      if (!top.hasElse) {
        warnings.push({ ln: top.ln, msg: `\`if (${top.cond})\` has no \`else\` branch; confirm the alternative path is intentional` });
      }
    }
  });

  if (!hasStart) errors.push({ ln: 0, msg: 'Missing `start` node — activity diagrams require an explicit start' });
  if (stops === 0) errors.push({ ln: 0, msg: 'Missing `stop`/`end` — every path must reach an explicit terminal node' });
  ifStack.forEach((f) => errors.push({ ln: f.ln, msg: `Unclosed \`if (${f.cond})\` opened at line ${f.ln}` }));
  if (lanes.size === 1) {
    warnings.push({ ln: 0, msg: `Only 1 lane ("${[...lanes.keys()][0]}") declared; consider Mermaid flowchart for single-actor steps` });
  }
  if (lanes.size === 0) warnings.push({ ln: 0, msg: 'No `|Lane|` columns detected; not a swimlane diagram' });

  const ifCount = lines.filter((l) => /^\s*if\s*\(/i.test(l)).length;
  const endifCount = lines.filter((l) => /^\s*endif\b/i.test(l)).length;
  if (ifCount !== endifCount) {
    errors.push({ ln: 0, msg: `Mismatched \`if\` (${ifCount}) vs \`endif\` (${endifCount})` });
  }

  return { ok: errors.length === 0, errors, warnings, lanes: [...lanes.keys()], stops, ifCount };
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const file = process.argv[2];
  const warnOnly = process.argv.includes('--warn-only');
  if (!file) {
    console.error('Usage: node puml-activity-lint.mjs <file.puml> [--warn-only]');
    process.exit(2);
  }
  let text;
  try {
    text = readFileSync(file, 'utf8');
  } catch (e) {
    console.error(`ERROR: Cannot read ${file}: ${e.message}`);
    process.exit(2);
  }

  const r = lintActivity(text);
  if (r.ok) {
    console.log(`PASS (${file}): ${r.lanes.length} lanes, ${r.ifCount} decisions, ${r.stops} terminal stops`);
  } else {
    console.log(`FAIL — ${r.errors.length} structural errors (${file})`);
    r.errors.forEach((e) => console.log(`  x ${e.ln ? `line ${e.ln}: ` : ''}${e.msg}`));
  }
  if (r.warnings.length) {
    console.log(`\nWARNINGS (${r.warnings.length}, non-blocking):`);
    r.warnings.forEach((w) => console.log(`  - ${w.ln ? `line ${w.ln}: ` : ''}${w.msg}`));
  }
  process.exit(warnOnly ? 0 : (r.ok ? 0 : 1));
}
