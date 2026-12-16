import { useRef, useState } from 'react';
import type { NaiveStrategy } from '../types';
import { STRATEGY_OPTIONS, cx, formatBytes, isDocx } from '../utils';
import { Card } from './ui';
import { IconFile, IconUpload, IconX } from './icons';

function DropZone({ file, onFile, error }: { file: File | null; onFile: (f: File | null) => void; error: string | null }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const pick = () => inputRef.current?.click();

  return (
    <div>
      <div
        role="button"
        tabIndex={0}
        aria-label="Upload resume (PDF or DOCX)"
        onClick={pick}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } }}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          const f = e.dataTransfer.files?.[0];
          if (f) onFile(f);
        }}
        className={cx(
          'flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-4 py-8 text-center transition-colors',
          'outline-none focus-visible:border-accent-deep',
          over ? 'border-accent bg-accent-soft' : 'border-line-strong bg-bg/60 hover:bg-bg',
        )}
      >
        <IconUpload width={22} height={22} className="text-ink-2" />
        <p className="text-sm font-medium">Drop your resume here, or click to browse</p>
        <p className="text-xs text-ink-3">PDF or DOCX · up to 10 MB</p>
        <input
          ref={inputRef}
          type="file"
          hidden
          accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) onFile(f);
            e.target.value = '';
          }}
        />
      </div>

      {file && (
        <div className="mt-3 flex items-center justify-between gap-3 rounded-lg border border-line bg-surface px-3 py-2.5">
          <div className="flex min-w-0 items-center gap-3">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-md bg-muted text-ink-2"><IconFile /></span>
            <div className="min-w-0">
              <p className="truncate text-sm font-medium">{file.name}</p>
              <p className="text-xs text-ink-3">{isDocx(file) ? 'DOCX' : 'PDF'} · {formatBytes(file.size)}</p>
            </div>
          </div>
          <button type="button" aria-label="Remove file" onClick={() => onFile(null)} className="rounded-md p-1.5 text-ink-2 hover:bg-muted hover:text-ink">
            <IconX />
          </button>
        </div>
      )}
      {error && <p role="alert" className="mt-2 text-sm text-danger">{error}</p>}
    </div>
  );
}

export function UploadPanel({
  file,
  fileError,
  onFile,
  jd,
  onJd,
  strategy,
  onStrategy,
}: {
  file: File | null;
  fileError: string | null;
  onFile: (f: File | null) => void;
  jd: string;
  onJd: (v: string) => void;
  strategy: NaiveStrategy;
  onStrategy: (s: NaiveStrategy) => void;
}) {
  const docx = isDocx(file);
  const current = STRATEGY_OPTIONS.find((o) => o.value === strategy);
  const label = 'mb-1.5 block text-sm font-medium';
  const field = 'w-full rounded-md border border-line-strong bg-surface px-3 py-2.5 text-sm text-ink outline-none placeholder:text-ink-3 focus:border-accent-deep';

  return (
    <Card className="space-y-5">
      <div>
        <span className={label}>1. Your resume</span>
        <DropZone file={file} onFile={onFile} error={fileError} />
      </div>

      <div>
        <label htmlFor="jd" className={label}>2. Job description</label>
        <textarea
          id="jd"
          rows={8}
          value={jd}
          onChange={(e) => onJd(e.target.value)}
          placeholder="Paste the job description here…"
          className={cx(field, 'resize-y')}
        />
      </div>

      <div>
        <label htmlFor="strategy" className={label}>3. Baseline strategy <span className="font-normal text-ink-3">(used for the Baseline result)</span></label>
        <select
          id="strategy"
          value={strategy}
          onChange={(e) => onStrategy(e.target.value as NaiveStrategy)}
          className={field}
        >
          {STRATEGY_OPTIONS.map((o) => (
            <option key={o.value} value={o.value} disabled={o.value === 'raster' && docx}>
              {o.label}
            </option>
          ))}
        </select>
        <p className="mt-1.5 text-xs text-ink-3">
          {current?.hint}
          {docx && ' Page images are disabled because a DOCX is selected.'}
        </p>
      </div>
    </Card>
  );
}
