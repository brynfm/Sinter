# humanizer

Origin: https://github.com/blader/humanizer. Upstream commit a32f24407364c74c812b43c15926d638bee1e072 (v4.0.0
plus unreleased changes), `SKILL.md` copied on 2026-11-26 (local changes below) as `humanizer/SKILL.md`.
Licence: LICENSE beside this file (MIT).
Upstream paths: SKILL.md -> humanizer/SKILL.md
Why a copy: every machine takes it (`machines/*.json` `third_party`), including those whose policy blocks
marketplaces; an upstream change reaches the machines only through a refresh here.

## Where it applies

`rules/writing.md`: text a person reads (reports, change requests, emails, PR descriptions,
published pages, a product's own words) is cut to what its reader needs, then run through this skill. Text for
Claude (handoffs, plans, specs, memory, comments) never is: it turns the terse fragments back into sentences.
`project-report` and `production-change` call it before handing their documents over.

## Local changes

- `humanizer/SKILL.md`, step 2 "Draft the rewrite", marked `Sinter local change`: 4.0.0's "Where the text is generic,
  add a specific detail you know to be true." replaced by the no-invention sentence of the earlier copy (0ef9fe5):
  "Do not add a fact, name, number, date, quote, or citation unless it comes from the source or the user." Sinter
  runs this skill on reports, change requests and PR text (`project-report`, `production-change`): a detail the
  model believes true but the source never gave is a false record. The rest of 4.0.0 kept. A refresh re-applies
  it; `tests/test_third_party.py` checks it.
- `humanizer/SKILL.md` split: Antigravity loads only the first 24,000 bytes of a SKILL.md body; upstream's
  was 33,292 on a32f244, so Gemini never saw the later patterns. "C. Inflation and borrowed authority" through
  "F. Writing for the wrong reader" (§12-§26) moved verbatim, in order, to `humanizer/more-patterns.md` (own
  heading plus one line saying it is part of the skill). `SKILL.md` keeps the rest and gains two pointers: a
  sentence in "How to work" step 1 and a line ending section B. Both files install together (the installers copy
  a pack's whole skill folder; the chat pack copies `more-patterns.md`). A refresh re-applies the split;
  `tests/test_third_party.py::test_every_skill_installed_for_antigravity_fits_its_skill_cap` checks the cap.

- `humanizer/SKILL.md`, second paragraph, marked `Sinter local change`: other languages are left alone (it stood in
  `rules/writing.md` before). A refresh re-applies it.
- `humanizer/more-patterns.md` part G (§27-§33), marked `Sinter local change`, 2026-12-24: patterns of
  https://github.com/FeedHive/ai-slop-detector at 95d550706040191b0e75f1d89296a648bacb126e (120 patterns, MIT) that
  §1-§26 do not name, in Sinter's words; the other patterns there are covered. The owner asked for that skill; a second
  skill with the same trigger was not taken. `LICENSE` holds its notice below upstream's. A refresh keeps part G and
  that notice; a pattern upstream has since taken up leaves part G.

## Refresh

By hand: fetch `SKILL.md` and `LICENSE` at a newer upstream commit, copy them over, re-apply the local changes
(the split included: `humanizer/more-patterns.md` is never upstream's), update the commit above, run
`tests/test_third_party.py`.
