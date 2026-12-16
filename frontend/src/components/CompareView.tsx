import type { CompareResponse, NaiveStrategy, RecoveredLink } from '../types';
import { BASELINE_CAVEAT, PIPELINE_LABEL, STRATEGY_OPTIONS, pct } from '../utils';
import { Badge, Button, Card } from './ui';
import { ResumeSheet } from './ResumeSheet';
import { UrlRow } from './LinkAudit';

function RateBar({ label, kept, total, rate, tone }: { label: string; kept: number; total: number; rate: number; tone: 'ok' | 'accent' }) {
  return (
    <div>
      <div className="flex items-baseline justify-between text-sm">
        <span className="font-medium">{label}</span>
        <span className="text-ink-2">{kept} of {total} · {pct(rate)}</span>
      </div>
      <div className="mt-1 h-2 overflow-hidden rounded-full bg-muted">
        <div className={tone === 'ok' ? 'h-full bg-ok' : 'h-full bg-accent'} style={{ width: pct(rate) }} />
      </div>
    </div>
  );
}

export function CompareView({
  data,
  strategy,
  onOpen,
}: {
  data: CompareResponse;
  strategy: NaiveStrategy;
  onOpen: (key: 'hybrid' | 'naive') => void;
}) {
  const diff = data.diff_summary;
  const strategyLabel = STRATEGY_OPTIONS.find((o) => o.value === strategy)?.label ?? strategy;

  const groups = new Map<string, RecoveredLink[]>();
  for (const l of diff.recovered_links) {
    const k = l.project_title ?? 'Header';
    groups.set(k, [...(groups.get(k) ?? []), l]);
  }

  return (
    <div className="space-y-5">
      <Card className="space-y-4">
        <p className="font-serif text-2xl leading-snug">{diff.summary}</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <RateBar label={PIPELINE_LABEL.hybrid_link_safe} kept={diff.hybrid_preserved} total={diff.total_uris} rate={diff.hybrid_preservation_rate} tone="ok" />
          <RateBar label={PIPELINE_LABEL.naive_broken} kept={diff.naive_preserved} total={diff.total_uris} rate={diff.naive_preservation_rate} tone="accent" />
        </div>
      </Card>

      <div className="grid items-start gap-5 lg:grid-cols-2">
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h2 className="font-serif text-xl">{PIPELINE_LABEL.hybrid_link_safe}</h2>
              <Badge tone="ok">{pct(diff.hybrid_preservation_rate)}</Badge>
            </div>
            <Button onClick={() => onOpen('hybrid')}>Open in result view</Button>
          </div>
          <ResumeSheet resume={data.hybrid_result.tailored_resume} />
        </div>
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <h2 className="font-serif text-xl">{PIPELINE_LABEL.naive_broken}</h2>
              <Badge tone="warn">{pct(diff.naive_preservation_rate)}</Badge>
            </div>
            <Button onClick={() => onOpen('naive')}>Open in result view</Button>
          </div>
          <p className="text-xs text-ink-3">Strategy: {strategyLabel}. {BASELINE_CAVEAT}</p>
          <ResumeSheet resume={data.naive_result.tailored_resume} />
        </div>
      </div>

      <Card>
        <div className="mb-2 flex items-center gap-2">
          <h3 className="font-medium">Links recovered by the Link-safe pipeline</h3>
          <Badge tone="ok">{diff.recovered_links.length}</Badge>
        </div>
        {groups.size === 0 ? (
          <p className="text-sm text-ink-3">No additional links were recovered.</p>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {[...groups.entries()].map(([title, links]) => (
              <div key={title} className="rounded-md border border-line px-3 py-2">
                <Badge tone={title === 'Header' ? 'neutral' : 'accent'}>{title}</Badge>
                <ul className="divide-y divide-line">
                  {links.map((l, i) => <UrlRow key={`${l.url}-${i}`} url={l.url} label={l.label} />)}
                </ul>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
