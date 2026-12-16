import type { ReactNode } from 'react';
import type { ProjectLink, TailorResponse } from '../types';
import { preservationRate } from '../bestResult';
import { copyText, cx, pct, safeHref, truncateMiddle } from '../utils';
import { Badge, Card, useToast } from './ui';
import { IconAlert, IconCheck, IconCopy, IconExternal } from './icons';

export function UrlRow({ url, label, trailing }: { url: string; label?: string; trailing?: ReactNode }) {
  const toast = useToast();
  const href = safeHref(url);
  return (
    <li className="flex items-center justify-between gap-2 py-1.5">
      <div className="min-w-0">
        {label && <p className="truncate text-sm text-ink">{label}</p>}
        <p title={url} className="truncate text-xs text-ink-2">{truncateMiddle(url)}</p>
      </div>
      <div className="flex shrink-0 items-center gap-1">
        {trailing}
        <button
          type="button"
          aria-label={`Copy ${url}`}
          onClick={async () => toast((await copyText(url)) ? 'Link copied' : 'Copy failed')}
          className="rounded-md p-1.5 text-ink-2 hover:bg-muted hover:text-ink"
        >
          <IconCopy />
        </button>
        {href && (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`Open ${url}`}
            className="rounded-md p-1.5 text-ink-2 hover:bg-muted hover:text-ink"
          >
            <IconExternal />
          </a>
        )}
      </div>
    </li>
  );
}

function UrlList({ title, urls, tone }: { title: string; urls: string[]; tone: 'danger' | 'warn' }) {
  return (
    <div>
      <div className="mb-1 flex items-center gap-2">
        <h4 className="text-sm font-medium">{title}</h4>
        <Badge tone={urls.length ? tone : 'ok'}>{urls.length}</Badge>
      </div>
      {urls.length === 0 ? (
        <p className="flex items-center gap-1.5 text-sm text-ink-3"><IconCheck width={14} height={14} className="text-ok" /> None</p>
      ) : (
        <ul className="divide-y divide-line">
          {urls.map((u, i) => <UrlRow key={`${u}-${i}`} url={u} />)}
        </ul>
      )}
    </div>
  );
}

export function LinkAudit({
  data,
  hoveredId,
  onHover,
}: {
  data: TailorResponse;
  hoveredId: string | null;
  onHover: (id: string | null) => void;
}) {
  const d = data.diagnostics;
  const rate = preservationRate(data);
  const misaligned = new Set(d.misaligned_uris);
  const r = data.tailored_resume;

  const groups: Array<{ id: string; title: string; links: ProjectLink[] }> = [
    ...(r.global_links.length ? [{ id: '__header__', title: 'Header / contact', links: r.global_links }] : []),
    ...r.projects
      .filter((p) => p.links.length > 0)
      .map((p) => ({ id: p.project_id, title: p.title || p.project_id, links: p.links })),
  ];

  return (
    <div className="space-y-4">
      <Card>
        <div className="flex items-end justify-between">
          <div>
            <p className="text-xs uppercase tracking-wide text-ink-3">Links preserved</p>
            <p className="font-serif text-4xl leading-tight">
              {d.preserved_uri_count}
              <span className="text-ink-3"> / {d.extracted_uri_count}</span>
            </p>
          </div>
          <Badge tone={rate === 1 ? 'ok' : rate >= 0.5 ? 'warn' : 'danger'}>{pct(rate)}</Badge>
        </div>
        <div className="mt-3 h-2 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuenow={Math.round(rate * 100)} aria-valuemin={0} aria-valuemax={100}>
          <div className={cx('h-full rounded-full', rate === 1 ? 'bg-ok' : 'bg-accent')} style={{ width: pct(rate) }} />
        </div>
        {d.extracted_uri_count === 0 && <p className="mt-2 text-xs text-ink-3">No links were found in the source file.</p>}
      </Card>

      {d.hallucinated_uris.length > 0 && (
        <div role="alert" className="rounded-lg border border-danger/30 bg-danger-soft p-4 text-sm text-danger">
          <p className="flex items-center gap-2 font-medium"><IconAlert /> Hallucinated links detected</p>
          <p className="mt-1 text-ink-2">These URLs are in the output but were not in the original file:</p>
          <ul className="mt-1 divide-y divide-danger/15 text-ink">
            {d.hallucinated_uris.map((u, i) => <UrlRow key={`${u}-${i}`} url={u} />)}
          </ul>
        </div>
      )}

      <Card className="space-y-4">
        <UrlList title="Dropped links" urls={d.dropped_uris} tone="danger" />
        <UrlList title="Misaligned links" urls={d.misaligned_uris} tone="warn" />
      </Card>

      <Card>
        <h4 className="text-sm font-medium">Links in this resume</h4>
        <p className="mb-2 text-xs text-ink-3">Hover a group to highlight its project in the resume, and vice versa.</p>
        {groups.length === 0 ? (
          <p className="text-sm text-ink-3">No links in the rendered resume.</p>
        ) : (
          <div className="space-y-2">
            {groups.map((g) => (
              <div
                key={g.id}
                tabIndex={0}
                onMouseEnter={() => onHover(g.id)}
                onMouseLeave={() => onHover(null)}
                onFocus={() => onHover(g.id)}
                onBlur={() => onHover(null)}
                className={cx(
                  'rounded-md border px-3 py-1.5 transition-colors outline-none focus-visible:border-accent-deep',
                  hoveredId === g.id ? 'border-accent bg-accent-soft' : 'border-line',
                )}
              >
                <p className="text-sm font-medium">{g.title}</p>
                <ul className="divide-y divide-line">
                  {g.links.map((l, i) => (
                    <UrlRow
                      key={`${l.url}-${i}`}
                      url={l.url}
                      label={l.label}
                      trailing={misaligned.has(l.url) ? <Badge tone="warn">misaligned</Badge> : undefined}
                    />
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
