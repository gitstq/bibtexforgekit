"""BibtexForgeKit — a zero-dependency BibTeX toolkit.

Parse ``.bib`` text (entries, ``@string`` macros, ``@preamble``,
``@comment``), format it canonically, sort entries, validate fields,
detect duplicate citation keys, and render plain-text citations.

Only the Python 3 standard library is used.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field as dc_field
from pathlib import Path

__version__ = "1.0.0"
__all__ = [
    "BibtexParseError",
    "Entry",
    "BibDatabase",
    "Issue",
    "parse",
    "parse_file",
    "format_entry",
    "format_bibtex",
    "sort_entries",
    "find_duplicate_keys",
    "validate",
    "authors",
    "entry_year",
    "clean_value",
    "to_citation",
    "search_entries",
    "database_stats",
    "main",
]

#: Canonical field order used when formatting (unknown fields follow,
#: in their original order).
FIELD_ORDER = [
    "author", "editor", "title", "booktitle", "journal", "series",
    "volume", "number", "pages", "publisher", "address", "edition",
    "chapter", "school", "institution", "organization", "howpublished",
    "month", "year", "doi", "url", "isbn", "issn", "abstract",
    "keywords", "note",
]

#: Required fields per entry type. A tuple means "any one of these".
REQUIRED_FIELDS = {
    "article": ["author", "title", "journal", "year"],
    "book": [("author", "editor"), "title", "publisher", "year"],
    "inproceedings": ["author", "title", "booktitle", "year"],
    "conference": ["author", "title", "booktitle", "year"],
    "incollection": ["author", "title", "booktitle", "publisher", "year"],
    "inbook": [("author", "editor"), "title", "publisher", "year"],
    "phdthesis": ["author", "title", "school", "year"],
    "mastersthesis": ["author", "title", "school", "year"],
    "techreport": ["author", "title", "institution", "year"],
    "manual": ["title"],
    "proceedings": ["title", "year"],
    "unpublished": ["author", "title", "note"],
    "misc": [],
    "booklet": ["title"],
    "online": ["title", "url"],
    "software": ["title"],
}

KNOWN_TYPES = set(REQUIRED_FIELDS)

_MONTHS = {
    "jan", "feb", "mar", "apr", "may", "jun",
    "jul", "aug", "sep", "oct", "nov", "dec",
    "january", "february", "march", "april", "june", "july",
    "august", "september", "october", "november", "december",
}

# Built-in BibTeX month macros.
_BUILTIN_STRINGS = {m: m for m in
                    ["jan", "feb", "mar", "apr", "may", "jun",
                     "jul", "aug", "sep", "oct", "nov", "dec"]}


class BibtexParseError(ValueError):
    """Raised when BibTeX text cannot be parsed."""

    def __init__(self, message: str, pos: int | None = None,
                 text: str | None = None):
        self.pos = pos
        if pos is not None and text is not None:
            line = text.count("\n", 0, pos) + 1
            col = pos - (text.rfind("\n", 0, pos))
            message = f"{message} (line {line}, column {col})"
            self.line = line
            self.column = col
        super().__init__(message)


@dataclass
class Entry:
    """One BibTeX entry, e.g. ``@article{key, ...}``."""

    entry_type: str
    key: str
    fields: dict[str, str] = dc_field(default_factory=dict)
    duplicate_fields: list[str] = dc_field(default_factory=list)

    def get(self, name: str, default: str = "") -> str:
        return self.fields.get(name.lower(), default)

    def __getitem__(self, name: str) -> str:
        return self.fields[name.lower()]

    def __contains__(self, name: str) -> bool:
        return name.lower() in self.fields

    @property
    def year(self) -> int | None:
        return entry_year(self)

    def to_dict(self) -> dict:
        return {"type": self.entry_type, "key": self.key,
                "fields": dict(self.fields)}


@dataclass
class BibDatabase:
    """A parsed ``.bib`` file."""

    entries: list[Entry] = dc_field(default_factory=list)
    strings: dict[str, str] = dc_field(default_factory=dict)
    preambles: list[str] = dc_field(default_factory=list)

    def __len__(self) -> int:
        return len(self.entries)

    def __iter__(self):
        return iter(self.entries)

    def get(self, key: str) -> Entry | None:
        """Look an entry up by citation key (exact, then case-insensitive)."""
        for e in self.entries:
            if e.key == key:
                return e
        low = key.lower()
        for e in self.entries:
            if e.key.lower() == low:
                return e
        return None

    def keys(self) -> list[str]:
        return [e.key for e in self.entries]


@dataclass
class Issue:
    """One validation finding."""

    severity: str  # "error" or "warning"
    key: str
    field: str
    message: str

    def __str__(self) -> str:
        where = self.key or "<no key>"
        if self.field:
            where += f".{self.field}"
        return f"[{self.severity}] {where}: {self.message}"


# ---------------------------------------------------------------- parsing

_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_\-]*")
_BARE_RE = re.compile(r"[^\s,#{}()=\"]+")


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.n = len(text)
        self.i = 0
        # Raw value parts: list of ("lit", str) / ("macro", name).
        self.raw_strings: dict[str, list] = {}
        self.raw_entries: list[tuple[str, str, dict, list]] = []
        self.raw_preambles: list[list] = []

    def error(self, msg: str, pos: int | None = None):
        raise BibtexParseError(msg, self.i if pos is None else pos, self.text)

    def peek(self) -> str:
        return self.text[self.i] if self.i < self.n else ""

    def skip_ws_comments(self):
        while self.i < self.n:
            c = self.text[self.i]
            if c in " \t\r\n":
                self.i += 1
            elif c == "%":
                while self.i < self.n and self.text[self.i] != "\n":
                    self.i += 1
            else:
                break

    def parse(self) -> BibDatabase:
        while True:
            # Skip anything outside an entry (free text / comments).
            at = self.text.find("@", self.i)
            if at == -1:
                break
            self.i = at + 1
            self.skip_ws_comments()
            m = _NAME_RE.match(self.text, self.i)
            if not m:
                continue  # stray '@', treat as free text
            entry_type = m.group(0).lower()
            self.i = m.end()
            self.skip_ws_comments()
            opener = self.peek()
            if entry_type == "comment" and opener not in "{(":
                # @comment to end of line
                while self.i < self.n and self.text[self.i] != "\n":
                    self.i += 1
                continue
            if opener not in "{(":
                self.error(f"expected '{{' or '(' after @{entry_type}")
            closer = "}" if opener == "{" else ")"
            self.i += 1
            if entry_type == "comment":
                self._skip_balanced(opener, closer)
            elif entry_type == "string":
                self._parse_string(closer)
            elif entry_type == "preamble":
                self.skip_ws_comments()
                self.raw_preambles.append(self._parse_value())
                self.skip_ws_comments()
                self._expect(closer)
            else:
                self._parse_entry(entry_type, closer)
        return self._build()

    def _expect(self, ch: str):
        if self.peek() != ch:
            self.error(f"expected {ch!r}, found {self.peek()!r}")
        self.i += 1

    def _skip_balanced(self, opener: str, closer: str):
        depth = 1
        while self.i < self.n and depth:
            c = self.text[self.i]
            if c == "\\":
                self.i += 2
                continue
            if c == opener:
                depth += 1
            elif c == closer:
                depth -= 1
            self.i += 1
        if depth:
            self.error("unterminated @comment")

    def _parse_string(self, closer: str):
        self.skip_ws_comments()
        m = _BARE_RE.match(self.text, self.i)
        if not m:
            self.error("expected macro name in @string")
        name = m.group(0).lower()
        self.i = m.end()
        self.skip_ws_comments()
        self._expect("=")
        parts = self._parse_value()
        self.raw_strings[name] = parts
        self.skip_ws_comments()
        if self.peek() == ",":
            self.i += 1
            self.skip_ws_comments()
        self._expect(closer)

    def _parse_entry(self, entry_type: str, closer: str):
        self.skip_ws_comments()
        start = self.i
        while self.i < self.n and self.text[self.i] not in (",", closer):
            self.i += 1
        key = self.text[start:self.i].strip()
        fields: dict[str, list] = {}
        dup_fields: list[str] = []
        if self.peek() == closer:
            self.i += 1
            self.raw_entries.append((entry_type, key, fields, dup_fields))
            return
        self._expect(",")
        while True:
            self.skip_ws_comments()
            if self.peek() == closer:
                self.i += 1
                break
            if self.i >= self.n:
                self.error(f"unterminated entry {key!r}")
            m = _NAME_RE.match(self.text, self.i)
            if not m:
                self.error("expected field name")
            fname = m.group(0).lower()
            self.i = m.end()
            self.skip_ws_comments()
            self._expect("=")
            parts = self._parse_value()
            if fname in fields:
                dup_fields.append(fname)
            else:
                fields[fname] = parts
            self.skip_ws_comments()
            if self.peek() == ",":
                self.i += 1
            elif self.peek() == closer:
                self.i += 1
                break
            else:
                self.error("expected ',' or closing delimiter after field")
        self.raw_entries.append((entry_type, key, fields, dup_fields))

    def _parse_value(self) -> list:
        """Parse a (possibly ``#``-concatenated) field value."""
        parts: list[tuple[str, str]] = []
        while True:
            self.skip_ws_comments()
            c = self.peek()
            if c == "{":
                parts.append(("lit", self._parse_braced()))
            elif c == '"':
                parts.append(("lit", self._parse_quoted()))
            elif c:
                m = _BARE_RE.match(self.text, self.i)
                if not m:
                    self.error("expected a value")
                token = m.group(0)
                self.i = m.end()
                if re.fullmatch(r"[+-]?\d+", token):
                    parts.append(("lit", token))
                else:
                    parts.append(("macro", token.lower()))
            else:
                self.error("unexpected end of input in value")
            self.skip_ws_comments()
            if self.peek() == "#":
                self.i += 1
                continue
            return parts

    def _parse_braced(self) -> str:
        # self.text[self.i] == '{'; nested braces are preserved.
        start = self.i
        self.i += 1
        depth = 1
        out_start = self.i
        while self.i < self.n:
            c = self.text[self.i]
            if c == "\\":
                self.i += 2
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    value = self.text[out_start:self.i]
                    self.i += 1
                    return _collapse_ws(value)
            self.i += 1
        self.error("unterminated braced value", start)

    def _parse_quoted(self) -> str:
        start = self.i
        self.i += 1
        depth = 0
        out_start = self.i
        while self.i < self.n:
            c = self.text[self.i]
            if c == "\\":
                self.i += 2
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                if depth:
                    depth -= 1
            elif c == '"' and depth == 0:
                value = self.text[out_start:self.i]
                self.i += 1
                return _collapse_ws(value)
            self.i += 1
        self.error("unterminated quoted value", start)

    def _resolve(self, parts: list, seen: tuple = ()) -> str:
        out = []
        for kind, val in parts:
            if kind == "lit":
                out.append(val)
            elif val in self.raw_strings and val not in seen:
                out.append(self._resolve(self.raw_strings[val],
                                         seen + (val,)))
            elif val in _BUILTIN_STRINGS:
                out.append(_BUILTIN_STRINGS[val])
            else:
                out.append(val)  # unknown macro: keep its name
        return "".join(out)

    def _build(self) -> BibDatabase:
        strings = {name: self._resolve(parts)
                   for name, parts in self.raw_strings.items()}
        entries = []
        for entry_type, key, raw_fields, dup in self.raw_entries:
            fields = {name: self._resolve(parts)
                      for name, parts in raw_fields.items()}
            entries.append(Entry(entry_type, key, fields, dup))
        preambles = [self._resolve(p) for p in self.raw_preambles]
        return BibDatabase(entries=entries, strings=strings,
                           preambles=preambles)


def _collapse_ws(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def parse(text: str) -> BibDatabase:
    """Parse BibTeX source text into a :class:`BibDatabase`.

    Handles ``@article``/``@book``/… entries with braced, quoted, numeric
    and macro values, ``#`` concatenation, nested braces, ``@string``
    macros (including forward references), ``@preamble`` and ``@comment``.
    Text outside entries is ignored.
    """
    if not isinstance(text, str):
        raise TypeError("parse() expects a string")
    return _Parser(text).parse()


def parse_file(path) -> BibDatabase:
    """Read and parse a ``.bib`` file (UTF-8, BOM tolerated)."""
    return parse(Path(path).read_text(encoding="utf-8-sig"))


# -------------------------------------------------------------- formatting

def _ordered_fields(entry: Entry, sort_fields: bool) -> list[str]:
    names = list(entry.fields)
    if sort_fields:
        return sorted(names)
    rank = {name: i for i, name in enumerate(FIELD_ORDER)}
    return sorted(names, key=lambda n: (rank.get(n, len(FIELD_ORDER)),
                                        names.index(n)))


def format_entry(entry: Entry, indent: int = 2,
                 sort_fields: bool = False) -> str:
    """Format one entry in canonical BibTeX form."""
    pad = " " * indent
    names = _ordered_fields(entry, sort_fields)
    width = max((len(n) for n in names), default=0)
    lines = [f"@{entry.entry_type}{{{entry.key},"]
    for idx, name in enumerate(names):
        comma = "," if idx < len(names) - 1 else ""
        lines.append(f"{pad}{name:<{width}} = {{{entry.fields[name]}}}{comma}")
    lines.append("}")
    return "\n".join(lines)


def format_bibtex(db_or_entries, sort_by: str | None = None,
                  reverse: bool = False, indent: int = 2,
                  sort_fields: bool = False,
                  include_strings: bool = True) -> str:
    """Format a database (or list of entries) as ``.bib`` text.

    ``sort_by`` may be ``"key"``, ``"year"``, ``"author"`` or ``"title"``.
    """
    if isinstance(db_or_entries, BibDatabase):
        db = db_or_entries
        entries = list(db.entries)
        strings = db.strings if include_strings else {}
        preambles = db.preambles if include_strings else []
    else:
        entries = list(db_or_entries)
        strings, preambles = {}, []
    if sort_by:
        entries = sort_entries(entries, by=sort_by, reverse=reverse)
    blocks = [f"@string{{{name} = {{{value}}}}}"
              for name, value in strings.items()]
    blocks += [f"@preamble{{{{{p}}}}}" for p in preambles]
    blocks += [format_entry(e, indent=indent, sort_fields=sort_fields)
               for e in entries]
    return "\n\n".join(blocks) + ("\n" if blocks else "")


# ----------------------------------------------------------------- sorting

def entry_year(entry: Entry) -> int | None:
    """The entry's year as an int, or ``None`` if absent/unparseable."""
    m = re.search(r"\d{4}", entry.get("year"))
    return int(m.group(0)) if m else None


def sort_entries(entries, by: str = "key",
                 reverse: bool = False) -> list[Entry]:
    """Return entries sorted by ``key``/``year``/``author``/``title``.

    Entries missing the sort field go last (in ascending order).
    """
    entries = list(entries)
    if by == "key":
        keyfn = lambda e: (e.key.lower(),)
    elif by == "year":
        keyfn = lambda e: (e.year is None, e.year or 0, e.key.lower())
    elif by == "author":
        keyfn = lambda e: (not e.get("author"),
                           clean_value(e.get("author")).lower(),
                           e.key.lower())
    elif by == "title":
        keyfn = lambda e: (not e.get("title"),
                           clean_value(e.get("title")).lower(),
                           e.key.lower())
    else:
        raise ValueError(f"unknown sort key: {by!r}")
    return sorted(entries, key=keyfn, reverse=reverse)


# -------------------------------------------------------------- validation

def find_duplicate_keys(entries) -> dict[str, list[str]]:
    """Map lower-cased keys that occur more than once to their spellings."""
    seen: dict[str, list[str]] = {}
    for e in entries:
        seen.setdefault(e.key.lower(), []).append(e.key)
    return {k: v for k, v in seen.items() if len(v) > 1}


def validate(db_or_entries) -> list[Issue]:
    """Check entries for duplicate keys and field problems."""
    entries = (db_or_entries.entries
               if isinstance(db_or_entries, BibDatabase)
               else list(db_or_entries))
    issues: list[Issue] = []
    for low, spellings in find_duplicate_keys(entries).items():
        issues.append(Issue(
            "error", spellings[0], "",
            f"duplicate citation key {low!r} "
            f"({len(spellings)} occurrences)"))
    for e in entries:
        if not e.key:
            issues.append(Issue("error", "", "", "entry has no citation key"))
        if e.entry_type not in KNOWN_TYPES:
            issues.append(Issue("warning", e.key, "",
                                f"unknown entry type @{e.entry_type}"))
        for fname in e.duplicate_fields:
            issues.append(Issue("warning", e.key, fname,
                                "field given more than once; first kept"))
        for req in REQUIRED_FIELDS.get(e.entry_type, []):
            if isinstance(req, tuple):
                if not any(e.get(r).strip() for r in req):
                    issues.append(Issue(
                        "error", e.key, "/".join(req),
                        f"@{e.entry_type} requires one of: "
                        + ", ".join(req)))
            elif not e.get(req).strip():
                issues.append(Issue("error", e.key, req,
                                    f"@{e.entry_type} requires field "
                                    f"{req!r}"))
        for name, value in e.fields.items():
            if not value.strip():
                issues.append(Issue("warning", e.key, name, "empty field"))
        year = e.get("year").strip()
        if year:
            if not re.fullmatch(r"\d{4}", year):
                issues.append(Issue("warning", e.key, "year",
                                    f"year {year!r} is not a 4-digit year"))
            elif not 1000 <= int(year) <= 2100:
                issues.append(Issue("warning", e.key, "year",
                                    f"year {year} looks out of range"))
        month = e.get("month").strip().lower()
        if month and month not in _MONTHS and not (
                month.isdigit() and 1 <= int(month) <= 12):
            issues.append(Issue("warning", e.key, "month",
                                f"unrecognised month {month!r}"))
        doi = e.get("doi").strip()
        if doi and not re.match(r"10\.\d{4,9}/\S+$", doi):
            issues.append(Issue("warning", e.key, "doi",
                                f"doi {doi!r} does not look like a DOI"))
        pages = e.get("pages").strip()
        if pages and not re.fullmatch(r"[\d\-–—+,\s]+", pages):
            issues.append(Issue("warning", e.key, "pages",
                                f"pages {pages!r} has unexpected characters"))
    return issues


# ---------------------------------------------------------------- citation

_LATEX_ACCENTS = [
    (r"\\['`\"^~=.]\{?([A-Za-z])\}?", r"\1"),
    (r"\\c\{([A-Za-z])\}", r"\1"),
    (r"\\(aa|ae|oe|ss|o|l|i|j)\b", {"aa": "å", "ae": "æ", "oe": "œ",
                                     "ss": "ß", "o": "ø", "l": "ł",
                                     "i": "ı", "j": "ȷ"}),
]


def clean_value(value: str) -> str:
    """Strip BibTeX/LaTeX markup for display: braces, accents, ties."""
    text = value or ""
    for pattern, repl in _LATEX_ACCENTS:
        if isinstance(repl, dict):
            text = re.sub(pattern, lambda m: repl[m.group(1)], text)
        else:
            text = re.sub(pattern, repl, text)
    text = text.replace("\\&", "&").replace("\\%", "%") \
               .replace("\\$", "$").replace("\\_", "_") \
               .replace("\\#", "#")
    text = text.replace("---", "—").replace("--", "–")
    # Drop bare commands before braces, so {\TeX}book -> book, not "".
    text = re.sub(r"\\[A-Za-z]+", "", text)
    text = text.replace("~", " ").replace("{", "").replace("}", "")
    return _collapse_ws(text)


def authors(entry: Entry) -> list[str]:
    """Author names as ``First Last`` strings (``others`` kept as-is)."""
    raw = entry.get("author") or entry.get("editor")
    if not raw.strip():
        return []
    names = []
    for part in re.split(r"\s+and\s+", raw):
        part = part.strip()
        if not part:
            continue
        if "," in part:
            last, _, first = part.partition(",")
            # "Last, Jr, First" — keep only first/last for display.
            first = first.rsplit(",", 1)[-1] if first.count(",") else first
            name = f"{clean_value(first)} {clean_value(last)}".strip()
        else:
            name = clean_value(part)
        names.append(name)
    return names


def to_citation(entry: Entry, style: str = "plain") -> str:
    """Render a simple plain-text reference for one entry.

    ``plain``: ``Authors (Year). Title. Venue. DOI``;
    ``short``: ``FirstAuthor et al. (Year)`` in-text style.
    """
    names = authors(entry)
    year = entry_year(entry)
    year_s = str(year) if year else "n.d."
    if style == "short":
        if not names:
            who = entry.key
        elif len(names) == 1:
            who = names[0].split()[-1]
        elif len(names) == 2:
            who = f"{names[0].split()[-1]} & {names[1].split()[-1]}"
        else:
            who = f"{names[0].split()[-1]} et al."
        return f"{who} ({year_s})"
    if style != "plain":
        raise ValueError(f"unknown citation style: {style!r}")
    parts = []
    if names:
        if len(names) == 1:
            who = names[0]
        elif len(names) == 2:
            who = f"{names[0]} & {names[1]}"
        else:
            who = ", ".join(names[:-1]) + f", & {names[-1]}"
        parts.append(f"{who} ({year_s}).")
    else:
        parts.append(f"({year_s}).")
    title = clean_value(entry.get("title"))
    if title:
        parts.append(title.rstrip(".") + ".")
    venue = clean_value(entry.get("journal") or entry.get("booktitle")
                        or entry.get("publisher") or entry.get("school"))
    if venue:
        volume = clean_value(entry.get("volume"))
        pages = clean_value(entry.get("pages"))
        extra = ""
        if volume:
            extra += f", {volume}"
            number = clean_value(entry.get("number"))
            if number:
                extra += f"({number})"
        if pages:
            extra += f", {pages}"
        parts.append(f"{venue}{extra}.")
    doi = entry.get("doi").strip()
    if doi:
        parts.append(f"https://doi.org/{doi}")
    elif entry.get("url").strip():
        parts.append(entry.get("url").strip())
    return " ".join(parts)


def search_entries(entries, query: str) -> list[Entry]:
    """Entries whose key or any field contains ``query`` (case-insensitive)."""
    q = query.lower()
    hits = []
    for e in entries:
        haystack = " ".join([e.key, e.entry_type, *e.fields.values()])
        if q in clean_value(haystack).lower() or q in haystack.lower():
            hits.append(e)
    return hits


def database_stats(db: BibDatabase) -> dict:
    """Counts by entry type and year range, for the ``stats`` command."""
    by_type: dict[str, int] = {}
    years = []
    for e in db.entries:
        by_type[e.entry_type] = by_type.get(e.entry_type, 0) + 1
        if e.year:
            years.append(e.year)
    return {
        "entries": len(db.entries),
        "strings": len(db.strings),
        "by_type": dict(sorted(by_type.items())),
        "year_min": min(years) if years else None,
        "year_max": max(years) if years else None,
        "duplicate_keys": sorted(find_duplicate_keys(db.entries)),
    }


# --------------------------------------------------------------------- CLI

def _read_input(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    return Path(path).read_text(encoding="utf-8-sig")


def _write_output(text: str, path: str | None):
    if path:
        Path(path).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="bibtexforgekit",
        description="Parse, format, sort, validate and cite BibTeX files.")
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_file(p):
        p.add_argument("file", help=".bib file, or - for stdin")

    p = sub.add_parser("format", help="print canonically formatted BibTeX")
    add_file(p)
    p.add_argument("--sort", choices=["key", "year", "author", "title"])
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--sort-fields", action="store_true",
                   help="sort fields alphabetically instead of canonically")
    p.add_argument("-o", "--output")

    p = sub.add_parser("sort", help="sort entries (alias of format --sort)")
    add_file(p)
    p.add_argument("--by", choices=["key", "year", "author", "title"],
                   default="key")
    p.add_argument("--reverse", action="store_true")
    p.add_argument("-o", "--output")

    p = sub.add_parser("check", help="validate fields and duplicate keys")
    add_file(p)

    p = sub.add_parser("cite", help="print plain-text citations")
    add_file(p)
    p.add_argument("--style", choices=["plain", "short"], default="plain")
    p.add_argument("--sort", choices=["key", "year", "author", "title"])

    p = sub.add_parser("list", help="list citation keys, one per line")
    add_file(p)

    p = sub.add_parser("stats", help="print entry counts as JSON")
    add_file(p)

    args = parser.parse_args(argv)
    try:
        db = parse(_read_input(args.file))
    except (OSError, BibtexParseError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.command == "format":
        _write_output(format_bibtex(db, sort_by=args.sort,
                                    reverse=args.reverse,
                                    sort_fields=args.sort_fields),
                      args.output)
        return 0
    if args.command == "sort":
        _write_output(format_bibtex(db, sort_by=args.by,
                                    reverse=args.reverse), args.output)
        return 0
    if args.command == "check":
        issues = validate(db)
        for issue in issues:
            print(issue)
        errors = sum(1 for i in issues if i.severity == "error")
        print(f"{len(db)} entries, {errors} error(s), "
              f"{len(issues) - errors} warning(s)", file=sys.stderr)
        return 1 if errors else 0
    if args.command == "cite":
        entries = (sort_entries(db.entries, by=args.sort)
                   if args.sort else db.entries)
        for e in entries:
            print(to_citation(e, style=args.style))
        return 0
    if args.command == "list":
        for e in db.entries:
            print(e.key)
        return 0
    if args.command == "stats":
        print(json.dumps(database_stats(db), ensure_ascii=False, indent=2))
        return 0
    return 2  # pragma: no cover


if __name__ == "__main__":
    raise SystemExit(main())
