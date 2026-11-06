# CIDE skills for Claude in the browser and desktop app

These skills give Claude in the browser (claude.ai) and in the Claude desktop app some working habits and a checker for web pages.

- website builds or checks an HTML app or web page. It flags layout, accessibility and design problems, and never makes up facts such as prices, dates or quotes.
- stacks helps you choose how to build something, and how to move an HTML file into a repository so it can be hosted and shared.
- production-change writes a change request and runbook for a planned change, then checks its sections and length.
- project-analysis compares options for a need (including doing nothing) and writes up a recommendation.
- humanizer rewrites text so it reads like a person wrote it.

## Before you start

The skills run code in Claude's own sandbox, so **Code execution and file creation** must be on: Settings > Capabilities. On a work account your organisation's admin controls this setting, and can also block uploaded skills. If you cannot find it, ask them.

## Install

1. Open Customize > Plugins > Add > Upload plugin, and choose `cide-chat.zip`.
2. If plugins are not available to you, add the skills one at a time instead: Customize > Skills > + > Upload a skill, using the zips in the `skills` folder.
3. Make a Project for your work and paste the text of `INSTRUCTIONS.md` into its instructions. Claude then follows the same habits in every chat in that Project. Add to the Project's knowledge anything the skills should reuse: your change system's template, earlier change records, your team's document templates.

Menu names may differ slightly as Claude's app changes.

## First try

Start a chat, upload your HTML file, and write "check my HTML app". Claude runs the checker and lists what to fix, with line numbers. Ask it to make the fixes, then check again.

For Word, Excel, PowerPoint and PDF files, use Claude's own built-in skills for those formats.

## What it cannot do

- Open the page in a browser. Check it yourself at phone and desktop width, and look at colour contrast on screen.
- Reach files on your computer, run your app, or deploy it. You upload files and download what Claude makes.
- Check WordPress PHP templates. Give it the HTML the site produces instead.

## If you also use Claude Code

Plugins and skills you add here also appear in Claude Code. If you already have CIDE installed there, turn this plugin (or these skills) off in Claude Code so the two versions of each skill do not compete.
