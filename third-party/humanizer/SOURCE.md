# humanizer

Origin: https://github.com/blader/humanizer. Upstream commit a32f24407364c74c812b43c15926d638bee1e072 (v4.0.0
plus unreleased changes), `SKILL.md` copied on 2026-11-26 (one local change, below) as `humanizer/SKILL.md`.
Licence: LICENSE beside this file (MIT).
Upstream paths: SKILL.md -> humanizer/SKILL.md
Why a copy: every machine takes it (`machines/*.json` `third_party`), including those whose policy blocks
marketplaces; an upstream change reaches the machines only through a refresh here.

## Where it applies

`rules/writing.md`, "Writing for people": text a person reads (reports, change requests, emails, PR descriptions,
published pages, a product's own words) is cut to what its reader needs, then run through this skill. Text for
Claude (handoffs, plans, specs, memory, comments) never is: it turns the terse fragments back into sentences.
`project-report` and `production-change` call it before handing their documents over.

## Local changes

- `humanizer/SKILL.md`, step 2 "Draft the rewrite", marked `CIDE local change`: 4.0.0's "Where the text is generic,
  add a specific detail you know to be true." replaced by the no-invention sentence of the earlier copy (0ef9fe5):
  "Do not add a fact, name, number, date, quote, or citation unless it comes from the source or the user." CIDE
  runs this skill on reports, change requests and PR text (`project-report`, `production-change`): a detail the
  model believes true but the source never gave is a false record. The rest of 4.0.0 kept. A refresh re-applies
  it; `tests/test_third_party.py` checks it.

## Refresh

By hand: fetch `SKILL.md` and `LICENSE` at a newer upstream commit, copy them over, re-apply the local changes,
update the commit above, run `tests/test_third_party.py`.
