# Audit: report on a page, edit nothing

Only when the user names it ("audit the site", `/website audit <path>`). No file changes; the report is the result.

1. Pre-flight: what the page is for (audience, the one action), the project's design doc and brand files, how the
   page is built (plain HTML, a static generator, a framework). Framework: build it first, or ask the user for the
   output folder; the checker reads built output only.
2. List the pages: file, route, landing page or not.
3. Run the checker once with screenshots:
   `python <skill>/check.py design <output> --render --shots <scratch>/shots --json > <scratch>/design.json`,
   then `python <skill>/check.py seo <output> --json > <scratch>/seo.json` for a public site. Look at the screenshots
   before reading the findings: judge the page as a visitor first.
4. Walk the judged list in `gates.md` against the screenshots.
5. Report, in this order, for people (plain words; the humanizer pass):
   - One line each: what it is for; what works and should stay (at least one thing); what reads as generated (the
     worst few, by check id); what is broken (hard FAILs, contrast, overflow, missing names).
   - Findings by kind: hard FAIL, taste FAIL, SEO FAIL, then WARNs worth a look; each with file:line and the fix in
     one line. Group repeats ("12 buttons with no name").
   - The lightest change that settles them: fix in place (a handful of lines), restyle (keep layout), or rebuild the
     page (redesign is a later version of this skill: say so).
   - What only a deeper change would fix.
6. Never edit a file, start the user's product, or install anything during an audit. Playwright missing: report
   static findings and say render checks were skipped.
