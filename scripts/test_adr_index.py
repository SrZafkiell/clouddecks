"""Tests for adr_index: the decision records, their index and the plan's table.

Run from the repository root:
    python -m unittest discover -s scripts -p "test_*.py"
"""
import contextlib
import io
import os
import shutil
import tempfile
import unittest

import adr_index
from adr_index import END, HEAD, START, index_problems, plan_problems, read_records, written


def record(number: int = 1, title: str = "Record decisions", status: str = "Accepted", step: str = "P0-09",
           date: str = "2026-11-27") -> str:
    return (f"# {number:04d}. {title}\n\n- Status: {status}\n- Date: {date}\n- Step: {step}\n"
            "- Decided by: the maintainer\n\n## Context\n\nWhy.\n\n## Options\n\nWhich.\n\n"
            "## Decision\n\nWhat.\n\n## Consequences\n\nWhat follows.\n")


def readme(rows: list[str]) -> str:
    return "\n".join(["# Records", "", "## Index", "", START, *HEAD, *rows, END, ""])


FILES = {
    "0001-record-decisions.md": record(),
    "0002-one-tool.md": record(2, "One tool, one executable", step="P0-10 (Hopdeck)"),
    "README.md": "",
    "template.md": "# NNNN. Title\n",
}
ROWS = ["| [0001](0001-record-decisions.md) | Record decisions | Accepted | P0-09 |",
        "| [0002](0002-one-tool.md) | One tool, one executable | Accepted | P0-10 |"]
PLAN = ("## Decisions\n\n| Decision | Status | Milestone |\n|---|---|---|\n"
        "| [Record decisions](adr/0001-record-decisions.md) | accepted | P0 |\n"
        "| [One tool; and more words](adr/0002-one-tool.md) | accepted | P0 |\n"
        "| A decision without a record yet | proposed | P0 |\n")


class RecordsTest(unittest.TestCase):
    def problems(self, **changed) -> list[str]:
        files = {**FILES, **{name.replace("_", "-") + ".md": text for name, text in changed.items()}}
        return read_records({name: text for name, text in files.items() if text is not None})[1]

    def assertFound(self, problems: list[str], *fragments: str) -> None:
        if not any(all(fragment in line for fragment in fragments) for line in problems):
            self.fail(f"no problem with {fragments!r} in:\n  " + "\n  ".join(problems or ["(no problems)"]))

    def test_good_records(self):
        records, problems = read_records(FILES)
        self.assertEqual(problems, [])
        self.assertEqual([entry.row for entry in records], ROWS)

    def test_the_first_line(self):
        for text in ("", "0001. Record decisions\n", "# Record decisions\n", "#0001. Record decisions\n",
                     "# 1. Record decisions\n"):
            self.assertFound(self.problems(**{"0001_record_decisions": text}),
                             "0001-record-decisions.md: the first line is not '# NNNN. Title'")

    def test_the_number_of_the_heading_is_the_number_of_the_file(self):
        self.assertFound(self.problems(**{"0001_record_decisions": record(7)}),
                         "the heading says 0007, and the file name 0001")

    def test_a_title_cannot_hold_a_bar(self):
        self.assertFound(self.problems(**{"0001_record_decisions": record(title="This | that")}), "holds a '|'")

    def test_the_header_lines(self):
        text = record().replace("- Date: 2026-11-27\n", "")
        self.assertFound(self.problems(**{"0001_record_decisions": text}), "the header lines are not, in order")
        swapped = record().replace("- Status: Accepted\n- Date: 2026-11-27\n",
                                   "- Date: 2026-11-27\n- Status: Accepted\n")
        self.assertFound(self.problems(**{"0001_record_decisions": swapped}), "the header lines are not, in order")
        twice = record().replace("- Step: P0-09\n", "- Step: P0-09\n- Step: P0-10\n")
        self.assertFound(self.problems(**{"0001_record_decisions": twice}), "the header lines are not, in order")

    def test_the_status(self):
        for status in ("accepted", "Done", "Superseded", "Superseded by 2", "Accepted, for now"):
            self.assertFound(self.problems(**{"0001_record_decisions": record(status=status)}), "the status is not")
        for status in ("Proposed", "Rejected", "Deprecated", "Superseded by 0002"):
            self.assertEqual(self.problems(**{"0001_record_decisions": record(status=status)}), [], status)

    def test_a_superseded_record_names_a_newer_record(self):
        self.assertFound(self.problems(**{"0001_record_decisions": record(status="Superseded by 0009")}),
                         "superseded by 0009, which does not exist")
        self.assertFound(self.problems(**{"0002_one_tool": record(2, status="Superseded by 0001")}),
                         "superseded by 0001, which is not a newer record")
        self.assertFound(self.problems(**{"0002_one_tool": record(2, status="Superseded by 0002")}),
                         "which is not a newer record")

    def test_the_date(self):
        for date in ("27 November 2026", "2026-13-01", "2026-02-30", ""):
            self.assertFound(self.problems(**{"0001_record_decisions": record(date=date or "none")}),
                             "the date does not start with a day")
        later = record(date="2026-11-26 (decided), recorded later")
        self.assertEqual(self.problems(**{"0001_record_decisions": later}), [])

    def test_the_step(self):
        for step in ("the first one", "p0-09", "P0", "09", "P0-09 and P0-10", "P0-09 ()"):
            self.assertFound(self.problems(**{"0001_record_decisions": record(step=step)}), "the step is not the ID")
        for step in ("P0-09", "M02-01 (Hopdeck)", "R1-03", "M04-A"):
            self.assertEqual(self.problems(**{"0001_record_decisions": record(step=step)}), [], step)

    def test_the_sections(self):
        missing = record().replace("## Options\n\nWhich.\n\n", "")
        self.assertFound(self.problems(**{"0001_record_decisions": missing}), "the sections are not, in order")
        extra = record() + "\n## Notes\n\nMore.\n"
        self.assertFound(self.problems(**{"0001_record_decisions": extra}), "the sections are not, in order")
        deeper = record() + "\n### A part of the consequences\n\nMore.\n"
        self.assertEqual(self.problems(**{"0001_record_decisions": deeper}), [])

    def test_the_numbers_have_no_gap_and_no_copy(self):
        self.assertFound(self.problems(**{"0004_later": record(4)}), "0004-later.md: the numbers have a gap",
                         "should be 0003")
        self.assertFound(self.problems(**{"0002_again": record(2)}), "0002-again.md: the number 0002 is used twice")
        self.assertFound(self.problems(**{"0001_record_decisions": None}), "0002-one-tool.md: the numbers have a gap")

    def test_the_folder_holds_nothing_else(self):
        for name in ("notes", "0003_Upper", "003_short", "0003"):
            self.assertFound(self.problems(**{name: "text"}), "the folder holds only records")
        self.assertFound(read_records({**FILES, "drafts": ""})[1], "drafts: the folder holds only records")
        self.assertFound(self.problems(README=None), "README.md: the file is missing")
        self.assertFound(self.problems(template=None), "template.md: the file is missing")


class IndexTest(unittest.TestCase):
    def setUp(self) -> None:
        self.records = read_records(FILES)[0]

    def test_an_index_in_step(self):
        self.assertEqual(index_problems(readme(ROWS), self.records), [])

    def test_a_missing_row(self):
        problems = index_problems(readme(ROWS[:1]), self.records)
        self.assertEqual(problems[0], f"docs/adr/README.md: the index lacks the row: {ROWS[1]}")
        self.assertIn("--write", problems[-1])

    def test_a_row_without_a_record_and_a_changed_row(self):
        stale = ROWS[1].replace("Accepted", "Proposed")
        problems = index_problems(readme([ROWS[0], stale, "| [0003](0003-gone.md) | Gone | Accepted | P0-11 |"]),
                                  self.records)
        self.assertIn(f"docs/adr/README.md: the index lacks the row: {ROWS[1]}", problems)
        self.assertIn(f"docs/adr/README.md: the index has a row that no record gives: {stale}", problems)
        self.assertTrue(any("0003-gone.md" in line for line in problems))

    def test_rows_in_another_order(self):
        problems = index_problems(readme(ROWS[::-1]), self.records)
        self.assertIn("not in the order of the records", problems[0])

    def test_the_markers(self):
        for text in ("# Records\n", readme(ROWS).replace(END, ""), readme(ROWS) + START + "\n",
                     "\n".join([END, *HEAD, *ROWS, START])):
            self.assertEqual(len(index_problems(text, self.records)), 1)
            self.assertIn("the index has no", index_problems(text, self.records)[0])
            self.assertIsNone(written(text, self.records))

    def test_the_rows_are_written_from_the_records(self):
        fresh = written(readme(["| old |"]), self.records)
        self.assertEqual(fresh, readme(ROWS))
        self.assertEqual(index_problems(fresh, self.records), [])


class PlanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.records = read_records(FILES)[0]

    def test_a_plan_in_step(self):
        self.assertEqual(plan_problems(PLAN, self.records), [])

    def test_a_record_the_plan_does_not_list(self):
        plan = PLAN.replace("| [One tool; and more words](adr/0002-one-tool.md) | accepted | P0 |\n", "")
        self.assertEqual(plan_problems(plan, self.records),
                         ["docs/PLAN.md: the decisions table has 0 rows that link to adr/0002-one-tool.md, "
                          "and needs one"])

    def test_a_record_listed_twice(self):
        plan = PLAN + "| [Again](adr/0001-record-decisions.md) | accepted | P0 |\n"
        self.assertIn("has 2 rows", plan_problems(plan, self.records)[0])

    def test_another_status(self):
        plan = PLAN.replace("| accepted | P0 |\n| [One", "| proposed | P0 |\n| [One")
        self.assertEqual(plan_problems(plan, self.records),
                         ["docs/PLAN.md: the decisions table says 'proposed' for adr/0001-record-decisions.md, "
                          "and the record says 'Accepted'"])

    def test_a_link_to_no_record(self):
        plan = PLAN + "| [Gone](adr/0009-gone.md) | accepted | P0 |\n"
        self.assertEqual(plan_problems(plan, self.records),
                         ["docs/PLAN.md: the decisions table links to adr/0009-gone.md, which is not a record"])


class MainTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = tempfile.mkdtemp(prefix="clouddecks-adr-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        os.makedirs(os.path.join(self.root, "docs", "adr"))
        for name, text in {**FILES, "README.md": readme(ROWS)}.items():
            self.write(f"docs/adr/{name}", text)
        self.write("docs/PLAN.md", PLAN)

    def write(self, path: str, text: str) -> None:
        with open(os.path.join(self.root, *path.split("/")), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)

    def run_main(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        code = adr_index.main(["adr_index.py", *args], root=self.root, out=out)
        return code, out.getvalue()

    def test_a_repository_in_step(self):
        self.assertEqual(self.run_main(), (0, "Decision records: 2 records, each with its row in the index "
                                              "and in the plan.\n"))

    def test_problems_give_exit_code_1(self):
        self.write("docs/adr/README.md", readme(ROWS[:1]))
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("Decision records: 2 problems", out)
        self.assertIn("the index lacks the row", out)

    def test_write_brings_the_index_in_step(self):
        self.write("docs/adr/README.md", readme(["| old |"]))
        code, out = self.run_main("--write")
        self.assertEqual(code, 0, out)
        self.assertIn("wrote the rows of docs/adr/README.md", out)
        self.assertEqual(self.run_main(), (0, "Decision records: 2 records, each with its row in the index "
                                              "and in the plan.\n"))
        self.assertEqual(self.run_main("--write")[1].count("wrote"), 0)

    def test_a_folder_inside_is_reported(self):
        os.makedirs(os.path.join(self.root, "docs", "adr", "drafts"))
        code, out = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("drafts: the folder holds only records", out)

    def test_windows_line_endings_are_read(self):
        with open(os.path.join(self.root, "docs", "adr", "0001-record-decisions.md"), "w", encoding="utf-8",
                  newline="\r\n") as handle:
            handle.write(record())
        self.assertEqual(self.run_main()[0], 0)

    def test_usage(self):
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.assertEqual(adr_index.main(["adr_index.py", "--other"], root=self.root), 2)
        self.assertIn("usage:", said.getvalue())

    def test_this_repository_is_in_step(self):
        out = io.StringIO()
        self.assertEqual(adr_index.main(["adr_index.py"], out=out), 0, out.getvalue())


if __name__ == "__main__":
    unittest.main()
