export type PipelineMode = 'hybrid_link_safe' | 'naive_broken';
export type NaiveStrategy = 'plain_text' | 'flat_url_list' | 'raster';
export type LlmBackend = 'mock' | 'openai' | 'gemini';

export interface ProjectLink {
  label: string;
  url: string;
  anchor_context: string | null;
}

export interface Project {
  project_id: string;
  title: string;
  bullets: string[];
  links: ProjectLink[];
}

export interface Experience {
  company: string;
  role: string;
  duration: string;
  bullets: string[];
}

export interface ParsedResume {
  full_name: string;
  email: string | null;
  global_links: ProjectLink[];
  experience: Experience[];
  projects: Project[];
  skills: string[];
}

export interface PipelineDiagnostics {
  pipeline_mode: string;
  extracted_uri_count: number;
  preserved_uri_count: number;
  dropped_uris: string[];
  misaligned_uris: string[];
  hallucinated_uris: string[];
}

export interface TailorResponse {
  tailored_resume: ParsedResume;
  tailored_markdown: string;
  diagnostics: PipelineDiagnostics;
}

export interface RecoveredLink {
  url: string;
  label: string;
  project_title: string | null; // null = header/contact link
}

export interface DiffSummary {
  total_uris: number;
  hybrid_preserved: number;
  naive_preserved: number;
  hybrid_preservation_rate: number; // 0..1
  naive_preservation_rate: number; // 0..1
  recovered_uris: string[];
  recovered_links: RecoveredLink[];
  summary: string;
}

export interface CompareResponse {
  hybrid_result: TailorResponse;
  naive_result: TailorResponse;
  diff_summary: DiffSummary;
}

export interface HealthResponse {
  status: string;
  llm_backend: LlmBackend;
}

/* UI-only types */
export type ResultKey = 'hybrid' | 'naive';
export type ViewName = 'upload' | 'result' | 'compare';
export type RunAction = 'hybrid' | 'naive' | 'compare';
