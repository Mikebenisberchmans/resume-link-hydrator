import type {
  CompareResponse,
  HealthResponse,
  NaiveStrategy,
  PipelineMode,
  TailorResponse,
} from './types';
import { isDocx } from './utils';

export const API_BASE_URL: string = (
  import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'
).replace(/\/+$/, '');

export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const CLIENT_TIMEOUT_MS = 180_000; // >= 120s: LLM calls (and compare) can be slow

const DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';

export class ApiError extends Error {
  readonly status?: number;
  readonly cancelled: boolean;
  constructor(message: string, opts: { status?: number; cancelled?: boolean } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = opts.status;
    this.cancelled = opts.cancelled ?? false;
  }
}

/** Client-side validation before submitting. Returns an error message or null. */
export function validateFile(file: File): string | null {
  const name = file.name.toLowerCase();
  const okExt = name.endsWith('.pdf') || name.endsWith('.docx');
  const okMime = !file.type || file.type === 'application/pdf' || file.type === DOCX_MIME;
  if (!okExt || !okMime) return 'Please upload a PDF or DOCX.';
  if (file.size === 0) return 'The file is empty.';
  if (file.size > MAX_FILE_BYTES) return 'File is too large (max 10 MB).';
  return null;
}

async function toApiError(res: Response): Promise<ApiError> {
  const body = (await res.json().catch(() => ({}))) as { detail?: unknown };
  const d = body.detail;
  const detail = Array.isArray(d)
    ? d.map((e: { msg?: string }) => e.msg ?? 'Invalid input').join('; ')
    : typeof d === 'string'
      ? d
      : res.statusText;
  switch (res.status) {
    case 400: return new ApiError('The file is empty.', { status: 400 });
    case 413: return new ApiError('File is too large (max 10 MB).', { status: 413 });
    case 415: return new ApiError('Please upload a PDF or DOCX.', { status: 415 });
    case 422: return new ApiError(`422: ${detail}`, { status: 422 });
    case 502: return new ApiError('The AI service failed. Please try again.', { status: 502 });
    default: return new ApiError(`${res.status}: ${detail}`, { status: res.status });
  }
}

async function request<T>(path: string, init: RequestInit, userSignal?: AbortSignal): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;
  const onUserAbort = () => controller.abort();
  userSignal?.addEventListener('abort', onUserAbort);
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, CLIENT_TIMEOUT_MS);

  try {
    const res = await fetch(`${API_BASE_URL}${path}`, { ...init, signal: controller.signal });
    if (!res.ok) throw await toApiError(res);
    return (await res.json()) as T;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    if (err instanceof DOMException && err.name === 'AbortError') {
      if (timedOut) {
        throw new ApiError(`The request timed out after ${CLIENT_TIMEOUT_MS / 1000} seconds. Please try again.`);
      }
      throw new ApiError('Cancelled.', { cancelled: true });
    }
    throw new ApiError(`Could not reach the backend at ${API_BASE_URL}. Is it running?`);
  } finally {
    clearTimeout(timer);
    userSignal?.removeEventListener('abort', onUserAbort);
  }
}

// Never set Content-Type manually: the browser adds the multipart boundary.
function buildForm(file: File, jobDescription: string, extra: Record<string, string> = {}): FormData {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('job_description', jobDescription);
  for (const [k, v] of Object.entries(extra)) fd.append(k, v);
  return fd;
}

/** Defensive: raster is PDF-only, so never send it for a DOCX. */
const safeStrategy = (file: File, s: NaiveStrategy): NaiveStrategy =>
  isDocx(file) && s === 'raster' ? 'plain_text' : s;

export const getHealth = (signal?: AbortSignal) =>
  request<HealthResponse>('/health', { method: 'GET' }, signal);

export function tailor(
  file: File,
  jobDescription: string,
  mode: PipelineMode,
  strategy: NaiveStrategy,
  signal?: AbortSignal,
) {
  const extra: Record<string, string> = { pipeline_mode: mode };
  if (mode === 'naive_broken') extra.naive_strategy = safeStrategy(file, strategy);
  return request<TailorResponse>(
    '/api/v1/resume/tailor',
    { method: 'POST', body: buildForm(file, jobDescription, extra) },
    signal,
  );
}

export function compare(file: File, jobDescription: string, strategy: NaiveStrategy, signal?: AbortSignal) {
  return request<CompareResponse>(
    '/api/v1/resume/compare',
    { method: 'POST', body: buildForm(file, jobDescription, { naive_strategy: safeStrategy(file, strategy) }) },
    signal,
  );
}
