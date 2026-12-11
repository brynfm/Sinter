# Sinter skills for Claude chat and Claude Code on the web

These skills give Claude working habits, checks and step-by-step methods. They work in two places:

- Claude chat (claude.ai in the browser, and the Claude desktop app's Chat tab), where you upload files and download what Claude makes. The desktop app's Code tab is Claude Code: it takes the full install instead (INSTALL.md in the Sinter repository).
- Claude Code on the web, where Claude works in a copy of your GitHub repository on a cloud machine and commits its work there.

Each skill has a part for each place, and Claude reads the one that fits where it is running.

## Install

1. Open Customize > Plugins > Add > Upload plugin, and choose `sinter-chat.zip`. That installs every skill at once.
2. If plugins are not available to you, add the skills one at a time instead: Customize > Skills > + > Upload a skill, using the zips in the `skills` folder. A few skills rely on another one (listed below): install both.
3. If you use Anthropic's own frontend-design skill, turn it or design-direction off. They do the same job and would compete.

Skills you add here belong to your account, so Claude Code on the web picks them up too. If a Claude Code on the web session does not list the skills, upload the skill zips from the `skills` folder instead. Installing adds nothing to any repository.

Menu names may differ slightly as Claude's app changes.

## Before you use them in chat

- Turn on **Code execution and file creation**: Settings > Capabilities. The skills run their checks in Claude's sandbox. On a work account your organisation's admin controls this setting, and can also block uploaded skills. If you cannot find it, ask them.
- Make a Project for your work and paste the text of `INSTRUCTIONS.md` into its instructions, so Claude follows the same habits in every chat in that Project. Add to the Project's knowledge anything the skills should reuse, such as your change system's template, earlier change records or your team's document templates.

## Before you use them in Claude Code on the web

- Each session starts on a fresh cloud machine with your repository cloned, and the machine is thrown away afterwards. Claude commits its work and pushes the branch it worked on. You open the pull request on GitHub.
- If Sinter is installed in Claude Code on your own computer, install the plugin rather than the zips in the `skills` folder, and turn the plugin off in Claude Code on that computer. Sinter's own versions of these skills are already there, and two versions of one skill compete. The plugin turns off with one switch. If Claude Code on the web does not show the plugin's skills and you upload the zips instead, turn those skills off in Claude Code on this computer.

## The skills

Web pages and projects:
- website builds or checks a web page or HTML app: layout, accessibility and design problems, and no made-up facts.
- design-direction picks a visual direction (type, colour, layout) for a new or reshaped page.
- stacks helps you choose a language, framework, database or hosting, or a format for a deck or a dashboard, and moves a single HTML file to hosting.
- new-project sets up a project folder with its tests and checks from the start.
- project-analysis compares options for a need, including doing nothing, and writes up a recommendation.
- project-design takes a project through its design, one area at a time, then into ordered build tasks.
- project-report writes a status report on a project for people outside it.
- production-change writes a change request and runbook for a planned change, checks it, and records the outcome.

Writing:
- humanizer rewrites text so it reads like a person wrote it.
- working-habits keeps commits, pull requests and documents plain, proven and free of AI credit.
- writing-for-agents helps write skills and instruction files for Claude.

Planning and building:
- brainstorming turns an idea into an agreed design, one question at a time.
- writing-plans turns a design into a plan of small tasks with their tests.
- executing-plans works through a plan task by task. Install it with subagent-driven-development and requesting-code-review.
- subagent-driven-development hands each task of a plan to a fresh helper and reviews it before the next. Install it with requesting-code-review.
- test-driven-development writes a failing test first, then the code that passes it.
- verification-before-completion runs the check that proves work is done before Claude says so.
- requesting-code-review asks for a review of finished work against what it was meant to do.
- receiving-code-review checks each review point against the code before acting on it.
- finishing-a-development-branch decides how finished work on a branch is merged, pushed or kept.

Code design and debugging:
- codebase-design gives a shared vocabulary for designing a module and its interface.
- improve-codebase-architecture-sinter finds places where a codebase's structure can be simplified. Install it with domain-modeling.
- domain-modeling builds a project's glossary and records its architecture decisions.
- systematic-debugging finds the root cause of a bug, a failing test or a slowdown before any fix.
- grilling questions a plan or idea hard, to test it.
- security-audit reviews code and services for security problems, only when you ask for an audit.

Knowledge and tests:
- knowledge researches a question and keeps what was learned where it can be found and checked again.
- testing gives a project a test map and runs only the tests a change can affect.

Office work:
- private-data makes a stand-in of a confidential workbook on your computer, so Claude can build a dashboard or deck without seeing your real data. Install it with stacks.
- routine turns a task you repeat into a saved routine, with a check that proves each run. You start it by hand each time. Install it with private-data.

For Word, Excel, PowerPoint and PDF files, use Claude's own built-in skills for those formats.

## Confidential workbooks

The stand-in maker, `stand-in-maker.html`, is in the same folder as this file. Open it in Edge or Chrome on your own computer; it works offline. It reads your workbook on your computer and saves `stand-in.xlsx`, which has the same sheets and columns filled with made-up values. You upload the stand-in and Claude builds on it. Afterwards you paste your real data into the result on your computer. In chat, Claude can also hand you the same page.

## First try

In chat, upload your HTML file and write "check my HTML app". Claude runs the checker and lists what to fix, with line numbers. Ask it to make the fixes, then check again.

For a confidential workbook, do not attach your file yet. Write "this spreadsheet is confidential: make a summary workbook from it", and Claude walks you through making a stand-in.

## What they cannot do

- In chat, open a page in a browser. Check it yourself at phone and desktop width, and look at colour contrast on screen. Claude Code can do these checks only where Playwright and a browser are installed for it.
- In chat, reach files on your computer, run your app, or deploy it. You upload files and download what Claude makes.
- Check WordPress PHP templates. Give it the HTML the site produces instead.
- Read your real file when it is confidential. Claude works only on the stand-in and never sees your real figures, so you compare its check sheet with your own data on your computer.
- Fill your real figures into slides. A deck comes back with a marked place for each figure, and you type the figures in PowerPoint yourself.
