export function esc(value: unknown): string {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

export function truncate(text: string, maxLen: number): string {
  const s = String(text ?? '');
  if (s.length <= maxLen) return s;
  if (maxLen <= 1) return s.slice(0, Math.max(0, maxLen));
  return `${s.slice(0, maxLen - 1)}…`;
}

export function shortHash(ref: string | null | undefined): string {
  const s = String(ref ?? '').trim();
  if (!s) return '';
  if (/^[0-9a-f]{10,}$/i.test(s)) return s.slice(0, 8);
  return truncate(s, 14);
}

export function parseLines(raw: string): string[] {
  return String(raw ?? '')
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

export function extractToolError(res: unknown): string | null {
  if (!res || typeof res !== 'object') return null;
  const record = res as {
    isError?: unknown;
    content?: unknown;
  };
  if (!record.isError) return null;

  if (Array.isArray(record.content)) {
    const parts = record.content
      .map((item) => {
        if (typeof item === 'string') return item.trim();
        if (item && typeof item === 'object') {
          const text = (item as { text?: unknown }).text;
          if (typeof text === 'string' && text.trim()) return text.trim();
        }
        return '';
      })
      .filter(Boolean);
    if (parts.length > 0) return parts.join(' ');
  }
  return 'Tool call returned an error.';
}

export function safeSlug(value: string | null | undefined): string {
  return String(value ?? '')
    .toLowerCase()
    .replace(/[^a-z0-9_-]/g, '');
}

export function shortTime(iso: string | null | undefined): string {
  const s = String(iso ?? '').trim();
  if (!s) return '';
  const m = s.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})/);
  if (m) return `${m[1]} ${m[2]}Z`;
  return truncate(s, 20);
}

export function shortPath(p: string | null | undefined): string {
  const s = String(p ?? '').trim();
  if (!s) return '';
  const parts = s.split(/[\\/]+/).filter(Boolean);
  if (parts.length <= 2) return parts.join('/');
  return parts.slice(-2).join('/');
}

export function extractPayloadSummary(
  payload: Record<string, unknown> | null | undefined,
  maxEntries = 4
): Array<[string, string]> {
  if (!payload || typeof payload !== 'object') return [];
  const result: Array<[string, string]> = [];
  for (const [key, value] of Object.entries(payload)) {
    if (result.length >= maxEntries) break;
    if (value === null || value === undefined || value === '') continue;
    let display = '';
    if (typeof value === 'string') {
      display = truncate(value.trim(), 72);
    } else if (typeof value === 'number' || typeof value === 'boolean') {
      display = String(value);
    } else if (Array.isArray(value)) {
      if (value.length === 0) continue;
      const allScalar = value.every(
        (v) => typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean'
      );
      if (allScalar && value.length <= 3) {
        display = truncate(value.map(String).join(', '), 72);
      } else {
        display = `${value.length} item${value.length === 1 ? '' : 's'}`;
      }
    } else {
      continue;
    }
    if (display) result.push([key, display]);
  }
  return result;
}
