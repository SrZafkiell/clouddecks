# Architecture decision records

A decision that shapes more than one step of Clouddecks or of one of its tools is written
down here, in one short record, before the work that depends on it. The tool
repositories link to this folder instead of keeping records of their own.

## How a record is written

1. Copy [template.md](template.md) to `NNNN-short-title.md` with the next free number.
2. Fill in the context, the options and the decision, and name the plan step that asked
   for it. A new record starts as Proposed.
3. Open a pull request that adds the record and its row in the index below, and updates
   the decisions table of [PLAN.md](../PLAN.md). The record becomes Accepted when the
   maintainer accepts the decision; the pull request then says so.
4. An accepted record is never rewritten. A change of mind is a new record that marks
   the old one "Superseded by NNNN", and the old one links forward to it.

CI checks the records on every pull request: each one follows the template, the numbers
have no gap, and every record has its row in the index below and in the decisions table
of PLAN.md, with the same title, status and step. Run the check yourself, or let it write
the rows of the index from the records:

```
python scripts/adr_index.py
python scripts/adr_index.py --write
```

## Index

<!-- adr-index:start -->
| Number | Decision | Status | Step |
|---|---|---|---|
| [0001](0001-record-architecture-decisions.md) | Record architecture decisions | Accepted | P0-09 |
| [0002](0002-one-tool-one-binary.md) | One tool, one repository, one executable | Accepted | P0-10 |
| [0003](0003-stack-go-wails-react.md) | Stack: Go, Wails v3, React and TypeScript | Accepted | P0-11 |
| [0004](0004-deck-file-format.md) | Deck file format | Accepted | M02-01 |
| [0005](0005-session-manager-client.md) | Session Manager client: a worker process per tunnel | Accepted | M04-02 |
<!-- adr-index:end -->
