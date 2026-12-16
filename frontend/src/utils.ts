import type { NaiveStrategy, PipelineMode, ResultKey } from './types';

export const cx = (...parts: Array<string | false | null | undefined>): string =>
  parts.filter(Boolean).join(' ');

export const PIPELINE_LABEL: Record<PipelineMode, string> = {
  hybrid_link_safe: 'Link-safe pipeline',
  naive_broken: 'Baseline (assumed naive parser)',
};

export const KEY_LABEL: Record<ResultKey, string> = {
  hybrid: PIPELINE_LABEL.hybrid_link_safe,
  naive: PIPELINE_LABEL.naive_broken,
};

export const STRATEGY_OPTIONS: Array<{ value: NaiveStrategy; label: string; hint: string }> = [
  { value: 'plain_text', label: 'Plain text only', hint: 'All links dropped.' },
  { value: 'flat_url_list', label: 'Text plus loose URL list', hint: 'Links guessed by position; some attach to the wrong project.' },
  { value: 'raster', label: 'Page images (PDF only)', hint: 'All links dropped. Not available for DOCX.' },
];

export const BASELINE_CAVEAT =
  'The baseline is an assumption of how a typical resume parser behaves, not the team’s actual system. Treat this comparison as illustrative.';

export const isDocx = (file: File | null): boolean =>
  !!file && file.name.toLowerCase().endsWith('.docx');

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function truncateMiddle(s: string, max = 52): string {
  if (s.length <= max) return s;
  const keep = max - 1;
  const head = Math.ceil(keep * 0.6);
  return `${s.slice(0, head)}…${s.slice(s.length - (keep - head))}`;
}

export const pct = (rate: number): string => `${Math.round(rate * 100)}%`;

/** Only allow schemes that are safe to put in an href. */
export function safeHref(url: string): string | null {
  const u = url.trim();
  return /^(https?:|mailto:|tel:)/i.test(u) ? u : null;
}

export function mailtoAddress(url: string): string | null {
  const m = /^mailto:([^?]*)/i.exec(url.trim());
  if (!m) return null;
  try {
    return decodeURIComponent(m[1]).trim().toLowerCase();
  } catch {
    return m[1].trim().toLowerCase();
  }
}

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    } catch {
      return false;
    }
  }
}
