import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, API_BASE_URL, compare, getHealth, tailor, validateFile } from './api';
import { pickBest, type Candidate } from './bestResult';
import { Badge, Button, Card, Segmented, useToast } from './components/ui';
import { UploadPanel } from './components/UploadPanel';
import { ResumeSheet } from './components/ResumeSheet';
import { LinkAudit } from './components/LinkAudit';
import { CompareView } from './components/CompareView';
import { IconAlert, IconCheck, IconDownload } from './components/icons';
import type {
  CompareResponse, HealthResponse, NaiveStrategy, ResultKey, RunAction, TailorResponse, ViewName,
} from './types';
import { BASELINE_CAVEAT, KEY_LABEL, STRATEGY_OPTIONS, copyText, cx, isDocx } from './utils';

interface Results {
  sig: string;
  hybrid?: TailorResponse;
  naive?: TailorResponse;
  naiveStrategy?: NaiveStrategy;
  compare?: { data: CompareResponse; strategy: NaiveStrategy };
}

const RUN_LABEL: Record<RunAction, string> = {
  hybrid: 'Running the Link-safe pipeline…',
  naive: 'Running the Baseline (assumed naive parser)…',
  compare: 'Comparing both pipelines…',
};

export default function App() {
  const toast = useToast();

  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [jd, setJd] = useState('');
  const [strategy, setStrategy] = useState<NaiveStrategy>('plain_text');

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);

  const [view, setView] = useState<ViewName>('upload');
  const [results, setResults] = useState<Results | null>(null);
  const [activeKey, setActiveKey] = useState<ResultKey>('hybrid');
  const [best, setBest] = useState<{ key: ResultKey; reason: string } | null>(null);
  const [showRaw, setShowRaw] = useState(false);
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  const [running, setRunning] = useState<RunAction | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const lastAction = useRef<RunAction>('hybrid');

  /* ---- health ---- */
  const checkBackend = useCallback(async () => {
    setChecking(true);
    try {
      setHealth(await getHealth());
      setHealthError(null);
    } catch (e) {
      setHealth(null);
      setHealthError(e instanceof Error ? e.message : 'Backend unreachable');
    } finally {
      setChecking(false);
    }
  }, []);
  useEffect(() => { void checkBackend(); }, [checkBackend]);

  /* ---- elapsed timer while running ---- */
  useEffect(() => {
    if (!running) return;
    setElapsed(0);
    const t = setInterval(() => setElapsed((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [running]);

  /* ---- file handling (DOCX + raster guard) ---- */
  const onFile = (f: File | null) => {
    if (!f) { setFile(null); setFileError(null); return; }
    const err = validateFile(f);
    setFileError(err);
    if (err) return;
    setFile(f);
    if (isDocx(f) && strategy === 'raster') setStrategy('plain_text');
  };
  const onStrategy = (s: NaiveStrategy) => {
    if (s === 'raster' && isDocx(file)) return;
    setStrategy(s);
  };

  /* ---- run ---- */
  const run = useCallback(async (action: RunAction) => {
    if (!file || !jd.trim()) return;
    const fileErr = validateFile(file);
    if (fileErr) { setFileError(fileErr); return; }

    const ctrl = new AbortController();
    abortRef.current = ctrl;
    lastAction.current = action;
    const sig = `${file.name}:${file.size}:${file.lastModified}:${jd.trim()}`;
    const base = (prev: Results | null): Results => (prev && prev.sig === sig ? prev : { sig });

    setRunning(action);
    setError(null);
    setBest(null);
    try {
      if (action === 'hybrid') {
        const d = await tailor(file, jd, 'hybrid_link_safe', strategy, ctrl.signal);
        setResults((p) => ({ ...base(p), hybrid: d }));
        setActiveKey('hybrid');
        setView('result');
      } else if (action === 'naive') {
        const d = await tailor(file, jd, 'naive_broken', strategy, ctrl.signal);
        setResults((p) => ({ ...base(p), naive: d, naiveStrategy: strategy }));
        setActiveKey('naive');
        setView('result');
      } else {
        const d = await compare(file, jd, strategy, ctrl.signal);
        setResults((p) => ({
          ...base(p),
          hybrid: d.hybrid_result,
          naive: d.naive_result,
          naiveStrategy: strategy,
          compare: { data: d, strategy },
        }));
        setView('compare');
      }
      setShowRaw(false);
    } catch (e) {
      if (e instanceof ApiError && e.cancelled) toast('Run cancelled');
      else setError(e instanceof Error ? e.message : 'Something went wrong.');
    } finally {
      setRunning(null);
      abortRef.current = null;
    }
  }, [file, jd, strategy, toast]);

  /* ---- best result ---- */
  const candidates = useMemo<Candidate[]>(() => {
    const c: Candidate[] = [];
    if (results?.hybrid) c.push({ key: 'hybrid', data: results.hybrid });
    if (results?.naive) c.push({ key: 'naive', data: results.naive });
    return c;
  }, [results]);
  const bestPick = useMemo(() => pickBest(candidates), [candidates]);

  const useBest = () => {
    if (!bestPick) return;
    setBest(bestPick);
    setActiveKey(bestPick.key);
    setView('result');
    toast(`Showing best result: ${KEY_LABEL[bestPick.key]}`);
  };

  /* ---- exports ---- */
  const active = results?.[activeKey];
  const copy = async (text: string, what: string) =>
    toast((await copyText(text)) ? `${what} copied` : `Could not copy ${what}`);

  const busy = running !== null;
  const canRun = !!file && !!jd.trim() && !busy;

  const demo = health?.llm_backend === 'mock';

  return (
    <div className="min-h-screen">
      {/* ---------- Nav ---------- */}
      <header className="no-print border-b border-line">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-3 px-5 py-4">
          <div className="flex items-center gap-2.5">
            <span className="grid h-8 w-8 place-items-center rounded-lg bg-accent" aria-hidden>
              <svg width="18" height="18" viewBox="0 0 18 18"><g fill="#231a14"><circle cx="3.5" cy="9" r="1.7" /><circle cx="9" cy="9" r="1.7" /><circle cx="14.5" cy="9" r="1.7" /></g></svg>
            </span>
            <span className="font-serif text-2xl">Resume Parse</span>
          </div>
          <nav aria-label="Views" className="flex items-center gap-5 text-[15px]">
            {([
              ['upload', 'Upload', true],
              ['result', 'Result', !!active || !!results?.hybrid || !!results?.naive],
              ['compare', 'Compare', !!results?.compare],
            ] as const).map(([v, label, enabled]) => (
              <button
                key={v}
                type="button"
                disabled={!enabled}
                onClick={() => setView(v)}
                className={cx(
                  'transition-colors disabled:cursor-not-allowed disabled:opacity-40',
                  view === v ? 'font-semibold text-ink' : 'text-ink-2 hover:text-ink',
                )}
              >
                {label}
              </button>
            ))}
          </nav>
          <div className="flex flex-wrap items-center gap-2">
            {health && (
              <Badge tone="ok"><span className="h-1.5 w-1.5 rounded-full bg-ok" /> {health.status} · llm: {health.llm_backend}</Badge>
            )}
            {healthError && <Badge tone="danger">Backend unreachable</Badge>}
            <Button variant="primary" className="!px-4 !py-2 text-sm" onClick={checkBackend} disabled={checking}>
              {checking ? 'Checking…' : 'Check backend'}
            </Button>
          </div>
        </div>
      </header>

      <main className="app-main print-reset mx-auto max-w-6xl px-5 py-8">
        {demo && (
          <div className="no-print mb-5 flex items-center gap-2 rounded-lg border border-warn/25 bg-warn-soft px-4 py-2.5 text-sm text-warn">
            <IconAlert /> Demo mode: no LLM key, tailoring is keyword re-ordering only
          </div>
        )}
        {healthError && (
          <p className="no-print mb-5 text-sm text-danger">{healthError} (expected at {API_BASE_URL})</p>
        )}

        {/* ---------- Running ---------- */}
        {running && (
          <Card className="no-print mb-6" >
            <div role="status" className="flex flex-wrap items-center justify-between gap-4">
              <div className="flex items-center gap-3">
                <span className="inline-flex items-center gap-2 rounded-lg border border-line px-3 py-1.5 text-sm text-ink-2">
                  <span className="h-2 w-2 animate-pulse rounded-full bg-accent" /> {RUN_LABEL[running]}
                </span>
                <span className="text-sm text-ink-3">{elapsed}s · can take up to a minute with a real LLM</span>
              </div>
              <Button onClick={() => abortRef.current?.abort()}>Cancel</Button>
            </div>
            <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-muted">
              <div className="h-full w-1/4 rounded-full bg-accent" style={{ animation: 'el-indeterminate 1.4s ease-in-out infinite' }} />
            </div>
          </Card>
        )}

        {/* ---------- Error ---------- */}
        {error && (
          <div role="alert" className="no-print mb-6 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-danger/30 bg-danger-soft px-4 py-3 text-sm text-danger">
            <span className="flex items-center gap-2"><IconAlert /> {error}</span>
            <span className="flex gap-2">
              <Button onClick={() => void run(lastAction.current)} disabled={!canRun}>Retry</Button>
              <Button variant="ghost" onClick={() => setError(null)}>Dismiss</Button>
            </span>
          </div>
        )}

        {/* ---------- Upload / Home ---------- */}
        {view === 'upload' && (
          <div className="no-print">
            <section className="mb-8 max-w-3xl">
              <h1 className="font-serif text-5xl leading-[1.05] sm:text-6xl">
                Hi Gaurav, <em>welcome.</em>
              </h1>
              <p className="mt-5 text-lg leading-relaxed text-ink-2">
                I’ve fixed the URL mismatch: every hyperlink in a resume now stays attached to the project it belongs to.
                One note: the <code className="rounded bg-muted px-1 text-base">naive_broken</code> pipeline is my own assumption of how
                a typical resume parser behaves. I don’t know what the team actually uses, so treat that comparison as illustrative.
              </p>
            </section>

            <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
              <UploadPanel
                file={file} fileError={fileError} onFile={onFile}
                jd={jd} onJd={setJd} strategy={strategy} onStrategy={onStrategy}
              />
              <Card className="space-y-3 lg:sticky lg:top-6">
                <h2 className="font-serif text-xl">Run</h2>
                <Button variant="primary" className="w-full" disabled={!canRun} onClick={() => void run('hybrid')}>
                  Run link-safe pipeline →
                </Button>
                <Button className="w-full" disabled={!canRun} onClick={() => void run('naive')}>
                  Run baseline pipeline
                </Button>
                <Button className="w-full" disabled={!canRun} onClick={() => void run('compare')}>
                  Compare both
                </Button>
                <Button className="w-full" disabled={!bestPick || busy} onClick={useBest}>
                  <IconCheck /> Use best result
                </Button>
                {!canRun && !busy && <p className="text-xs text-ink-3">Add a resume and a job description to enable the run buttons.</p>}
                <p className="border-t border-line pt-3 text-xs text-ink-3">
                  Baseline = <strong className="font-medium">Baseline (assumed naive parser)</strong>. {BASELINE_CAVEAT}
                </p>
              </Card>
            </div>
          </div>
        )}

        {/* ---------- Single result ---------- */}
        {view === 'result' && active && results && (
          <div>
            <div className="no-print mb-5 flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-3">
                <Segmented
                  label="Result"
                  value={activeKey}
                  onChange={(k) => { setActiveKey(k); setShowRaw(false); }}
                  options={[
                    { value: 'hybrid', label: KEY_LABEL.hybrid, disabled: !results.hybrid },
                    { value: 'naive', label: KEY_LABEL.naive, disabled: !results.naive },
                  ]}
                />
                {best?.key === activeKey && <Badge tone="dark"><IconCheck width={12} height={12} /> Best Result</Badge>}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button onClick={useBest} disabled={!bestPick || busy}>Use best result</Button>
                <Button onClick={() => window.print()}><IconDownload /> Download PDF</Button>
                <Button onClick={() => void copy(active.tailored_markdown, 'Markdown')}>Copy Markdown</Button>
                <Button onClick={() => void copy(JSON.stringify(active, null, 2), 'JSON')}>Copy JSON</Button>
                <Button variant="ghost" onClick={() => setShowRaw((s) => !s)} aria-pressed={showRaw}>
                  {showRaw ? 'Hide raw JSON' : 'Show raw JSON'}
                </Button>
              </div>
            </div>

            {best && (
              <p className="no-print mb-4 rounded-lg border border-line bg-surface px-4 py-2.5 text-sm text-ink-2">
                <strong className="font-medium text-ink">Why this result: </strong>{best.reason}
              </p>
            )}
            {activeKey === 'naive' && (
              <p className="no-print mb-4 text-sm text-ink-3">
                <strong className="font-medium text-ink-2">{KEY_LABEL.naive}</strong>
                {results.naiveStrategy && <> · {STRATEGY_OPTIONS.find((o) => o.value === results.naiveStrategy)?.label}</>}. {BASELINE_CAVEAT}
              </p>
            )}

            <div className="print-reset grid items-start gap-6 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
              <ResumeSheet
                resume={active.tailored_resume}
                printTarget
                hoveredId={hoveredId}
                onHover={setHoveredId}
              />
              <aside className="no-print">
                <LinkAudit data={active} hoveredId={hoveredId} onHover={setHoveredId} />
              </aside>
            </div>

            {showRaw && (
              <pre className="no-print mt-6 max-h-[28rem] overflow-auto rounded-lg border border-line bg-surface p-4 text-xs leading-relaxed">
                {JSON.stringify(active, null, 2)}
              </pre>
            )}
          </div>
        )}

        {/* ---------- Compare ---------- */}
        {view === 'compare' && results?.compare && (
          <div className="no-print">
            <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
              <h1 className="font-serif text-3xl">Compare pipelines</h1>
              <Button onClick={useBest} disabled={!bestPick || busy}><IconCheck /> Use best result</Button>
            </div>
            <CompareView
              data={results.compare.data}
              strategy={results.compare.strategy}
              onOpen={(k) => { setActiveKey(k); setView('result'); setShowRaw(false); }}
            />
          </div>
        )}

        {view !== 'upload' && !running && (
          <div className="no-print mt-8">
            <Button variant="ghost" onClick={() => setView('upload')}>← Back to upload</Button>
          </div>
        )}
      </main>
    </div>
  );
}
