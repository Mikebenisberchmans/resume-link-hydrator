import type { ParsedResume, ProjectLink } from '../types';
import { cx, mailtoAddress, safeHref } from '../utils';
import { IconExternal } from './icons';

function SectionHeading({ title }: { title: string }) {
  return (
    <div className="mb-1.5 mt-4 flex items-center gap-3">
      <span className="h-px w-32 shrink-0 bg-ink sm:w-44" />
      <h2 className="text-[13px] font-normal">{title}</h2>
    </div>
  );
}

function LinkAnchor({ link }: { link: ProjectLink }) {
  const href = safeHref(link.url);
  const label = link.label?.trim() || link.url;
  if (!href) return <span>{label}</span>;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={link.url}
      className="inline-flex items-center gap-0.5 text-ink underline decoration-ink/30 underline-offset-2 hover:decoration-ink"
    >
      {label}
      <IconExternal width={10} height={10} />
    </a>
  );
}

export function ResumeSheet({
  resume,
  hoveredId = null,
  onHover,
  printTarget = false,
  className,
}: {
  resume: ParsedResume;
  hoveredId?: string | null;
  onHover?: (id: string | null) => void;
  printTarget?: boolean;
  className?: string;
}) {
  const email = resume.email?.trim() || null;
  // Email dedupe: if global_links already has the mailto: link, don't repeat the email string.
  const emailInLinks =
    !!email && resume.global_links.some((l) => mailtoAddress(l.url) === email.toLowerCase());

  const contact: Array<{ key: string; node: React.ReactNode }> = [];
  if (email && !emailInLinks) {
    contact.push({
      key: 'email',
      node: (
        <a href={`mailto:${email}`} className="underline decoration-ink/30 underline-offset-2 hover:decoration-ink">
          {email}
        </a>
      ),
    });
  }
  resume.global_links.forEach((l, i) => contact.push({ key: `g${i}`, node: <LinkAnchor link={l} /> }));

  const isEmpty =
    !resume.full_name.trim() &&
    contact.length === 0 &&
    resume.experience.length === 0 &&
    resume.projects.length === 0 &&
    resume.skills.length === 0;

  return (
    <article
      aria-label="Tailored resume"
      className={cx(
        'resume-sheet w-full overflow-hidden rounded-lg border border-line bg-surface p-5 text-[12px] leading-[1.45] text-ink shadow-card sm:p-8',
        printTarget && 'print-target',
        className,
      )}
    >
      {isEmpty && <p className="text-ink-3">The backend returned an empty resume.</p>}

      {resume.full_name.trim() && <h1 className="text-[20px] font-normal uppercase tracking-wide">{resume.full_name}</h1>}

      {contact.length > 0 && (
        <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11.5px]">
          {contact.map((c, i) => (
            <span key={c.key} className="inline-flex items-center gap-2">
              {i > 0 && <span className="text-ink-3" aria-hidden>|</span>}
              {c.node}
            </span>
          ))}
        </p>
      )}

      {resume.experience.length > 0 && (
        <>
          <SectionHeading title="Experience" />
          <div className="space-y-2.5">
            {resume.experience.map((x, i) => {
              const head = [x.role, x.company].filter((s) => s.trim());
              return (
                <div key={`${x.company}-${x.role}-${i}`}>
                  <div className="flex flex-wrap items-baseline justify-between gap-x-4">
                    <p>
                      {head.map((h, j) => (
                        <span key={j}>
                          {j > 0 && <span className="text-ink-3"> | </span>}
                          {j === 0 ? <strong className="font-semibold">{h}</strong> : h}
                        </span>
                      ))}
                    </p>
                    {x.duration.trim() && <span className="shrink-0 text-ink-2">{x.duration}</span>}
                  </div>
                  {x.bullets.length > 0 && (
                    <ul className="mt-0.5 list-disc space-y-0.5 pl-5 marker:text-ink-3">
                      {x.bullets.map((b, j) => <li key={j}>{b}</li>)}
                    </ul>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}

      {resume.projects.length > 0 && (
        <>
          <SectionHeading title="Projects" />
          <div className="space-y-2">
            {resume.projects.map((p, i) => (
              <div
                key={`${p.project_id}-${i}`}
                data-project-id={p.project_id}
                onMouseEnter={() => onHover?.(p.project_id)}
                onMouseLeave={() => onHover?.(null)}
                className={cx(
                  '-mx-2 rounded-md px-2 py-1 transition-colors',
                  hoveredId === p.project_id && 'bg-accent-soft print:bg-transparent',
                )}
              >
                {p.title.trim() && <p className="font-semibold">{p.title}</p>}
                {p.links.length > 0 && (
                  <p className="mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5 text-[11px]">
                    {p.links.map((l, j) => <LinkAnchor key={`${l.url}-${j}`} link={l} />)}
                  </p>
                )}
                {p.bullets.length > 0 && (
                  <ul className="mt-0.5 list-disc space-y-0.5 pl-5 marker:text-ink-3">
                    {p.bullets.map((b, j) => <li key={j}>{b}</li>)}
                  </ul>
                )}
              </div>
            ))}
          </div>
        </>
      )}

      {resume.skills.length > 0 && (
        <>
          <SectionHeading title="Skills" />
          <p>{resume.skills.join(', ')}</p>
        </>
      )}
    </article>
  );
}
