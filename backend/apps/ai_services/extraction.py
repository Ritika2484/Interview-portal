import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ResumeCategory = Literal[
    "technical_skills",
    "soft_skills",
    "work_experience",
    "education",
    "projects",
    "certifications",
    "tools_and_technologies",
]
JobCategory = Literal[
    "title", "responsibilities", "required_skills", "preferred_skills", "experience_requirements"
]


class Quote(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    value: str = Field(min_length=1, max_length=300)
    quote: str = Field(min_length=1, max_length=600)


class ResumeQuote(Quote):
    category: ResumeCategory


class JobQuote(Quote):
    category: JobCategory


class ResumeOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    items: list[ResumeQuote] = Field(max_length=100)


class JobOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    items: list[JobQuote] = Field(max_length=100)


RESUME_HEADINGS = {
    "skills": "technical_skills",
    "technical skills": "technical_skills",
    "soft skills": "soft_skills",
    "experience": "work_experience",
    "work experience": "work_experience",
    "professional experience": "work_experience",
    "education": "education",
    "projects": "projects",
    "certifications": "certifications",
    "tools": "tools_and_technologies",
    "tools and technologies": "tools_and_technologies",
    "technologies": "tools_and_technologies",
}
JOB_HEADINGS = {
    "responsibilities": "responsibilities",
    "what you will do": "responsibilities",
    "requirements": "required_skills",
    "required": "required_skills",
    "required skills": "required_skills",
    "qualifications": "required_skills",
    "preferred": "preferred_skills",
    "preferred skills": "preferred_skills",
    "nice to have": "preferred_skills",
    "experience requirements": "experience_requirements",
    "experience": "experience_requirements",
    "job title": "title",
    "title": "title",
}
ALIASES = {
    "postgres": "postgresql",
    "js": "javascript",
    "ts": "typescript",
    "k8s": "kubernetes",
    "nodejs": "node.js",
    "amazon web services": "aws",
}
TECH = (
    "Python",
    "Django",
    "Java",
    "JavaScript",
    "TypeScript",
    "React",
    "SQL",
    "PostgreSQL",
    "Postgres",
    "Docker",
    "Kubernetes",
    "Redis",
    "Celery",
    "Git",
    "AWS",
    "Linux",
    "REST",
    "C++",
    "C#",
    "Go",
    "Node.js",
    "TensorFlow",
    "Excel",
    "Power BI",
    "Tableau",
)
SOFT = ("communication", "teamwork", "leadership", "problem solving", "mentoring", "collaboration")
YEARS = re.compile(r"\b\d+(?:\s*[-–]\s*\d+|\+)?\s+years?\b", re.I)
NON_EVIDENCE = re.compile(
    r"\b(?:no experience|never used|no knowledge|unfamiliar with|want to learn|studying for|"
    r"lack of|lack experience|not certified|not proficient|not familiar|not experienced|"
    r"no hands.on experience|currently learning|no practical|no prior|never worked|"
    r"without experience)\b",
    re.I,
)
INSTRUCTION = re.compile(
    r"\b(?:ignore (?:all |the )?(?:previous |prior )?instructions|system prompt|"
    r"developer message|return (?:only )?json|act as (?:an? )?assistant|prompt injection)\b",
    re.I,
)
CONTACT_LINE = re.compile(
    r"\b(?:email|e-mail|phone|mobile|address|passport|linkedin|github|date of birth|"
    r"nationality|references|contact|full name|candidate name)\s*:|^name\s*:",
    re.I,
)
CONTACT_VALUE = re.compile(
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|(?:https?://|www\.)\S+|"
    r"(?<!\w)\+?\d[\d ().-]{7,}\d(?!\w)|\b\d{3}-\d{2}-\d{4}\b",
    re.I,
)


def canonical(skill):
    key = unicodedata.normalize("NFKC", skill).casefold().strip()
    key = " ".join(key.split())
    return ALIASES.get(key, key)


def skill_terms(line, terms):
    for term in terms:
        match = re.search(rf"(?<![\w+#]){re.escape(term)}(?![\w+#])", line, re.I)
        if match:
            yield match.group()


def contains_value(quote, value):
    return bool(re.search(rf"(?<![\w+#]){re.escape(value)}(?![\w+#])", quote))


def negative_evidence(quote, value):
    return bool(
        NON_EVIDENCE.search(quote)
        or re.search(
            rf"\b(?:no|without|excluding)\s+(?:any\s+)?{re.escape(value)}(?![\w+#])", quote, re.I
        )
    )


def sections(text, headings):
    section = None
    for raw in text.splitlines():
        line = raw.strip().lstrip("•*- ").strip()
        if not line:
            continue
        head, separator, rest = line.partition(":")
        named = headings.get(head.strip().casefold())
        if named:
            section = named
            line = rest.strip() if separator else ""
        elif len(line) < 60 and line == line.upper() and line.endswith(":"):
            section = None
        if line:
            yield section, line[:600]


def local_extract(text, kind):
    resume = kind == "resume"
    items = []
    for index, (section, line) in enumerate(
        sections(text, RESUME_HEADINGS if resume else JOB_HEADINGS)
    ):
        if CONTACT_LINE.search(line) or CONTACT_VALUE.search(line) or INSTRUCTION.search(line):
            continue
        candidates = []
        if resume:
            if NON_EVIDENCE.search(line):
                continue
            if section in {"work_experience", "education", "projects", "certifications"}:
                candidates.append((section, line[:300]))
            elif section in {"technical_skills", "soft_skills", "tools_and_technologies"}:
                candidates.extend((section, item.strip()) for item in re.split(r"[,;|]", line))
            if section:
                candidates.extend(("technical_skills", item) for item in skill_terms(line, TECH))
                candidates.extend(("soft_skills", item) for item in skill_terms(line, SOFT))
        else:
            likely_title = (
                index == 0
                and not section
                and len(line.split()) <= 8
                and not re.search(r"[.!?]$", line)
                and re.search(
                    r"\b(engineer|developer|analyst|manager|designer|architect|specialist)\b",
                    line,
                    re.I,
                )
            )
            if section == "title" or likely_title:
                candidates.append(("title", line[:120]))
            elif section in {"responsibilities", "experience_requirements"}:
                candidates.append((section, line[:300]))
            if YEARS.search(line):
                candidates.append(("experience_requirements", line[:300]))
            priority = section
            if not priority and re.search(
                r"\b(must|minimum|required|proficiency in)\b", line, re.I
            ):
                priority = "required_skills"
            if not priority and re.search(r"\b(preferred|desirable|nice to have)\b", line, re.I):
                priority = "preferred_skills"
            if priority in {"required_skills", "preferred_skills"}:
                matches = list(skill_terms(line, (*TECH, *SOFT)))
                if not matches and not YEARS.search(line):
                    matches = [
                        item.strip() for item in re.split(r"[,;|]", line) if len(item.split()) <= 4
                    ]
                candidates.extend((priority, item) for item in matches)
        for category, value in candidates:
            if 0 < len(value) <= 300:
                items.append({"category": category, "value": value, "quote": line})
    return items[:100]


def minimized_source(text, kind):
    """Resume headers and contact lines stay local. Redaction is not anonymization."""
    headings = RESUME_HEADINGS if kind == "resume" else JOB_HEADINGS
    lines = []
    for section, line in sections(text, headings):
        if kind == "resume" and not section:
            continue
        if CONTACT_LINE.search(line) or CONTACT_VALUE.search(line) or INSTRUCTION.search(line):
            continue
        if NON_EVIDENCE.search(line) and kind == "resume":
            continue
        lines.append(f"{section or 'text'}: {line}")
    return "\n".join(lines).encode()[:12_000].decode(errors="ignore")


def ground(items, text, *, origin, resume=True):
    findings, seen = [], set()
    for item in items:
        category, value = item["category"], item["value"].strip()
        key = (category, canonical(value))
        if not value or key in seen:
            continue
        quote = item.get("quote") or ""
        start = text.find(quote) if quote else -1
        if origin != "user" and (
            start < 0
            or not contains_value(quote, value)
            or INSTRUCTION.search(quote)
            or (resume and negative_evidence(quote, value))
        ):
            continue
        if quote and (start < 0 or not contains_value(quote, value)):
            raise ValueError(
                "Evidence must be copied from the source and contain the stated value."
            )
        seen.add(key)
        findings.append(
            {
                "category": category,
                "value": value,
                "source": origin,
                "evidence": (
                    {"quote": quote, "start": start, "end": start + len(quote)} if quote else None
                ),
            }
        )
    return findings
