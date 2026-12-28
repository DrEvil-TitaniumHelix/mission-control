# Mission Control

When several coding sessions are running, the hardest part can be remembering which one needs you next. Mission Control puts their questions at the top of a local overview. Open a project to see what changed, who is working, what they found and what comes next. Answer there and the session can pick up the decision.

The person who directed the work put it this way.

> it finally helps me understand and run multiple projects and guides my focus so I can remain coherent

[Watch the walkthrough](VIDEO_LINK)

## Try it free in three steps

The demo needs Windows, 64-bit Python 3.11 or newer and a modern browser. It uses the Python standard library. You can try it without an account, an AI session or an API key.

1. Download or clone this repository and open PowerShell in its folder. Start with a fresh shell so the settings below have their defaults.
2. Load six fictional projects and one earlier project with `python sample.py`. The loader refuses to replace existing projects.
3. Run `python quiet_server.py` and open [the overview](http://127.0.0.1:8942/). Leave PowerShell running. Press Ctrl+C there when you finish.

Open **Book fair**, choose a checkout location and send your answer. Change it if you like. In a second PowerShell window in the same folder, try the session's side of the exchange.

```powershell
$env:FLIGHTDECK_QUIET = "1"
python board.py collect fair/r1
python board.py outcome fair/r1 "Marked the chosen spot on the floor plan."
```

Look under **Done** on the project page. The demo keeps changes in `sample-data`. It sends no messages, opens no tabs and leaves voice typing off. Run just `python quiet_server.py` to return to it.

## Use it with your own projects

For the full workflow, use Orca on Windows with its command-line tool and a Claude Code session. A **lane** is a separate session working on part of a project. Lanes can use Claude Code or Codex. Mission Control makes no model API calls. Your coding tools have their own access requirements.

Open the repository in a fresh PowerShell terminal in the Orca workspace where you want the tabs. Run these commands there with demo mode off.

```powershell
python board.py server start
python board.py add garden --tab "Seed exchange" --name "Neighborhood seed exchange" --headline "We have seeds for 30 packets."
python board.py ask garden yesno "Print planting dates on the packets?" --why "Dates will help first-time growers." --best yes
```

The server keeps an overview and a tab for each active project in the right panel. You can also open [the local page](http://127.0.0.1:8941/). Run `python board.py tabs` to repair the tabs, `python board.py server status` to see the address or `python board.py server stop` to stop. Most commands start the server if needed.

Give your main Claude Code session the full path to `board.py` and ask it to read and follow [the session skill](skills/status-board/SKILL.md). You can also copy the `status-board` folder into your Claude Code skills directory. The main session updates the headline, records findings and replaces the next steps as work changes. It can link a team to a lane's report with `--report`. Run `python board.py` to see every command.

### Where your answer goes

A question gets a reference such as `garden/r1`. The page saves your answer locally and the server sends a **BOARD ANSWER** message through Orca. It looks for the asking session by terminal, pane and workspace, then tries the project owner. If nobody is available, it retries. After ten minutes it can also try the workspace holding the tabs. **Tell Claude** sends a note to the project owner or, from the overview, to the main workspace.

You can change an answer until the session runs `collect`. The session then acts and uses `outcome` to put the result on the page. On restart, `python board.py collect` picks up waiting answers for that session. You can inspect answers without claiming them with `python board.py collect --all --peek`.

### Read the overview

| Sign | Meaning |
| --- | --- |
| Red **?** | A decision or fact is needed from you. |
| Blue **◉** | Something is ready for you to review. Other work can continue. |
| Pink **!** | A team is stuck and working on the problem. |
| Green **➤** | Work is in flight. |
| Gray **‖** | The project is parked. |
| **✓** | Work is complete. The page moves to **Finished earlier** after a day. |

A **blue dot** marks changes since your last look. A **number** counts open items. The **green ring** pulses while a team reports work in progress. Without a readable report, a manual working mark lasts a day. The optional icon shows the project's area. The processor line measures the whole computer. It leaves usage unassigned when individual project figures are unavailable.

## Settings

Set environment variables before starting the server. Use the same data folder, port and mode in every session. For multiple workspaces, set `FLIGHTDECK_WORKSPACE` consistently or start the server from the workspace you want first. If you change settings, stop the server with the old settings before starting it again.

| Variable | Default and purpose |
| --- | --- |
| `FLIGHTDECK_DATA` | `data` beside the code, or `sample-data` in the demo. Use an absolute path for a different private folder. |
| `FLIGHTDECK_PORT` | `8941`, or `8942` in the demo. The server listens on `127.0.0.1`. |
| `FLIGHTDECK_QUIET` | Off. Set to `1` for demo commands. Both `sample.py` and `quiet_server.py` select this mode automatically. Explicit folder and port settings still apply. |
| `FLIGHTDECK_WORKSPACE` | The launching terminal's `ORCA_WORKTREE_ID` or `ORCA_WORKSPACE_ID`. Outside Orca, supply a worktree ID or the main workspace's absolute folder path to enable automatic tabs. |
| `FLIGHTDECK_FROM` | The receiving terminal's own handle. Set this to a valid Orca terminal handle to use another sender. |
| `FLIGHTDECK_ORCA` | `%LOCALAPPDATA%\Programs\orca\resources\bin\orca.exe`. Override for a different CLI installation. |
| `FLIGHTDECK_PROFILE` | `%APPDATA%\orca\profiles\local-default`. The server reads the local panel layout here to track tabs and what you have seen. Layout detection depends on Orca's profile format. |
| `FLIGHTDECK_HEALTH` | Unset. To show the optional backup dot, point it at a JSON report like `health_report` in `test_board.py`. A missing or three-hour-old report shows red when enabled. |
| `FLIGHTDECK_CHROME` | Tests only. Defaults to `%ProgramFiles%\Google\Chrome\Application\chrome.exe`. |
| `FLIGHTDECK_DOT_SHOTS` | Tests only. Set to an existing folder to save two pictures of the optional status display. |

Use this on a trusted computer. The local server has no login. Project files can contain answers, terminal details and paths. Drafts stay in browser storage. Keep your data folders private. In full mode the microphone button uses Windows voice typing with Windows+H.

## Tests and license

Run `python -B test_board.py` on Windows with Chrome installed. The tests use temporary data and local ports, a headless browser, and substitutes for Orca messages and voice typing.

AI coding agents wrote Mission Control under the direction of the person who uses it to manage their projects. Released under the [MIT License](LICENSE).
