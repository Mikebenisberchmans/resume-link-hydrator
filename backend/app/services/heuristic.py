"""Deterministic Markdown résumé parser + stub tailoring.

Used (a) by the mock LLM backend and (b) by the pipelines to derive the *deterministic*
ownership of every link from the link-hydrated Markdown (the audit oracle).
"""

from __future__ import annotations

import re

from app.schemas.resume import Experience, JobProfile, ParsedResume, Project, ProjectLink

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


_TECH: list[tuple[str, str]] = [
    ("Python", r"python"), ("Docker", r"docker"), ("PyTorch", r"py\s?torch"),
    ("TensorFlow", r"tensor\s?flow"), ("Kubernetes", r"kubernetes|k8s"),
    ("AWS", r"aws|amazon web services"), ("GCP", r"gcp|google cloud"), ("Azure", r"azure"),
    ("FastAPI", r"fast\s?api"), ("Django", r"django"), ("Flask", r"flask"),
    ("React", r"react(?:\.?js)?"), ("TypeScript", r"typescript"), ("JavaScript", r"javascript"),
    ("Node.js", r"node\.?js"), ("SQL", r"sql"), ("PostgreSQL", r"postgres(?:ql)?"),
    ("MongoDB", r"mongo(?:db)?"), ("Redis", r"redis"), ("Kafka", r"kafka"), ("Spark", r"spark"),
    ("Git", r"git"), ("CI/CD", r"ci\s*/\s*cd"), ("Linux", r"linux"),
    ("LLMs", r"llms?|large language models?"), ("RAG", r"rag|retrieval[- ]augmented"),
    ("NLP", r"nlp|natural language processing"), ("Machine Learning", r"machine learning|ml"),
    ("Deep Learning", r"deep learning"), ("Pandas", r"pandas"), ("NumPy", r"numpy"),
    ("scikit-learn", r"scikit[- ]learn|sklearn"), ("Java", r"java"), ("Golang", r"golang"),
    ("Rust", r"rust"), ("C++", r"c\+\+"), ("REST APIs", r"rest(?:ful)?\s+apis?"),
    ("GraphQL", r"graphql"), ("Terraform", r"terraform"), ("MLOps", r"mlops"),
    ("Hugging Face", r"hugging\s?face"), ("Airflow", r"airflow"),
    ("Computer Vision", r"computer vision"),
]  # fmt: skip
_TECH_RE = [
    (name, re.compile(rf"(?<![A-Za-z0-9+#]){pat}(?![A-Za-z0-9+#])", re.I)) for name, pat in _TECH
]
_NICE_RE = re.compile(
    r"nice to have|preferred|bonus|a plus|good to have|optional|familiarity|exposure to", re.I
)


def heuristic_job_profile(job_description: str) -> JobProfile:
    """Offline JD -> canonical skills (Python, Docker, PyTorch, ...). Also the LLM fallback."""
    must: dict[str, int] = {}
    nice: dict[str, int] = {}
    offset = 0
    for chunk in re.split(r"(?<=[.;!?])\s+|\n", job_description):
        is_nice = bool(_NICE_RE.search(chunk))
        for name, rx in _TECH_RE:
            m = rx.search(chunk)
            if m:
                (nice if is_nice else must).setdefault(name, offset + m.start())
        offset += len(chunk) + 1
    nice = {k: v for k, v in nice.items() if k not in must}
    must_l = sorted(must, key=lambda k: must[k])
    nice_l = sorted(nice, key=lambda k: nice[k])
    keywords = [*must_l, *nice_l]
    if len(keywords) < 3:  # no known tech vocabulary: fall back to frequent content words
        freq: dict[str, int] = {}
        for w in re.findall(r"[a-z][a-z0-9+#.\-]{2,}", job_description.lower()):
            if w not in _STOP:
                freq[w] = freq.get(w, 0) + 1
        keywords += [w for w, _ in sorted(freq.items(), key=lambda kv: -kv[1])[:12]]
    lines = [ln.strip() for ln in job_description.splitlines() if ln.strip()]
    title = lines[0] if lines and len(lines[0]) <= 80 and not lines[0].endswith(".") else None
    resp = [BULLET_RE.sub("", ln)[:140] for ln in lines if BULLET_RE.match(ln)][:6]
    return JobProfile(
        role_title=title,
        must_have=must_l,
        nice_to_have=nice_l,
        responsibilities=resp,
        keywords=list(dict.fromkeys(keywords))[:25],
    )


def heuristic_tailor(resume: ParsedResume, profile: JobProfile) -> ParsedResume:
    """Stub tailoring: promote bullets/skills that mention the profile's skills.

    Never touches project ids or links.
    """
    weights: dict[str, int] = dict.fromkeys(profile.keywords, 1)
    weights.update(dict.fromkeys(profile.must_have, 2))
    patterns = [
        (re.compile(rf"(?<![A-Za-z0-9+#]){re.escape(k)}(?![A-Za-z0-9+#])", re.I), w)
        for k, w in weights.items()
    ]

    def score(text: str) -> int:
        return sum(w for rx, w in patterns if rx.search(text))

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
