# humanizer

Origin: https://github.com/blader/humanizer. Upstream commit a32f24407364c74c812b43c15926d638bee1e072 (v4.0.0
plus unreleased changes), `SKILL.md` copied unchanged on 2026-11-26 as `humanizer/SKILL.md`.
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
