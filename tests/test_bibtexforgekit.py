import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import bibtexforgekit as bf

SAMPLE = r"""
% a comment line
Free text outside entries is ignored.

@string{acm = {ACM Press}}
@string{jacm = {Journal of the {ACM}}}

@article{doe2020,
  author  = {Doe, Jane and Smith, John},
  title   = {The {NASA} Mission},
  journal = jacm,
  year    = 2020,
  volume  = {12},
  number  = {3},
  pages   = {1--10},
  month   = jan,
  doi     = {10.1000/xyz123},
}

@book{knuth1984,
  author    = "Knuth, Donald E.",
  title     = "The {\TeX}book",
  publisher = acm # {, Boston},
  year      = {1984},
}

@inproceedings{lee2019,
  author    = {Lee, Kim and Park, Ana and Choi, Min and others},
  title     = {Fast {Sorting}},
  booktitle = {Proc. Algorithms},
  year      = {2019},
}
"""


class TestParse(unittest.TestCase):
    def setUp(self):
        self.db = bf.parse(SAMPLE)

    def test_entry_count_and_types(self):
        self.assertEqual(len(self.db), 3)
        self.assertEqual([e.entry_type for e in self.db],
                         ["article", "book", "inproceedings"])

    def test_keys(self):
        self.assertEqual(self.db.keys(), ["doe2020", "knuth1984", "lee2019"])

    def test_braced_value_nested(self):
        self.assertEqual(self.db.get("doe2020")["title"], "The {NASA} Mission")

    def test_quoted_value(self):
        self.assertEqual(self.db.get("knuth1984")["author"], "Knuth, Donald E.")

    def test_numeric_value(self):
        self.assertEqual(self.db.get("doe2020")["year"], "2020")

    def test_string_macro(self):
        self.assertEqual(self.db.get("doe2020")["journal"],
                         "Journal of the {ACM}")
        self.assertEqual(self.db.strings["acm"], "ACM Press")

    def test_macro_concatenation(self):
        self.assertEqual(self.db.get("knuth1984")["publisher"],
                         "ACM Press, Boston")

    def test_month_macro_builtin(self):
        self.assertEqual(self.db.get("doe2020")["month"], "jan")

    def test_forward_macro_reference(self):
        db = bf.parse("@misc{a, note = later}\n@string{later = {Hi}}")
        self.assertEqual(db.get("a")["note"], "Hi")

    def test_unknown_macro_kept(self):
        db = bf.parse("@misc{a, note = nosuchmacro}")
        self.assertEqual(db.get("a")["note"], "nosuchmacro")

    def test_parenthesis_delimiters(self):
        db = bf.parse("@misc(a, title = {Hi})")
        self.assertEqual(db.get("a")["title"], "Hi")

    def test_comment_and_preamble(self):
        db = bf.parse('@comment{ignore {me}}\n@comment rest of line\n'
                      '@preamble{"\\\\newcommand{\\\\x}{y}"}\n'
                      '@misc{a, title={T}}')
        self.assertEqual(len(db), 1)
        self.assertEqual(len(db.preambles), 1)

    def test_case_insensitive_type_and_fields(self):
        db = bf.parse("@ARTICLE{A, AUTHOR={Doe, Jane}, Year={2001}}")
        e = db.get("a")
        self.assertEqual(e.entry_type, "article")
        self.assertEqual(e["author"], "Doe, Jane")
        self.assertEqual(e.year, 2001)

    def test_get_missing(self):
        self.assertIsNone(self.db.get("nope"))

    def test_multiline_value_collapsed(self):
        db = bf.parse("@misc{a, abstract = {line one\n   line two}}")
        self.assertEqual(db.get("a")["abstract"], "line one line two")

    def test_trailing_comma_and_no_fields(self):
        db = bf.parse("@misc{a, title={T},}\n@misc{b}")
        self.assertEqual(len(db), 2)
        self.assertEqual(db.get("b").fields, {})

    def test_duplicate_field_recorded_first_kept(self):
        db = bf.parse("@misc{a, title={First}, title={Second}}")
        self.assertEqual(db.get("a")["title"], "First")
        self.assertEqual(db.get("a").duplicate_fields, ["title"])

    def test_parse_error_unterminated(self):
        with self.assertRaises(bf.BibtexParseError):
            bf.parse("@article{a, title={never closed")

    def test_parse_error_missing_equals(self):
        with self.assertRaises(bf.BibtexParseError) as cm:
            bf.parse("@article{a, title {T}}")
        self.assertIn("line 1", str(cm.exception))

    def test_empty_input(self):
        db = bf.parse("  \n% only a comment\n")
        self.assertEqual(len(db), 0)

    def test_parse_file(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "refs.bib"
            p.write_text(SAMPLE, encoding="utf-8")
            self.assertEqual(len(bf.parse_file(p)), 3)


class TestFormatSort(unittest.TestCase):
    def setUp(self):
        self.db = bf.parse(SAMPLE)

    def test_format_entry(self):
        out = bf.format_entry(self.db.get("knuth1984"))
        self.assertTrue(out.startswith("@book{knuth1984,"))
        self.assertIn("author    = {Knuth, Donald E.}", out)
        self.assertTrue(out.endswith("}"))

    def test_format_round_trip(self):
        text = bf.format_bibtex(self.db)
        again = bf.parse(text)
        self.assertEqual(again.keys(), self.db.keys())
        self.assertEqual(again.get("doe2020")["title"], "The {NASA} Mission")
        self.assertEqual(again.get("knuth1984")["publisher"],
                         "ACM Press, Boston")

    def test_format_includes_strings(self):
        self.assertIn("@string{acm = {ACM Press}}",
                      bf.format_bibtex(self.db))

    def test_sort_by_key(self):
        keys = [e.key for e in bf.sort_entries(self.db.entries, by="key")]
        self.assertEqual(keys, ["doe2020", "knuth1984", "lee2019"])

    def test_sort_by_year(self):
        keys = [e.key for e in bf.sort_entries(self.db.entries, by="year")]
        self.assertEqual(keys, ["knuth1984", "lee2019", "doe2020"])

    def test_sort_by_year_reverse_and_missing_last(self):
        db = bf.parse("@misc{b, year={2000}}\n@misc{a}\n@misc{c, year={1990}}")
        keys = [e.key for e in bf.sort_entries(db.entries, by="year")]
        self.assertEqual(keys, ["c", "b", "a"])

    def test_sort_by_author_title(self):
        by_author = [e.key for e in bf.sort_entries(self.db.entries,
                                                    by="author")]
        self.assertEqual(by_author[0], "doe2020")
        by_title = [e.key for e in bf.sort_entries(self.db.entries,
                                                   by="title")]
        self.assertEqual(by_title[0], "lee2019")  # Fast Sorting

    def test_sort_unknown_key_raises(self):
        with self.assertRaises(ValueError):
            bf.sort_entries(self.db.entries, by="bogus")


class TestValidate(unittest.TestCase):
    def test_clean_sample_has_no_issues(self):
        self.assertEqual(bf.validate(bf.parse(SAMPLE)), [])

    def test_duplicate_keys_case_insensitive(self):
        db = bf.parse("@misc{Doe2020, title={A}}\n@misc{doe2020, title={B}}")
        self.assertEqual(bf.find_duplicate_keys(db.entries),
                         {"doe2020": ["Doe2020", "doe2020"]})
        issues = bf.validate(db)
        self.assertTrue(any(i.severity == "error" and "duplicate" in i.message
                            for i in issues))

    def test_missing_required_fields(self):
        db = bf.parse("@article{a, title={T}}")
        fields = {i.field for i in bf.validate(db) if i.severity == "error"}
        self.assertEqual(fields, {"author", "journal", "year"})

    def test_book_editor_alternative(self):
        db = bf.parse("@book{b, editor={Ed, E.}, title={T}, "
                      "publisher={P}, year={2000}}")
        self.assertEqual(bf.validate(db), [])

    def test_unknown_type_and_bad_year_month_doi(self):
        db = bf.parse("@weirdtype{w, title={T}, year={99}, month={smarch}, "
                      "doi={not-a-doi}}")
        messages = " ".join(i.message for i in bf.validate(db))
        self.assertIn("unknown entry type", messages)
        self.assertIn("4-digit", messages)
        self.assertIn("month", messages)
        self.assertIn("DOI", messages)

    def test_empty_field_warning(self):
        db = bf.parse("@misc{a, title={}, note={x}}")
        self.assertTrue(any(i.field == "title" for i in bf.validate(db)))


class TestCitation(unittest.TestCase):
    def setUp(self):
        self.db = bf.parse(SAMPLE)

    def test_authors_reordered(self):
        self.assertEqual(bf.authors(self.db.get("doe2020")),
                         ["Jane Doe", "John Smith"])

    def test_plain_citation(self):
        cite = bf.to_citation(self.db.get("doe2020"))
        self.assertIn("Jane Doe & John Smith (2020).", cite)
        self.assertIn("The NASA Mission.", cite)
        self.assertIn("Journal of the ACM, 12(3), 1–10.", cite)
        self.assertIn("https://doi.org/10.1000/xyz123", cite)

    def test_short_citation(self):
        self.assertEqual(bf.to_citation(self.db.get("knuth1984"), "short"),
                         "Knuth (1984)")
        self.assertEqual(bf.to_citation(self.db.get("doe2020"), "short"),
                         "Doe & Smith (2020)")
        self.assertEqual(bf.to_citation(self.db.get("lee2019"), "short"),
                         "Lee et al. (2019)")

    def test_clean_value(self):
        self.assertEqual(bf.clean_value(r"The {\TeX}book"), "The book")
        self.assertEqual(bf.clean_value(r"caf\'{e} \& bar"), "cafe & bar")
        self.assertEqual(bf.clean_value("a~b -- c"), "a b – c")

    def test_citation_no_year(self):
        db = bf.parse("@misc{a, author={Doe, Jane}, title={Notes}}")
        self.assertIn("(n.d.)", bf.to_citation(db.get("a")))

    def test_search(self):
        hits = bf.search_entries(self.db.entries, "nasa")
        self.assertEqual([e.key for e in hits], ["doe2020"])

    def test_stats(self):
        stats = bf.database_stats(self.db)
        self.assertEqual(stats["entries"], 3)
        self.assertEqual(stats["by_type"]["article"], 1)
        self.assertEqual((stats["year_min"], stats["year_max"]), (1984, 2020))


class TestCli(unittest.TestCase):
    def run_cli(self, args, text=SAMPLE):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "refs.bib"
            p.write_text(text, encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = bf.main([args[0], str(p), *args[1:]])
            return code, out.getvalue(), err.getvalue()

    def test_cli_list_and_cite(self):
        code, out, _ = self.run_cli(["list"])
        self.assertEqual(code, 0)
        self.assertIn("doe2020", out)
        code, out, _ = self.run_cli(["cite", "--style", "short"])
        self.assertIn("Knuth (1984)", out)

    def test_cli_format_sort(self):
        code, out, _ = self.run_cli(["format", "--sort", "year"])
        self.assertEqual(code, 0)
        self.assertLess(out.index("knuth1984"), out.index("doe2020"))

    def test_cli_check_ok_and_error(self):
        code, _, err = self.run_cli(["check"])
        self.assertEqual(code, 0)
        self.assertIn("0 error(s)", err)
        code, out, _ = self.run_cli(
            ["check"], "@article{a, title={T}}\n@article{a, title={U}}")
        self.assertEqual(code, 1)
        self.assertIn("duplicate", out)

    def test_cli_stats_json(self):
        code, out, _ = self.run_cli(["stats"])
        self.assertEqual(json.loads(out)["entries"], 3)

    def test_cli_missing_file(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = bf.main(["list", "/nonexistent/refs.bib"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
