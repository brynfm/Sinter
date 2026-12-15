# Open Sinter Workspace

On Windows, open one trusted local project folder. Select the **Sinter** icon in the Activity Bar,
then **Open Workspace**. You can also press **Ctrl+Shift+P** and run **Sinter: Open Workspace**.

## Continue a role in the editor

1. Choose **Continue a role** in the Sinter sidebar and select **Coordinator** or your
   specialist. The Command Palette entry is **Sinter: Continue a Role**.
2. Read the handoff. If it mentions an open job in **Local jobs**, choose the job number
   to see the recorded work. The read time shows how fresh the counts are. Use **Refresh**
   for another check. Choose **Handoffs** to return.
3. Choose **Copy prompt**, then **Claude sessions** when available, or open your chat tool's
   own panel. Check the project before pasting the prompt into the original chat or a fresh one.
   Some tools show chats from several projects.

The prompt contains the folder name, a short check of the full folder path, the role
and a relative path. Two folders can have the same name. Stop if the folder check fails
or cannot be verified. It identifies a location and grants no access. The note stays on disk.
Sinter sends nothing to a chat. Opening a list leaves the current writer, approvals,
jobs and harness history in place. Check with the active writer before taking over.

## Other ways to work

* **Project work** shows recorded owners, jobs and requests. **Other records** includes
  owners with no visible work.
* **Terminals** is for command-line sessions. **Start a chat in a terminal** starts Pi, Claude Code,
  Codex or Antigravity CLI. **Continue a past chat in a terminal…** opens the tool's picker for Pi,
  Claude Code or Codex. The terminal is separate from the editor's chat extensions: a chat in a
  tool's own panel is started from that panel.
* The **Tools** row at the foot of the page holds **Board**, **Terminal board**, **Machine**,
  **Connections**, **Images**, **Theme Studio** and **New project**. **Board** shows the
  coordinator’s saved board on the right. **Terminal board** opens a keyboard view in the editor.
  **Local jobs** reads the project database when available.
* **Theme Studio** changes this project’s appearance in Sinter. Choose **Follow editor** to go
  back to the editor colours.

## Where Sinter sits

Sinter has three places to look, each with its own job:

* The session board is the live board you keep beside a chat. It shows each session, what it is doing and
  what needs you. It starts in the secondary side bar on the right.
  In VS Code older than 1.106, and in editors built on an older VS Code, extensions cannot add to the right
  side bar, so the board starts in the Explorer view on the left. It works the same there, and you can
  move it as described below.
* The Chats and roles list is where you find, open or resume a chat or a role. It starts under the Sinter
  icon in the Activity Bar on the left.
* The Workspace tab is the wide view in the editor area. It holds the roles, jobs, requests and terminals,
  and opens the other pages.

You can move the board and the list. Drag the view's title to the left side bar, the right side bar or
the bottom panel, or run **Sinter: Move Board…** or **Sinter: Move Chats and Roles…** and pick a place.
VS Code remembers where you put each one. **Sinter: Reset Sinter View Places** puts the board and the
Chats and roles list back in their original places and shows both. It moves only these two views: a whole
side bar section you dragged elsewhere stays where you put it.

The board can also open as an editor tab: choose the editor tab button on the board's title bar, or run
**Sinter: Open Board in Editor Tab**. The tab shows the same board and stays live.

The board and roadmap pages opened in a web browser follow your VS Code theme only for the board inside the
open project folder, so a board kept elsewhere through the `claudeBoard.dashboardFolder` setting keeps its last colours.

If another tool's chat fills the left bar and a second one the right bar, move the board to the bottom
panel or open it in an editor tab.

Machine, Connections, Images and Theme Studio each open as their own editor tab, as the Workspace does.
Drag one to split the editor or into its own window, as with any other tab.

## Local handoff notes

In a project with no handoffs you can still open the installed chat views. To add notes,
use **one** of `temp/sinter-resume/` or `Saved/SinterResume/` in the project. Keep the
folder out of version control. Add `README.md` as the index and one short UTF-8 note per role,
such as `coordinator.md` or `game-design.md`. Use lowercase letters, numbers and single
hyphens. Include the last checked revision, relevant job numbers, evidence and the next step.
Keep credentials, private data and transcripts out. Sinter reads the folder only when it holds that
`README.md`. No Sinter skill or script writes these notes yet, so you or a chat add them by hand.

Refresh the workspace after changes. Discovery reads filenames and file information. The
selected note is shown as text. Sinter accepts up to 48 role notes of 16 KiB each, with
at most 80 directory entries. Links, ambiguous folders and changed notes can prevent use.

## Check a few jobs from a fresh chat

With an existing local database link, a harness can check the current project without
loading the whole board. From the project folder, run this command using the trusted
Sinter workspace runtime. This example uses the path inside the Sinter checkout.

```
python -I -B -S mods/sinter-extension/workspace/start.py brief j7 j12
```

Omit the job numbers for up to six visible open jobs, with current work first, then jobs
with the most unanswered requests. List up to eight exact job numbers to check just those.
The JSON gives the folder check, read time, counts, job states and recorded owner labels.
A per-job count
uses only explicit links to a visible job. A request mentioning a job in its text may have
no link. These requests still count in the total. The command never reads request text for
a match. A missing number means it is absent from this view. Never infer completion or authority from a label or an
absent row. A held job can still be current. The check returns no titles or private notes.
It cannot start an agent, change jobs, approve requests or use a saved board as a fallback.

## Change VS Code itself

Press **Ctrl+K** then **Ctrl+T** and search for **Sinter**. Choose **Sinter**, **Sinter Light**,
**Sinter Dark**, **Sinter Orbit**, **Sinter SW**, **Sinter Light Side** or **Sinter Dark Side**.
The two Side themes have dark instrument panels with amber or red accents. For a bright
editor, choose **Sinter Light** or **Sinter Orbit**. **Set Color Theme** opens the editor picker.

## If the icon is missing

After an update, save your work and run **Developer: Reload Window** when convenient.
Check that the extension is enabled in this profile and the Activity Bar has **Sinter** ticked.
The local workspace needs one trusted Windows folder and Python 3.13 or newer from python.org,
installed for your user, for all users or with the Python install manager. In an empty local window you can also run
**Sinter: New Project**. Keep unfamiliar folders in Restricted Mode.
