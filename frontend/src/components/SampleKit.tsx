import { useState } from 'react';
import {
  SAMPLE_JD, SAMPLE_JD_META, SAMPLE_JD_TITLE, SAMPLE_RESUME_NAME, SAMPLE_RESUME_URL,
} from '../sampleData';
import { Button, useToast } from './ui';
import { IconFile } from './icons';

/** One-click sample resume + job description so nobody has to go hunting for inputs. */
export function SampleKit({
  onLoad,
  disabled,
}: {
  onLoad: (file: File, jd: string) => void;
  disabled?: boolean;
}) {
  const toast = useToast();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(SAMPLE_RESUME_URL);
      const blob = await res.blob();
      // In dev, a missing file falls back to index.html, so check the PDF magic bytes too.
      const isPdf = res.ok && (await blob.slice(0, 5).text()) === '%PDF-';
      if (!isPdf) throw new Error('missing');
      onLoad(new File([blob], SAMPLE_RESUME_NAME, { type: 'application/pdf' }), SAMPLE_JD);
      toast('Sample resume and job description loaded');
    } catch {
      setError('Sample resume not found. Put your PDF at frontend/public/sample/resume.pdf.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-3 rounded-lg border border-line bg-bg/60 p-4">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-serif text-lg">Sample kit</h3>
        <Button onClick={() => void load()} disabled={disabled || loading}>
          {loading ? 'Loading…' : 'Load sample'}
        </Button>
      </div>
      <div className="flex items-center gap-2 text-sm text-ink-2">
        <IconFile width={14} height={14} /> {SAMPLE_RESUME_NAME}
      </div>
      <div>
        <p className="text-sm font-medium">{SAMPLE_JD_TITLE}</p>
        <p className="text-xs text-ink-3">{SAMPLE_JD_META}</p>
        <details className="mt-1 text-xs text-ink-2">
          <summary className="cursor-pointer select-none">Preview job description</summary>
          <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap font-sans leading-relaxed">{SAMPLE_JD}</pre>
        </details>
      </div>
      {error && <p role="alert" className="text-xs text-danger">{error}</p>}
    </div>
  );
}
