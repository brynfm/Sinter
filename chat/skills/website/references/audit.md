# Audit: report on a page, edit nothing

Only when the user names it ("audit the site", "check my HTML app"). No file changes; the report is the result.
No browser (chat, or Claude Code without Playwright for Python): static checks only, no screenshots, no render
checks.

1. Pre-flight: what the page is for (audience, the one action), any brand files or design note given, how the page
   is built (plain HTML, a single-file app, a static generator, a framework, WordPress). Built by a tool: in Claude Code
   build it; in chat ask the user for the built output (saved pages or the output folder); the checker reads
   built output only.
2. List the pages: file, route, landing page or not.
3. Run the checker once on the work folder: `python <skill folder>/check.py design <folder>` (at most 40 lines,
   then the Summary); capped -> `python <skill folder>/check.py design <folder> --json` for all. Then
   `python <skill folder>/check.py seo <folder>` for a public site only (an internal app: design only).
   `js-rendered` WARN = content checks skipped, not passed: say so in the report; walk the markup built in the JS
   strings by eye. With Playwright and a browser (Claude Code), once with screenshots instead:
   `python <skill folder>/check.py design <folder> --render --shots <scratch folder> --json`.
   Look at the screenshots first where they exist, else the markup and CSS, before the findings: judge the page as a
   visitor first.
4. Walk the judged list in `gates.md` against the 375 and 1280 screenshots, or against the code when there are none.
5. Report, in this order, for people (plain words; the humanizer pass, if present):
   - One line each: what it is for; what works and should stay (at least one thing); what reads as generated (the
     worst few, by check id); what is broken (hard FAILs, contrast and overflow when rendered, missing names).
   - Findings by kind: hard FAIL, taste FAIL, SEO FAIL, then WARNs worth a look; each with file:line and the fix in
     one line. Group repeats ("12 buttons with no name").
   - Not rendered: say the render checks (overflow, contrast, sticky bars, script errors, fold, widths) were not
     run; check by eye in a browser at a phone and a desktop width.
   - The lightest change that settles them: fix in place (a handful of lines), restyle (keep layout), or rebuild the
     page.
   - What only a deeper change would fix.
6. Never edit a file, start the user's product, or install anything during an audit.
