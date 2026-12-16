"""Deterministic Markdown résumé parser + stub tailoring.

Used (a) by the mock LLM backend and (b) by the pipelines to derive the *deterministic*
ownership of every link from the link-hydrated Markdown (the audit oracle).
"""

from __future__ import annotations

import re

from app.schemas.resume import Experience, ParsedResume, Project, ProjectLink

LINK_RE = re.compile(r"\[(?P<label>(?:[^\[\]\\]|\\.)*)\]\((?:<(?P<u1>[^>]*)>|(?P<u2>[^)\s]*))\)")
BULLET_RE = re.compile(r"^(?:[•●▪■◦‣∙·]\s*|[-*–]\s+)")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_MONTH = r"(?:[A-Z][a-z]{2,8}\.?\s+)?"
DATE_RE = re.compile(
    rf"{_MONTH}\d{{4}}\s*(?:[-–—]|to)\s*(?:{_MONTH}\d{{4}}|[Pp]resent|[Cc]urrent|[Nn]ow)"
)
GENERIC_LABEL_RE = re.compile(
    r"^(?:view on )?(?:github|gitlab|live demo|demo|live|code|source(?: code)?|repo|repository|"
    r"website|site|link|paper|video|app)$",
    re.I,
)
_KNOWN_HEADINGS = {
    "experience", "work experience", "professional experience", "employment", "projects",
    "personal projects", "selected projects", "skills", "technical skills", "education",
    "summary", "profile", "certifications", "awards", "publications", "interests",
    "languages", "objective", "achievements", "activities",
}  # fmt: skip
_ROLE_WORDS = re.compile(
    r"engineer|developer|manager|intern|analyst|scientist|designer|lead|architect|consultant",
    re.I,
)
_STOP = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "you",
    "your",
    "our",
    "are",
    "will",
    "have",
    "has",
    "from",
    "experience",
    "years",
    "work",
    "team",
    "ability",
    "strong",
    "skills",
    "working",
    "must",
    "should",
    "able",
    "using",
    "use",
    "not",
    "but",
    "all",
    "any",
    "can",
}


def _unescape(label: str) -> str:
    return re.sub(r"\\([\[\]])", r"\1", label)


def md_links(text: str) -> list[tuple[str, str]]:
    """All ``(label, url)`` pairs of inline Markdown links in ``text``."""
    return [
        (_unescape(m.group("label")), m.group("u1") if m.group("u1") is not None else m.group("u2"))
        for m in LINK_RE.finditer(text)
    ]


def _plain(text: str) -> str:
    out = LINK_RE.sub(lambda m: _unescape(m.group("label")), text)
    return out.replace("**", "").replace("__", "").strip()


def _classify(title: str) -> str:
    t = title.lower()
    if "project" in t:
        return "projects"
    if any(k in t for k in ("experience", "employment", "work history", "internship")):
        return "experience"
    if "skill" in t or "technolog" in t:
        return "skills"
    return "other"


def _parse_experience_header(plain: str) -> Experience:
    m = DATE_RE.search(plain)
    duration = m.group(0).strip() if m else ""
    rest = f"{plain[: m.start()]} {plain[m.end() :]}" if m else plain
    parts = [p.strip(" ,()") for p in re.split(r"\s*[|—–·@]\s*|\s+at\s+", rest)]
    parts = [p for p in parts if p]
    company = parts[0] if parts else plain
    role = parts[1] if len(parts) > 1 else ""
    if role and _ROLE_WORDS.search(company) and not _ROLE_WORDS.search(role):
        company, role = role, company
    return Experience(company=company, role=role, duration=duration, bullets=[])


def _mk_links(pairs: list[tuple[str, str]], context: str) -> list[ProjectLink]:
    ctx = context[:160] or None
    return [ProjectLink(label=lbl or url, url=url, anchor_context=ctx) for lbl, url in pairs]


def parse_markdown_resume(markdown: str) -> ParsedResume:
    """Heuristically parse (link-hydrated) Markdown/plain-text into :class:`ParsedResume`."""
    name = ""
    email: str | None = None
    globals_: list[ProjectLink] = []
    experiences: list[Experience] = []
    projects: list[Project] = []
    skills: list[str] = []
    section = "header"
    cur_exp: Experience | None = None
    cur_proj: Project | None = None
    prev_bullet: list[str] | None = None

    def new_project(title: str, links: list[ProjectLink]) -> Project:
        proj = Project(project_id=f"proj_{len(projects) + 1}", title=title, bullets=[], links=links)
        projects.append(proj)
        return proj

    for raw in markdown.splitlines():
        line = raw.strip()
        if not line or line == "---":
            continue
        hm = re.match(r"^(#{1,6})\s+(.*)$", line)
        level = len(hm.group(1)) if hm else 0
        body = hm.group(2) if hm else line
        bm = BULLET_RE.match(body) if not hm else None
        is_bullet = bool(bm)
        if bm:
            body = body[bm.end() :]
        pairs = md_links(body)
        plain = _plain(body)
        if not name:
            name = plain
            globals_ += _mk_links(pairs, plain)
            continue
        if level in (1, 2) or (
            not is_bullet
            and len(plain.split()) <= 4
            and plain.strip(": ").lower() in _KNOWN_HEADINGS
        ):
            section = _classify(plain)
            cur_exp = cur_proj = None
            prev_bullet = None
            continue
        if email is None:
            em = EMAIL_RE.search(plain) or next(
                (
                    EMAIL_RE.search(u.removeprefix("mailto:"))
                    for _, u in pairs
                    if u.startswith("mailto:")
                ),
                None,
            )
            email = em.group(0) if em else None
        if section != "projects":
            globals_ += _mk_links(pairs, plain)
        if (
            section in ("experience", "projects")
            and not is_bullet
            and prev_bullet is not None
            and plain[:1].islower()
        ):
            prev_bullet[-1] += " " + plain  # wrapped bullet line
            continue
        if section == "experience":
            if is_bullet:
                if cur_exp:
                    cur_exp.bullets.append(plain)
                    prev_bullet = cur_exp.bullets
            else:
                prev_bullet = None
                if cur_exp is None or DATE_RE.search(plain) or cur_exp.bullets:
                    cur_exp = _parse_experience_header(plain)
                    experiences.append(cur_exp)
        elif section == "projects":
            if is_bullet:
                if cur_proj:
                    cur_proj.bullets.append(plain)
                    prev_bullet = cur_proj.bullets
                continue
            prev_bullet = None
            residue = LINK_RE.sub("", body)
            has_text = bool(re.search(r"[A-Za-z0-9]", residue))
            if not pairs and (
                GENERIC_LABEL_RE.match(plain) or not re.search(r"[A-Za-z0-9]", plain)
            ):
                continue  # bare label / separator left over from a flattened link line
            links = _mk_links(pairs, plain)
            if pairs and not has_text:
                standalone = len(pairs) == 1 and not GENERIC_LABEL_RE.match(pairs[0][0])
                if cur_proj is None or (cur_proj.bullets and standalone):
                    cur_proj = new_project(pairs[0][0], links)
                else:
                    cur_proj.links += links
            else:
                title = re.split(r"\s+[|—–·]\s+", residue.replace("**", "").strip(" |—–-·,:"))[0]
                cur_proj = new_project(title.strip() or plain, links)
        elif section == "skills":
            tail = plain.split(":", 1)[1] if ":" in plain else plain
            skills += [s.strip() for s in re.split(r"[,;|•·]", tail) if s.strip()]

    seen: set[tuple[str, str]] = set()
    unique_globals = []
    for gl in globals_:
        if (gl.label, gl.url) not in seen:
            seen.add((gl.label, gl.url))
            unique_globals.append(gl)
    return ParsedResume(
        full_name=name or "Unknown",
        email=email,
        global_links=unique_globals,
        experience=experiences,
        projects=projects,
        skills=list(dict.fromkeys(skills)),
    )


def jd_keywords(job_description: str) -> set[str]:
    """Lower-cased content words of a job description."""
    return {
        w for w in re.findall(r"[a-z][a-z0-9+#.\-]{2,}", job_description.lower()) if w not in _STOP
    }


def heuristic_tailor(resume: ParsedResume, job_description: str) -> ParsedResume:
    """Stub tailoring: promote JD-relevant bullets and skills (never touches ids or links)."""
    kws = jd_keywords(job_description)

    def score(text: str) -> int:
        return len(set(re.findall(r"[a-z][a-z0-9+#.\-]{2,}", text.lower())) & kws)

    out = resume.model_copy(deep=True)
    for exp in out.experience:
        exp.bullets.sort(key=lambda b: -score(b))
    for proj in out.projects:
        proj.bullets.sort(key=lambda b: -score(b))
    out.skills.sort(key=lambda s: -score(s))
    return out


def label_from_url(url: str) -> str:
    """Guess a link label from a bare URL (what a naive LLM must do)."""
    low = url.lower()
    if low.startswith("mailto:"):
        return "Email"
    for host, label in (("github.com", "GitHub"), ("linkedin.com", "LinkedIn")):
        if host in low:
            return label
    return "Link"
