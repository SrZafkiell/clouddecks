#!/usr/bin/env python3
"""Check the decision records in docs/adr against their index and the plan.

    python scripts/adr_index.py          check; exit code 1 when something is wrong
    python scripts/adr_index.py --write  rewrite the rows of the index from the records

A record is docs/adr/NNNN-short-title.md. The check holds each record to the template
(docs/adr/template.md) and keeps three places in step with one another:

- the records: numbered from 0001 without a gap; the number of the heading equal to the
  number of the file; the header lines Status, Date, Step and Decided by; and the four
  sections of the template, in order;
- the index in docs/adr/README.md, between its two marker comments: one row per record,
  in order, with the title, the status and the step of the record;
- the decisions table of docs/PLAN.md: one row that links to each record, with its
  status.

A record that was superseded names the record that replaces it, which exists and is
newer. The folder holds nothing but records, the template and the index.
"""
from __future__ import annotations

import datetime
import os
import re
import sys
from dataclasses import dataclass

FOLDER = "docs/adr"
INDEX = "docs/adr/README.md"
PLAN = "docs/PLAN.md"
OTHER_FILES = ("README.md", "template.md")
START, END = "<!-- adr-index:start -->", "<!-- adr-index:end -->"
HEAD = ["| Number | Decision | Status | Step |", "|---|---|---|---|"]
SECTIONS = ["Context", "Options", "Decision", "Consequences"]
FIELDS = ["Status", "Date", "Step", "Decided by"]
NAME = re.compile(r"(\d{4})-[a-z0-9]+(?:-[a-z0-9]+)*\.md")
HEADING = re.compile(r"# (\d{4})\. (\S.*)")
FIELD = re.compile(r"- (Status|Date|Step|Decided by): (\S.*)")
STATUS = re.compile(r"Proposed|Accepted|Rejected|Deprecated|Superseded by (\d{4})")
STEP = re.compile(r"([A-Z][A-Z0-9]*-[A-Z0-9]+)(?: \(\S.*\))?")
PLAN_ROW = re.compile(r"\|[^|]*\]\(adr/(\d{4}-[^)\s]+\.md)\)\s*\|\s*([^|]*?)\s*\|")


@dataclass(frozen=True)
class Record:
    number: int
    name: str  # the file name
    title: str
    status: str
    step: str  # the ID of the plan step, without what follows it

    @property
    def row(self) -> str:
        return f"| [{self.number:04d}]({self.name}) | {self.title} | {self.status} | {self.step} |"


def read_record(name: str, text: str) -> tuple[Record | None, list[str]]:
    """A record from its file, with what is wrong with it. None when it cannot be listed."""
    problems = []
    number = int(NAME.fullmatch(name).group(1))
    lines = text.split("\n")
    heading = HEADING.fullmatch(lines[0]) if lines else None
    if not heading:
        return None, [f"{name}: the first line is not '# NNNN. Title'"]
    if int(heading.group(1)) != number:
        problems.append(f"{name}: the heading says {heading.group(1)}, and the file name {number:04d}")
    title = heading.group(2).strip()
    if "|" in title:
        problems.append(f"{name}: the title holds a '|', which breaks the tables that list it")
    sections = [line[3:].strip() for line in lines if line.startswith("## ")]
    first_section = next((i for i, line in enumerate(lines) if line.startswith("## ")), len(lines))
    fields: dict[str, str] = {}
    order = []
    for line in lines[1:first_section]:
        field = FIELD.fullmatch(line)
        if field:
            order.append(field.group(1))
            fields.setdefault(field.group(1), field.group(2).strip())
    if order != FIELDS:
        problems.append(f"{name}: the header lines are not, in order: " + ", ".join(FIELDS))
    if sections != SECTIONS:
        problems.append(f"{name}: the sections are not, in order: " + ", ".join(SECTIONS))
    status = fields.get("Status", "")
    if not STATUS.fullmatch(status):
        problems.append(f"{name}: the status is not Proposed, Accepted, Rejected, Deprecated or 'Superseded by NNNN'")
    try:
        datetime.date.fromisoformat(fields.get("Date", "")[:10])
    except ValueError:
        problems.append(f"{name}: the date does not start with a day written as YYYY-MM-DD")
    step = STEP.fullmatch(fields.get("Step", ""))
    if not step:
        problems.append(f"{name}: the step is not the ID of a plan step, such as M02-01")
    return Record(number, name, title, status, step.group(1) if step else ""), problems


def read_records(files: dict[str, str]) -> tuple[list[Record], list[str]]:
    """The records of the folder, in order, and everything wrong with them. files maps
    each file name of docs/adr to its text."""
    problems, records = [], []
    for name in sorted(files):
        if name in OTHER_FILES:
            continue
        if not NAME.fullmatch(name):
            problems.append(f"{name}: the folder holds only records named NNNN-short-title.md, "
                            "the template and the index")
            continue
        record, found = read_record(name, files[name])
        problems.extend(found)
        if record:
            records.append(record)
    for name in OTHER_FILES:
        if name not in files:
            problems.append(f"{name}: the file is missing")
    numbers = [record.number for record in records]
    for position, record in enumerate(records, start=1):
        if numbers.count(record.number) > 1:
            problems.append(f"{record.name}: the number {record.number:04d} is used twice")
        elif record.number != position:
            problems.append(f"{record.name}: the numbers have a gap: this record should be {position:04d}")
    by_number = {record.number: record for record in records}
    for record in records:
        superseded = STATUS.fullmatch(record.status)
        if superseded and superseded.group(1):
            other = int(superseded.group(1))
            if other not in by_number:
                problems.append(f"{record.name}: it is superseded by {other:04d}, which does not exist")
            elif other <= record.number:
                problems.append(f"{record.name}: it is superseded by {other:04d}, which is not a newer record")
    return records, problems


def index_rows(readme: str) -> list[str] | None:
    """The lines between the two markers of the index; None when the markers are not
    there once each, in order."""
    lines = readme.split("\n")
    if lines.count(START) != 1 or lines.count(END) != 1 or lines.index(START) > lines.index(END):
        return None
    return lines[lines.index(START) + 1 : lines.index(END)]


def index_problems(readme: str, records: list[Record]) -> list[str]:
    rows = index_rows(readme)
    if rows is None:
        return [f"{INDEX}: the index has no '{START}' line followed by a '{END}' line"]
    wanted = HEAD + [record.row for record in records]
    if rows == wanted:
        return []
    problems = []
    for line in wanted:
        if line not in rows:
            problems.append(f"{INDEX}: the index lacks the row: {line}")
    for line in rows:
        if line not in wanted:
            problems.append(f"{INDEX}: the index has a row that no record gives: {line}")
    if not problems:
        problems.append(f"{INDEX}: the rows of the index are not in the order of the records")
    return [*problems, f"{INDEX}: write the rows again with: python scripts/adr_index.py --write"]


def plan_problems(plan: str, records: list[Record]) -> list[str]:
    """Each record has one row in the decisions table of the plan, with its status."""
    problems = []
    rows: dict[str, list[str]] = {}
    for name, status in PLAN_ROW.findall(plan):
        rows.setdefault(name, []).append(status)
    for record in records:
        statuses = rows.pop(record.name, [])
        if len(statuses) != 1:
            problems.append(f"{PLAN}: the decisions table has {len(statuses)} rows that link to adr/{record.name}, "
                            "and needs one")
        elif statuses[0] != record.status.lower():
            problems.append(f"{PLAN}: the decisions table says '{statuses[0]}' for adr/{record.name}, "
                            f"and the record says '{record.status}'")
    for name in sorted(rows):
        problems.append(f"{PLAN}: the decisions table links to adr/{name}, which is not a record")
    return problems


def written(readme: str, records: list[Record]) -> str | None:
    """The index file with its rows written from the records; None without the markers."""
    if index_rows(readme) is None:
        return None
    lines = readme.split("\n")
    start, end = lines.index(START), lines.index(END)
    return "\n".join([*lines[: start + 1], *HEAD, *[record.row for record in records], *lines[end:]])


def read(path: str) -> str:
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read().replace("\r\n", "\n")


def main(argv: list[str], root: str | None = None, out=None) -> int:
    out = sys.stdout if out is None else out
    if argv[1:] not in ([], ["--write"]):
        print(f"usage: python {argv[0]} [--write]", file=sys.stderr)
        return 2
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    folder = os.path.join(root, *FOLDER.split("/"))
    files = {name: read(os.path.join(folder, name)) for name in sorted(os.listdir(folder))
             if os.path.isfile(os.path.join(folder, name))}
    for name in sorted(os.listdir(folder)):
        if not os.path.isfile(os.path.join(folder, name)):
            files[name] = ""  # a folder inside docs/adr is reported like a wrong file name
    records, problems = read_records(files)
    index_path = os.path.join(root, *INDEX.split("/"))
    readme = files.get("README.md", "")
    if argv[1:] == ["--write"] and "README.md" in files:
        fresh = written(readme, records)
        if fresh is not None and fresh != readme:
            with open(index_path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(fresh)
            readme = fresh
            print(f"wrote the rows of {INDEX}", file=out)
    if "README.md" in files:
        problems.extend(index_problems(readme, records))
    problems.extend(plan_problems(read(os.path.join(root, *PLAN.split("/"))), records))
    if problems:
        print(f"Decision records: {len(problems)} problem{'' if len(problems) == 1 else 's'}", file=out)
        for problem in problems:
            print("  " + problem, file=out)
        return 1
    print(f"Decision records: {len(records)} records, each with its row in the index and in the plan.", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
