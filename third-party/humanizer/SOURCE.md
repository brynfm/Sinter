# humanizer

Origin: https://github.com/blader/humanizer. Upstream commit 0ef9fe5bc3572734fd3ae6c448fe00a30cd5dcf0 (v3.1.0),
`SKILL.md` copied unchanged on 2026-10-29 as `humanizer/SKILL.md`.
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

None.

## Refresh

By hand: fetch `SKILL.md` and `LICENSE` at a newer upstream commit, copy them over, update the commit above, run
`tests/test_third_party.py`.
