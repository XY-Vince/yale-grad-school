"""Bounded document ownership and contradiction checks; no semantic certification."""

import html
import json
import re
from html.parser import HTMLParser
from typing import Callable, List, Optional


def compact_json_fragment(text: str) -> str:
    """Ignore JSON formatting whitespace, preserving whitespace inside strings."""
    return re.sub(r'("(?:\\.|[^"\\])*")|\s+', lambda m: m.group(1) or "", text)


def normalized_name(text: str) -> str:
    return " ".join(text.casefold().split())


def orcid_owned_context(data: dict, excerpt: str, subject: str) -> Optional[str]:
    """Inherit only the record owner's named metadata and typed own activities.

    Works/author lists, biography, addresses, and emails are deliberately excluded.
    Name agreement supplies document context, not homonym disambiguation or an
    independent institutional confirmation of a self-reported appointment.
    """
    person = data.get("person")
    if not isinstance(person, dict) or not isinstance(person.get("name"), dict):
        return None
    name = person["name"]
    given = (name.get("given-names") or {}).get("value", "")
    family = (name.get("family-name") or {}).get("value", "")
    credit = (name.get("credit-name") or {}).get("value", "")
    owner = " ".join(part for part in (given, family) if part)
    names = [owner, credit]
    if not any(normalized_name(n) == normalized_name(subject) for n in names if n):
        return None

    # Keep discovery of simple quoted values to the owner's allowlisted fields.
    # Structured evidence fragments are checked by the primary ORCID parser.
    identifier = data.get("orcid-identifier") or {}
    record_id = identifier.get("path", "")
    if (identifier.get("host") != "orcid.org"
            or not re.fullmatch(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", record_id)
            or identifier.get("uri") != f"https://orcid.org/{record_id}"):
        return None
    activities = data.get("activities-summary") or {}
    if not isinstance(activities, dict):
        return None
    needle = excerpt.strip()
    for key, prefix in (("employments", "employment"), ("educations", "education")):
        groups = (activities.get(key) or {}).get("affiliation-group", [])
        for group in groups:
            for summary in group.get("summaries", [group]):
                node = summary.get(f"{prefix}-summary") or {}
                org = node.get("organization") or {}
                values = [org.get("name"), node.get("role-title"), node.get("department-name")]
                if needle and needle in values:
                    return f"{subject} — {excerpt}"
    return None


class _ProfileBlocks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.active = []
        self.quoted = 0
        self.suppressed = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "nav", "footer"):
            self.suppressed += 1
        if tag in ("blockquote", "q"):
            self.quoted += 1
            for item in self.active:
                item[2] = max(item[2], self.quoted)
        if tag in ("title", "h1", "h2", "h3", "p", "li", "tr"):
            self.active.append([tag, [], self.quoted, self.suppressed])
        if tag == "br":
            self.handle_data("\n")

    def handle_endtag(self, tag):
        for index in range(len(self.active) - 1, -1, -1):
            if self.active[index][0] == tag:
                item = self.active.pop(index)
                self.blocks.append((item[0], "".join(item[1]), item[2], item[3]))
                break
        if tag in ("blockquote", "q"):
            self.quoted = max(0, self.quoted - 1)
        if tag in ("script", "style", "nav", "footer"):
            self.suppressed = max(0, self.suppressed - 1)

    def handle_data(self, data):
        for item in self.active:
            item[1].append(data)


def _other_person(text: str, subject: str, find_names: Callable) -> bool:
    institutions = [m.span() for m in re.finditer(
        r"\b(?:[A-Z][\w&'-]*\s+){0,8}(?:University|College|Institute|School|school|Department|Laboratory|Foundation)\b",
        text,
    )]
    for name, start, end in find_names(text, subject):
        if normalized_name(name) == normalized_name(subject):
            continue
        if any(left <= start and end <= right for left, right in institutions):
            continue
        return True
    return False


def interview_owned_context(content: str, excerpt: str, subject: str,
                            find_names: Callable) -> Optional[str]:
    """A title alone cannot transfer ownership of every paragraph to its subject."""
    parsed = _ProfileBlocks()
    parsed.feed(content)
    norm = lambda value: " ".join(value.casefold().split())
    target = norm(subject)
    # Require a target-specific article heading as well as an agreeing title.
    titles = [norm(t) for tag, t, _, hidden in parsed.blocks if tag == "title" and not hidden]
    headings = [norm(t) for tag, t, _, hidden in parsed.blocks if tag == "h1" and not hidden]
    if not any(target in t for t in titles) or not any(target in h for h in headings):
        return None

    guest_active = False
    needle = norm(html.unescape(re.sub(r"<[^>]+>", " ", excerpt)))
    for tag, text, quoted, hidden in parsed.blocks:
        if hidden:
            continue
        clean = " ".join(text.split())
        if tag in ("h1", "h2", "h3"):
            if target in norm(clean):
                guest_active = True
            elif tag == "h1" or any(normalized_name(n[0]) != target for n in find_names(clean, subject)):
                guest_active = False
            continue
        if not guest_active or quoted or tag not in ("p", "li") or needle not in norm(clean):
            continue
        # Inspect the relevant sentence, not an unrelated 'I' elsewhere in the page.
        sentences = re.split(r"(?<=[.!?])\s+|\n+", text)
        matching = [part for part in sentences if needle in norm(part)]
        if not matching:
            matching = [text] if len(sentences) == 1 else []
        for part in matching:
            if not re.search(r"\b(?:I|we|my|our)\b", part, re.IGNORECASE):
                continue
            if re.search(r"[\"“”]|\b(?:said|says|told|quoted|according to|interviewer)\b", part, re.IGNORECASE):
                continue
            label = re.match(r"\s*([A-Z][a-z]+(?: [A-Z][a-z]+)+)\s*:", part)
            if label and normalized_name(label.group(1)) != target:
                continue
            # A different explicitly named person in the relevant sentence needs review.
            if _other_person(part, subject, find_names):
                continue
            return f"{subject} — {part.strip()}"
    return None


def cv_owned_context(content: str, excerpt: str, subject: str,
                     find_names: Callable) -> Optional[str]:
    """Allow own career entries under named CV sections, never bibliography rows."""
    lines = content.splitlines()
    header = " ".join(lines[:20])
    if normalized_name(subject) not in normalized_name(header):
        return None
    if not re.search(r"curriculum vitae|\bCV\b", header, re.IGNORECASE):
        return None
    allowed = {"education", "employment", "appointments", "academic appointments",
               "professional experience", "academic positions", "honors and awards"}
    section = False
    for line in lines:
        clean = line.strip()
        label = clean.rstrip(":").casefold()
        if label in allowed:
            section = True
            continue
        if clean and (clean.isupper() or label in {"publications", "references", "students", "collaborators", "research", "teaching"}):
            section = False
        if section and " ".join(excerpt.split()) in " ".join(clean.split()):
            if not _other_person(clean, subject, find_names):
                return f"{subject} — {clean}"
    return None


_NEGATIVE = re.compile(
    r"\b(?:is|was|are|were|am)\s+not\s+(?:(?:a|an|the|currently|actually|ever)\s+)*"
    r"(?:student|professor|dean|president|employed|affiliated|working|teaching|based|member|author|graduate|researcher)\b|"
    r"\b(?:did|does|has|have|had|will)\s+not\s+(?:work|join|graduate|receive|earn|hold|teach|serve|participate|be)\b|"
    r"\bnever\s+(?:worked|joined|graduated|received|held|taught|served|participated|was)\b|"
    r"(?:不是|并非|不曾|从未|未曾|没有)(?:[^，。；;]{0,8})(?:学生|任职|受雇|毕业|获得|参与|作者|教授|研究员|院长|担任)",
    re.IGNORECASE,
)
_PLANNED = re.compile(r"\b(?:plans? to|will (?:join|start|attend|participate|receive|teach)|hopes? to|intends? to|looking forward to)\b|计划|拟于|将于|期待", re.IGNORECASE)
_COMPLETED = re.compile(r"\b(?:joined|graduated|completed|received|was appointed)\b|已经|已获|已毕业|已加入|已经担任", re.IGNORECASE)
_ROLE_GROUPS = (
    (r"\bdean\b|院长", "dean"),
    (r"\bprofessor\b|教授", "professor"),
    (r"\bnobel\b|诺贝尔", "Nobel award"),
    (r"\bpresident of mars\b|火星总统", "President of Mars"),
)


def contradiction_findings(rendered: str, claims: List[dict]) -> List[str]:
    """Catch bounded contradictions; absence of findings is not entailment."""
    if not claims:
        return []
    # Never use qualified display labels as support for a new title or honor.
    # A claimed object/title/polarity is not independent support for itself.
    evidence = " ".join(c.get("verbatim_excerpt", "") for c in claims)
    source_polarities = {bool(_NEGATIVE.search(c.get("verbatim_excerpt", ""))) for c in claims}
    findings = []
    if len(source_polarities) == 1 and bool(_NEGATIVE.search(rendered)) != next(iter(source_polarities)):
        findings.append("polarity reversal against cited evidence")
    if _PLANNED.search(evidence) and not _PLANNED.search(rendered) and _COMPLETED.search(rendered):
        findings.append("planned activity rendered as completed")
    for pattern, label in _ROLE_GROUPS:
        subjects = [c.get("subject_raw") or c.get("subject", "") for c in claims]
        asserted = any(re.search(
            re.escape(subject) + r"[^.!?。；;\n]{0,60}(?:\bis\b|\bwas\b|\bbecame\b|\bserves as\b|担任|成为|获得|获|是)"
            + r"[^.!?。；;\n]{0,30}(?:" + pattern + r")",
            rendered, re.IGNORECASE,
        ) for subject in subjects if subject)
        if asserted and not re.search(pattern, evidence, re.IGNORECASE):
            findings.append(f"unsupported role/honor: {label}")
    return findings
