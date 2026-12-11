---
name: licences
kind: piece
realm: any
status: suggested
proven_by:
description: Choosing a licence for a project that will be shared or published: MIT, Apache-2.0, GPL-3.0, AGPL-3.0, MPL-2.0, PolyForm Noncommercial, none (all rights reserved), CC licences for docs, media and data; what each lets others do, what it obliges, which fits which project.
---

Not legal advice: the licence texts decide. [U] = not from a fetched primary source: check before relying on it.

## Pick it when

- The project will be shared, published or open-sourced: code on a public repo, a package, an extension, a released app or game, a public data set or asset pack.
- A dependency's licence must be checked against the project's own (copyleft in a permissive, source-available or closed project; AGPL in a hosted service).
- Not when: a private repo nobody else gets: it stays unlicensed (all rights reserved).
- Work or client project: no open licence unless the employer or client has decided one; they name the licence and the holder, never Claude or the user alone. A side project made on employer time or equipment: ask the employer first (not legal advice) [U].

Recommendation by project kind:

| Project | Licence | SPDX id | Why |
|---|---|---|---|
| Tool or library to share, most reuse | MIT, or Apache-2.0 when patents matter or contributors are many | `MIT`, `Apache-2.0` | permissive; Apache adds an explicit patent grant and says trademarks are not granted (s.6) |
| App you want forks of to stay open | GPL 3 or later; AGPL 3 or later when it runs as a web service | `GPL-3.0-or-later`, `AGPL-3.0-or-later` | copyleft covers the whole combined work; AGPL also covers network use |
| Library that may sit in closed products, its own files kept open | MPL 2.0 | `MPL-2.0` | copyleft per file only |
| No commercial reuse without a deal | PolyForm Noncommercial 1.0.0 | `PolyForm-Noncommercial-1.0.0` | source-available, not open source |
| App or game sold or released, source not shared | none (all rights reserved) | none (npm: `UNLICENSED`) | buyers' terms (EULA, store terms) are separate: a lawyer [U: not researched] |
| Docs, art, media | CC BY 4.0 (credit) or CC BY-SA 4.0 (share-alike) | `CC-BY-4.0`, `CC-BY-SA-4.0` | CC's own FAQ: not for software |
| Data, sample assets, no strings | CC0 1.0 | `CC0-1.0` | public-domain dedication; no patent grant |
| Game: open code, assets kept or sold | code: one of the above; assets: none or a CC licence | `code: <id>; assets: <id or none>` | code and assets may differ: REUSE layout, or assets kept out of the public repo |

## Pros

- MIT: shortest, best known, closed products may use it.
- Apache-2.0: permissive plus an express patent grant from contributors; it ends for anyone who sues claiming the Work infringes a patent (s.3); says trademarks are not granted (s.6).
- GPL-3.0: forks and combined works stay open; selling copies is still allowed.
- AGPL-3.0: closes the hosted-service gap (s.13: modified versions offered over a network must offer source).
- MPL-2.0: keeps your files open, allows proprietary larger works; combines with GPL (s.3.3) unless the files are marked "Incompatible With Secondary Licenses" (Exhibit B).
- PolyForm NC: commercial use needs your permission.
- CC0, CC BY: standard for data and media; simple to follow.

## Cons

- MIT: no patent grant in its text; anyone may close a fork.
- Apache-2.0: longer; others who redistribute mark changed files and carry your NOTICE file if you keep one (s.4(b), 4(d); a NOTICE is optional for you); incompatible with GPL-2.0-only code.
- GPL-3.0, AGPL-3.0: closed products cannot include it; many companies avoid both, AGPL most [U].
- MPL-2.0: file-scope rules are harder to follow than MIT.
- PolyForm NC: not open source; "noncommercial" has edge cases [U]; no sublicensing; package hosts, distros and companies often exclude it [U].
- CC BY and CC BY-SA on code: no patent terms, not built for software (CC FAQ, FSF). CC0 on code: CC's FAQ accepts it for software; the FSF advises against it (no patent grant).
- No licence on a public repo: others may only view and fork it on GitHub (ToS D.5); nobody may legally use, change or share it.

## Lessons

None recorded: researched, not built (2026-12).
Researched traps (choosealicense.com, SPDX list, licence texts, GNU licence list + GPL FAQ, CC FAQ, MPL FAQ, PolyForm, PEP 639, Cargo + npm docs, REUSE spec, GitHub ToS D.5):
- "Permissive stops cloning": false. MIT and Apache-2.0 let anyone copy, re-release and sell, keeping your notice (Apache: also marking changes, carrying NOTICE). What protects the name is trademark, which Apache-2.0 s.6 does not grant (MIT says nothing on it [U]). PolyForm NC stops commercial resale but still lets anyone share and change it for noncommercial use; all rights reserved stops both.
- GPL code pulled into an MIT, Apache or closed project makes the distributed combination GPL (GPL FAQ); AGPL also reaches a modified copy run as a network service (s.13). Check dependencies before adding them.
- Apache-2.0 with GPL-2.0-only = incompatible; with GPL-3.0 = fine.
- Shipping a build (installer, game build, bundled web app): carry each dependency's copyright and licence notice (MIT: "in all copies") and its NOTICE text (Apache 4(d)), in a third-party notices file or an about screen; generate it from the lockfile [U: tools not researched].
- Declaring it: `LICENSE` at the root holds the licence text copied verbatim from the SPDX list, never retyped (GitHub detects the licence by comparing the file with known texts). Manifests carry the SPDX id: package.json `"license": "MIT"` (private: `"UNLICENSED"` + `"private": true`); pyproject.toml `license = "MIT"` + `license-files` (PEP 639; classifiers deprecated); Cargo.toml `license = "MIT OR Apache-2.0"`.
- Copyright line, per licence [U: check against the text used]: MIT: fill the text's own copyright placeholder line, no second line. PolyForm NC: a `Required Notice:` line naming the holder. Apache-2.0, GPL, AGPL, MPL: `LICENSE` stays verbatim; the copyright and licence notice go in the README and file headers.
- Code and assets under different licences: REUSE layout (`LICENSES/<id>.txt`, `SPDX-License-Identifier` headers, `.license` sidecar files for files without comments), so one root `LICENSE` does not read as covering sold or CC assets.
- Changing licence later needs every contributor's agreement for their code: pick before outside contributions arrive. [U: general practice, not from a fetched source]
- Not covered here [U]: copyright in largely AI-written code (who holds it, what the copyright line can claim): check current guidance where you publish before relying on the holder line.
- Not covered here [U]: LGPL dependencies: their rules are not GPL's; read the LGPL text and the GPL FAQ before shipping a build linked to one.
- Not covered here [U]: when to choose `-only` over `-or-later` (or-later lets users pick a later GPL version; choosealicense's default): check the GPL FAQ before choosing.

## Proven by

Not yet used by a project of the user's. Researched 2026-12: choosealicense.com, SPDX licence list, licence texts (MIT, Apache-2.0, AGPL-3.0), GNU licence list + GPL FAQ, CC FAQ and deeds, MPL 2.0 FAQ, PolyForm Noncommercial 1.0.0, PEP 639, Cargo and npm docs, REUSE spec 3.3, GitHub ToS D.5.

## Instead

- No licence (all rights reserved) for private projects, closed products, and work or client projects whose owner has not decided one; say so in the README if the repo is visible.
- A lawyer, for a commercial product, buyers' terms (EULA), a dual-licence business model, or a contributor licence agreement.
