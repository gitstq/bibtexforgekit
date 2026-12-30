# BibtexForgeKit

A zero-dependency Python 3 BibTeX toolkit: parse, format, sort, validate,
and render plain-text citations, with a CLI.

[简体中文](README.md) · [繁體中文](README.zh-TW.md)

## Features

- Parse `@article` / `@book` / `@inproceedings` and other entries; field
  values may be braced (nested), quoted, numeric, macro names, or
  `#`-concatenations
- `@string` macro expansion (forward references and the built-in month
  macros `jan`…`dec`), `@preamble`, `@comment`; text outside entries is
  ignored
- Canonical formatting with aligned fields in a standard order; sort by
  key, year, author, or title
- Validation: required fields per entry type, duplicate citation keys
  (case-insensitive), duplicate fields, year/month/DOI/pages formats,
  empty fields, unknown types
- Plain-text citations: full form
  `Jane Doe & John Smith (2020). The NASA Mission. …` and in-text form
  `Doe & Smith (2020)`, with LaTeX markup cleaned up
- Full-text search and statistics (counts by type, year range, duplicates)

## Quick start

No installation needed; Python 3.10+:

```bash
python3 bibtexforgekit.py check refs.bib          # validate; exit 1 on errors
python3 bibtexforgekit.py format refs.bib --sort year -o sorted.bib
python3 bibtexforgekit.py sort refs.bib --by key
python3 bibtexforgekit.py cite refs.bib           # full citations; --style short for in-text
python3 bibtexforgekit.py list refs.bib           # citation keys only
python3 bibtexforgekit.py stats refs.bib          # JSON statistics
cat refs.bib | python3 bibtexforgekit.py check -  # read from stdin
```

## Library use

```python
import bibtexforgekit as bf

db = bf.parse(open("refs.bib", encoding="utf-8").read())
print(len(db), db.keys())
for issue in bf.validate(db):
    print(issue)
print(bf.to_citation(db.get("doe2020")))
print(bf.format_bibtex(db, sort_by="year"))
```

Main API: `parse`, `parse_file`, `format_entry`, `format_bibtex`,
`sort_entries`, `validate`, `find_duplicate_keys`, `authors`,
`to_citation`, `clean_value`, `search_entries`, `database_stats`.
Parse failures raise `BibtexParseError` with line/column information.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
