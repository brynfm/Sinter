# Changelog

What each version of the Sinter extension changed, newest first. A landed change adds one line under Unreleased; a
release gives those lines a version and a date. After any update, run "Developer: Reload Window" in VS Code.

Versions 1.2.0 to 1.10.0 were written up afterwards from the commit history, so they may miss small changes.

## Unreleased

## 1.13.2 (2026-12-22)

### Changed

- The line about an extension with other files than Sinter's now says to run its command in the Sinter folder, and
  names code-server's command where it was found.

## 1.13.1 (2026-12-22)

### Added

- `sinter.py install` and `sinter.py status` say when the extension here has the same version as Sinter's but other
  files, and name the command that puts Sinter's copy in place. A changed extension now always gets a new version.

## 1.13.0 (2026-12-22)

### Added

- Sinter Workspace shows a Roles section: who holds each role, with one "Continue in" entry per chat. "Copy command" copies the lines to paste in a terminal; "Copy prompt", shown when the role has a handoff note, copies the prompt to paste in the chat. A chat whose app cannot hold a role yet says so and has no command to copy. Nothing is run or sent.
- The extension checks for a Sinter update in the background when it starts and once a day. When one is waiting, a
  "Sinter update" item appears in the status bar, a notice offers it at most once a week, and the session board shows
  an Update Sinter button. Each one asks VS Code to confirm first, then runs the update in a terminal where you see
  what it does. When the update ends, VS Code offers to reload the window, or says it did not finish.
- The session board shows your usage level: `L1` to `L4` beside the clock, and a Level row first under Accounts with a
  button for each level. A button asks VS Code to confirm first, then changes the level in a terminal where you see
  what it does. When your largest tracked plan fits another level, the row says so until you change or keep yours.

### Removed

- The role control panel, which never had a live source, and its handoff and policy review requests are gone from the Workspace panel.

## 1.12.3 (2026-12-15)

### Fixed

- When a session cannot reopen, the board's recover and forget commands name it by its id, never by its name, so
  a name with quotes or other shell characters can no longer break the command or run something else.

## 1.12.2 (2026-12-15)

### Fixed

- When the Workspace panel cannot show the local jobs, it says why: a broken project link, too many open jobs and
  asks to show, or no session yet in this folder.

## 1.12.1 (2026-12-15)

### Fixed

- The Workspace and New Project look for Python 3.13 or later from python.org in the per-user installer folder
  first, then the all-users one, then the Python install manager, and take the newest usable version in the first
  place that has one. They skip builds this computer cannot run and never use a Python inside the open project.
  When none is found they say so by name, and a Python in a linked or redirected folder gets its own message.
- The Workspace live view keeps working in projects with a long session history or a moved folder.
- Agents started from the Workspace get your proxy, certificate and config-folder settings.
- The terminal views tell a broken project link apart from a missing one.
- A terminal the coordinator asks to close is closed and forgotten once its tmux session has stopped, even if it
  was clicked into at that moment.
- A close ask left half taken by a window that stopped is put back the next time a window watches the board, or
  cleared when a newer ask is waiting.

## 1.12.0 (2026-12-15)

### Changed

- The board reads project databases that hold project roles (the coordinator role and who holds it), so it
  stays available after the Sinter update that adds them. An older extension shows the board as unavailable
  until it is updated.

## 1.11.0 (2026-12-15)

### Added

- "Open Board in Editor Tab", "Move Board…", "Move Chats and Roles…" and "Reset Sinter View Places" commands, so the
  board and the chats list can sit wherever there is room.

### Changed

- The chats list and Workspace re-read sessions only while one of them is on screen, and at most once every five
  seconds. A hidden view catches up when you open it.
- Continue a Role checks that you are in the right project before it resumes, and ignores role notes that are out of
  date.
- Coming back to a role shows a few of its live jobs.
- A link to one request opens that request. The list of everything unanswered is shown separately.
- Requests on the Workspace page and the terminal board say to answer in the asking chat, and the Workspace page opens
  that chat.
- The Workspace page keeps its tools (Board, Terminal board, Machine, Connections, Images, Theme Studio, New project)
  in one row at the foot, so the top shows the work.
- "New Terminal Chat" is now "Start a Chat in a Terminal" and "Resume in Terminal…" is "Continue a Past Chat in a
  Terminal…", with a line of help on the page.
- The README says where the board starts in VS Code older than 1.106: in the Explorer view on the left, because
  those versions cannot add to the right side bar.

### Removed

- The "Show Codex Sidebar" command and its buttons.

## 1.10.0 (2026-12-14, reconstructed)

### Added

- Continue a Role: pick a project role in the Workspace and carry on from its handover note, with its open jobs
  linked. It copies the prompt for you to paste into a chat. It does not hand the role over.
- The commands "Show Claude Sessions" and "Show Codex Sidebar".

### Changed

- "New Chat" is now "New Terminal Chat", and "Resume in Tool…" is now "Resume in Terminal…".

## 1.9.0 (2026-12-13, reconstructed)

### Added

- A Sinter icon in the Activity Bar with a "Chats and roles" list.
- The two Side themes for the editor.

### Changed

- The Workspace groups owners by the work they hold.

## 1.8.0 (2026-12-13, reconstructed)

### Added

- Project themes and your own artwork for the Workspace, the board and the roadmap, set in the Theme Studio.

### Changed

- Sessions that open and close automatically do so only in the window of the project that asked, and only for the
  request in hand.

## 1.7.0 (2026-12-13, reconstructed)

### Added

- New Project: start a project from a template in VS Code. The Zed workspace offers the same templates.

## 1.6.0 (2026-12-13, reconstructed)

### Added

- A one-time hardware check in the Workspace. `sinter.py hardware` gives the same report in a terminal.

## 1.5.0 (2026-12-13, reconstructed)

### Added

- Optional CPU and memory readings on a timer, in the Workspace and the terminal view.

## 1.4.0 (2026-12-13, reconstructed)

### Changed

- Closing a terminal from the Workspace first checks that it is the session it was asked to close.

## 1.3.0 (2026-12-13, reconstructed)

### Added

- Machine readings in the Workspace, read on this computer only.

### Changed

- The Workspace lists only the jobs the current project may see. It reads the session store in both its current and
  its previous layout.

## 1.2.0 (2026-12-13, reconstructed)

### Added

- The Sinter Workspace, an editor tab beside the side-bar board. Windows only.
- Terminals for Pi, Claude, Codex and Antigravity sessions, started from the Workspace.
- Jobs on this computer shown in the Workspace.
- Image comparisons, side by side.
- A Connections page listing what each harness can connect to. It gives guidance and connects nothing itself.
