# Changelog

What each version of the Sinter extension changed, newest first. A landed change adds one line under Unreleased; a
release gives those lines a version and a date. After any update, run "Developer: Reload Window" in VS Code.

Versions 1.2.0 to 1.10.0 were written up afterwards from the commit history, so they may miss small changes.

## Unreleased

## 1.15.28 (2026-12-25)

### Changed

- The question whether a branch may land names the files your chats load from that landing on, changed in it or not.

## 1.15.27 (2026-12-25)

### Changed

- The board viewer reads the session store of this version, which also keeps what was decided for you.

## 1.15.26 (2026-12-25)

### Fixed

- A VS Code window in the background no longer stops looking after your backup coordinator when one look could not
  read which chat you picked.

## 1.15.25 (2026-12-25)

### Added

- While a chat outside Claude, such as Codex, coordinates your project, the VS Code window keeps the board up to date about every
  two minutes, with no Claude chat open. What you press in the side bar is applied then too, and a closed Claude chat is opened
  when the coordinator's plan has a job for it.

### Fixed

- The side bar no longer counts something you pressed as pending after ten minutes, when it has lapsed.
- On Windows, two VS Code windows on one project could both take the request to open a closed chat, and then neither opened it.
  Now only one takes it.

## 1.15.24 (2026-12-24)

### Fixed

- The messages about an install that reported a problem, a Sinter folder that is not recorded and a guide or clone that
  was not found give the command for Claude Code's part. The shorter command means another tool where that tool is your
  main one.

## 1.15.23 (2026-12-24)

### Fixed

- When you start a new project, your organisation's own stacks are found on every Sinter install, Codex's included. They
  were looked for in Claude Code's folder.

## 1.15.22 (2026-12-24)

### Changed

- When a Codex chat took over as your backup coordinator and this computer has Codex only as a VS Code extension, the note
  points to Codex's list in VS Code. It named a command that is not there.

## 1.15.21 (2026-12-24)

### Fixed

- When the coordinator is silent and your backup can't take over, VS Code asks you up to 10 minutes sooner than before.
- A command in a terminal that Sinter opens no longer starts a file of the same name that lies in the project's folder. To run
  such a file on purpose in Command Prompt, type `.\` before its name.
- In those terminals, PowerShell ones too, a batch file that calls the one beside it by its bare name (`call inner.bat`) now fails.
  Write `call .\inner.bat` in it, or run it in a terminal that VS Code itself opened. Terminals that were open before the update
  change only once you close them and open them again.

## 1.15.20 (2026-12-24)

### Changed

- When your coordinator is a Codex chat and offers a new chat, VS Code's question names the Codex chat that made the offer.
- The question also says which core role a new Claude chat gets, when the offer gives it one.

## 1.15.19 (2026-12-24)

### Added

- "Pick the Backup Coordinator…" in the command palette and in the board's menu. The chat you pick takes the coordinator's
  seat by itself when the coordinator is at its usage limit, or when it is closed or silent and a chat waits for it. For now
  you can pick one on Windows only.
- VS Code says when your backup took over. It asks once whether to move the seat back when the former coordinator can answer
  again.
- While a backup is picked, VS Code also checks on the coordinator from a window in the background.

### Changed

- The question about a coordinator that can't answer says when your backup takes over. At a usage limit, or when the
  coordinator is silent, the question first gives the backup time to take over.

## 1.15.18 (2026-12-24)

### Added

- When a Codex chat asks to join a project's messages, VS Code asks you whether to let it in, and says whether Sinter can see
  that you opened it. The chat's code still works, and is the only way in for a chat that was shut out before.
- While a chat outside Claude coordinates, VS Code asks you about a landing that changes files which guard Sinter. It names
  every file that only you may change, and **Show the files** lists them all.

### Changed

- VS Code shows one of its questions about the coordinator's seat, a joining chat or a landing at a time. One you leave open
  holds back the next for a few minutes.
- When you let a Codex chat in with a press and it takes the coordinator's seat, VS Code says how it was let in.

## 1.15.17 (2026-12-24)

### Added

- VS Code asks whether the coordinator's seat should move when the coordinator can't answer and a chat is waiting for it:
  at its usage limit, closed, silent for a while, or when nobody holds the seat. You press the chat that takes over, or open
  the coordinator's closed chat again. You are asked once each time it happens.
- "Move the Coordinator's Seat…" also works when nobody holds the seat.

### Changed

- Where Sinter can't tell that a press in VS Code is yours, "Move the Coordinator's Seat…" opens a terminal with the line
  that moves the seat. You press Enter there and type the code it shows. Before, it only said what to ask the coordinator.
- When the seat moved by a code you typed, VS Code and the chat that had the seat say so. A seat nobody held is named too.

## 1.15.16 (2026-12-24)

### Added

- "Move the Coordinator's Seat…" in the command palette and in the board's menu. You pick the chat that takes the seat:
  one that held it before, or a new Codex or Claude chat, and then confirm the move. The coordinator keeps the seat until
  that chat takes it. For now this works on Windows; elsewhere the command says what to ask the coordinator instead.
- On Windows, when you press Start for a chat that takes the seat, or for a Codex chat that joins without a code, Sinter
  first checks that the press came from you. If it can't tell, nothing starts, and the message gives the reason and a line
  you can run in your own terminal. A chat offered from another Claude account starts as before, without this check.

## 1.15.15 (2026-12-24)

### Added

- The question for an offered Codex chat says when the chat joins this project's messages without a code. A press on that
  question lets it in, so you carry no code. Where Sinter can't do that, the chat shows its code as before.
  Offers made before this version still use the code.

## 1.15.14 (2026-12-24)

### Added

- When the coordinator hands its seat to a new Codex or Claude chat, VS Code asks once whether to start that chat. It
  also asks when a Codex chat that was offered the seat has not taken it after two minutes.
- VS Code says when a chat you started with that press is the coordinator now, or that the seat stayed where it was.

### Changed

- The question for an offered Claude session names the program and the model before the reason, as it does for other tools.

## 1.15.13 (2026-12-24)

### Added

- When the coordinator hands its seat to a Claude chat that is closed, VS Code asks once whether to open that chat. It
  opens only on Open it.
- VS Code can say who the coordinator is now, how that chat was let in and who handed the seat over, or that the seat
  stayed where it was. `claudeBoard.notify` on `never` stops this, except for a chat that the folder's trust switch let in.

## 1.15.12 (2026-12-24)

### Changed

- The question about archived chats says that it holds for all your projects, and an answer in one window ends it in
  every other.
- A window that a reload did not help is never told to reload again.

## 1.15.11 (2026-12-24)

### Added

- Claude Code moves a chat that has been quiet for some days to its archive, also a role that is only paused. In a
  Sinter project this extension asks once whether to turn that off, and changes the setting only on Never archive.

### Changed

- The note that a window runs an older version of this extension comes only when the update happened while the window
  was open. A window that a reload did not help stays quiet.

## 1.15.10 (2026-12-24)

### Added

- A window that still runs an older version of this extension after an update says so: a note at the bottom of the
  window that stays, and one question with Reload window or Later. It never reloads by itself.
- When VS Code asks you to start an offered session, it writes that down, so the coordinator can tell whether you were
  asked.

## 1.15.9 (2026-12-24)

### Changed

- A question an Antigravity or Pi chat is stuck on is in the count and has its own row on the board, in the terminal's
  board and in the workspace list. Its words are marked as coming from outside.
- Needs you counts only what waits on you, and every place shows the same number. It has two parts with a count each:
  Questions, and At the PC for what only this computer can do. A question that several chats ask is one row, with
  "also asked by" and their names.
- A closed chat's question stays listed, with a button to reopen the chat.
- Reports about Sinter and undelivered messages between chats no longer count as yours while a coordinator is chosen.
  They sit in a closed fold below Needs you, "Reports for the coordinator".
- The Sinter terminal's board and the workspace list say how many more things wait when they cannot show them all.

## 1.15.8 (2026-12-24)

### Changed

- The packed text for public websites names the toolbox's website pack, for a page that is live or runs.

## 1.15.7 (2026-12-23)

### Changed

- When a chat outside Claude Code, such as Codex, coordinates the project, the board shows its name, its tool and when
  it was last seen. It has no terminal, open, reopen or close button there, because VS Code cannot open that chat.
- The Sinter terminal's board shows that chat once, as the coordinator, under its own tool.

## 1.15.6 (2026-12-23)

- The packed stack and new-project texts say which language fits where the code runs; the shared rules no longer do.

## 1.15.5 (2026-12-23)

- The side bar's answer to an open request is always written to a new file, never through a link.

## 1.15.4 (2026-12-23)

- The side bar leaves the sessions folder alone when it is a link that leads out of the project.

## 1.15.3 (2026-12-23)

- The side bar writes only into folders of its own in the project.

## 1.15.2 (2026-12-23)

### Fixed

- On Linux and macOS with tmux, a chat's terminal starts in its own folder, whatever the folder's name.

## 1.15.1 (2026-12-23)

### Changed

- The board shows each role once: who holds it, or that nobody does, and how many open jobs it has. A chat that handed
  its role on is one line, marked standby, with the rest of it behind the +. The Workspace's Roles list uses the same
  words and marks these chats standby too.

## 1.15.0 (2026-12-23)

### Added

- The coordinator can now offer a Pi or Codex chat too. The question names the program that starts, and says when
  Start lets a new Pi role into the project. Its terminal carries the program's name. Run "Developer: Reload Window"
  after updating: a window that still runs the older version does not ask about these chats.

## 1.14.1 (2026-12-23)

### Fixed

- On Windows the extension starts Python by its full path, taken from PATH.

## 1.14.0 (2026-12-22)

### Added

- A session the coordinator offers comes up as a question, Start or Not now. Start opens it in a terminal with its name
  and its role. The offer also has a row under Needs you, whose button asks the question again.

### Fixed

- A `launch` that refuses to start says why at once; before, its window stayed empty until Enter was pressed.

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
