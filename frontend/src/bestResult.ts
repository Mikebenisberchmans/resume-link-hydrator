import type { ResultKey, TailorResponse } from './types';
import { KEY_LABEL } from './utils';

export const preservationRate = (d: TailorResponse): number => {
  const { extracted_uri_count: e, preserved_uri_count: p } = d.diagnostics;
  return e === 0 ? 1 : p / e;
};

export const issueCount = (d: TailorResponse): number =>
  d.diagnostics.dropped_uris.length +
  d.diagnostics.misaligned_uris.length +
  d.diagnostics.hallucinated_uris.length;

export interface Candidate {
  key: ResultKey;
  data: TailorResponse;
}

const kept = (c: Candidate) =>
  `${c.key === 'hybrid' ? KEY_LABEL.hybrid : 'Baseline'} kept ${c.data.diagnostics.preserved_uri_count} of ${c.data.diagnostics.extracted_uri_count} links.`;

/** Section 6 rule: highest rate, then fewest issues, then prefer link-safe. */
export function pickBest(cands: Candidate[]): { key: ResultKey; reason: string } | null {
  if (cands.length === 0) return null;
  const sorted = [...cands].sort((a, b) => {
    const r = preservationRate(b.data) - preservationRate(a.data);
    if (r !== 0) return r;
    const i = issueCount(a.data) - issueCount(b.data);
    if (i !== 0) return i;
    return a.key === 'hybrid' ? -1 : b.key === 'hybrid' ? 1 : 0;
  });
  const winner = sorted[0];
  const ordered = [...cands].sort((a) => (a.key === 'hybrid' ? -1 : 1));
  let reason = ordered.map(kept).join(' ');
  if (cands.length === 1) {
    reason += ' It is the only result fetched so far.';
  } else {
    const [a, b] = sorted;
    if (preservationRate(a.data) === preservationRate(b.data)) {
      reason +=
        issueCount(a.data) !== issueCount(b.data)
          ? ' Same preservation rate, so the one with fewer issues won.'
          : ' Tied on rate and issues, so the Link-safe pipeline is preferred.';
    }
  }
  return { key: winner.key, reason };
}
