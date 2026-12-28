---
name: status-board
description: Keep Mission Control project pages current. Use when a project starts or changes, a team reports progress, the owner needs to decide or review something, a BOARD ANSWER arrives, or a session resumes with answers waiting.
---

# Mission Control

The owner uses the overview to decide what needs attention. The main session updates the project. A lane is a separate Claude Code or Codex session working on one part. Have lanes put questions under NEEDS OWNER in their reports so the main session can ask once.

Use the owner's checkout of Mission Control. The commands below assume you are there. From another directory, replace `board.py` with its quoted absolute path. Keep the same data folder and port across sessions. Run `python board.py` for the command list.

## On start or resume

Run `python board.py collect` to pick up answers for this session. Act on each and record the result. Run `python board.py list` and `python board.py show ID` before creating anything. Reuse the existing project when the work belongs there.

## Keep the page current

Use one project for a job the owner would ask about by name. Give it a short, stable ID. Write the headline as one or two sentences about where things stand today. Explain what the owner can see or do. Keep file paths, code, commands and commit IDs out of page text.

```powershell
python board.py add garden --tab "Seed exchange" --name "Neighborhood seed exchange" --headline "We have enough seeds for 30 packets." --area home
python board.py team garden "Labels" --model Codex --doing "Counting the labels." --report "labels-report.md"
python board.py finding garden "Each packet needs a planting date."
python board.py next garden "Print the labels." "Pack the seeds."
```

Update the page when the facts change. Use `set ID --headline`, `finding ID --drop N` or `finding ID --replace` to remove stale information. Each `next` replaces the list. Use `finished` for a completed part. The report's first line should read `STATUS: WORKING`, `STATUS: BLOCKED` or `STATUS: DONE`. Without a report, use `team ID NAME --state working|blocked|done`.

Questions, reviews and blocked teams change the sign automatically. Use `set ID --state stuck` for trouble you can fix yourself, `parked` for an intentional pause and `flight` when work resumes.

Group a side issue under a topic. Run `python board.py topic garden labels --tab "Labels" --headline "We have two sizes."` and add `--topic labels` to questions, reviews, findings or next steps. References still belong to the project. When the issue is settled and answers are collected, run `python board.py settle garden labels "We chose the larger size."`

## Ask one question at a time

Give enough context in `--why` to decide without reading chat. Say what each choice changes. Mark the recommended choice with `--best` and use `--holds` for work that must wait. Keep working on independent tasks.

```powershell
python board.py ask garden pick "Which label size should we print?" --why "Both sizes fit the packets." --option "Large | Easier to read." --option "Small | Uses half the paper." --best 1 --holds "Printing the labels."
```

Use `several` for multiple choices or `yesno`, `text`, `date` or `number` for a direct answer. Use `review` when something is ready to try. Describe what is on screen, give one short action per line, then ask one question. Put the background in a finding. For long text, use `--why "@instructions.txt"`.

## Close the loop

A `BOARD ANSWER` message gives a reference. The owner can edit the answer until collection, so collect the current answer before acting. Check the project and question, especially if a session has restarted. The example below assumes the first question on a new project.

```powershell
python board.py collect garden/r1
```

After you have acted, record what happened with `python board.py outcome garden/r1 "Printed the large labels."` A message from **Tell Claude** works the same way with a reference such as `garden/n2`. For an answer received in chat use `heard REF "the owner's words"`. Use `withdraw REF` if a question no longer matters.

Finish with `python board.py finish garden --headline "All 30 packets are ready."` once every open item has been collected or withdrawn. The page moves to **Finished earlier** after a day. If a project tab goes missing, run `python board.py tabs` in the configured Orca setup.
