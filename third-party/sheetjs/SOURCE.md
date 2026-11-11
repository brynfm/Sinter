# sheetjs

Origin: https://git.sheetjs.com/sheetjs/sheetjs. Upstream commit 8a7cfd47bde8258c0d91df6a737bf0136699cdf8 (v0.20.3),
`dist/xlsx.mini.min.js` and `LICENSE` copied unchanged on 2026-11-11.
Licence: LICENSE beside this file (Apache-2.0). No NOTICE file upstream.
Upstream paths: dist/xlsx.mini.min.js -> xlsx.mini.min.js, LICENSE -> LICENSE
Version: 0.20.3 (2024-07-12)
xlsx.mini.min.js sha256 0cb353f830d7288385492c83d277b058ddeac664ca51cf1393aa1fd3e2b70939 (279,523 bytes)
LICENSE sha256 4d2a38ac35cda06a555c84074a819d413339cd3691b822cae50f8f322fe01f64 (11,355 bytes)
Why a copy: inlined into the stand-in maker page (`skills/private-data/build_page.py`), which must work offline.
Not a skill: in no machine's `third_party`; the page build reads it from here.

## Local changes

None.

## Refresh

By git only: clone the upstream repo, `git cat-file blob <new tag's commit>:dist/xlsx.mini.min.js` and `:LICENSE`
written as bytes (never a shell redirect), update the commit, version and both sha256 lines above, run
`python skills/private-data/build_page.py`, run `tests/test_third_party.py`. Never npm, a CDN or a mirror:
the registry copy is 0.18.5, old, with known CVEs.
