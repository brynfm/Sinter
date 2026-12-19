---
name: ci-pipelines
kind: piece
realm: any
status: suggested
proven_by:
description: CI test jobs that save runs without skipping the gate: the full suite before merge, early jobs path-filtered, no duplicate pipelines.
---

## Pick it when

- A project has CI (GitLab or GitHub) and its pipelines re-run the same tests for a branch push, its merge request
  and the merge.

## Pros

- GitLab: `workflow:rules` so a branch push and its merge request do not both run a pipeline.
- GitLab: `rules:changes` shortens the early jobs, and the full-suite job lists the CODE paths (the globs of the
  project's test map: its targets' `paths` and `full_on`; `rules:changes` has no exclusion list). A docs-only merge
  request skips both; any code merge request runs the full job in the last stage, before merge. One cheap always-run
  job (lint or a docs check) keeps a pipeline present and passing for a docs-only merge request. With no pipeline,
  "pipelines must succeed" depends on the project's "skipped pipelines are considered successful" setting.
- GitLab: or the project uses merged-results pipelines / merge trains, so the full job runs on the merged result
  before merge.
- GitLab: the default-branch pipeline runs only what the merge request pipeline could not (deploy checks); nothing
  more when the merge commit's tree equals the merge request head's.
- GitLab: `interruptible: true` lets a newer push cancel a stale pipeline, only with the project's "Auto-cancel
  redundant pipelines" setting on.
- Optional in early jobs: `testing.py run --since $CI_MERGE_REQUEST_DIFF_BASE_SHA --no-record`; a shallow clone
  without the base makes the runner select the full suite (safe).
- GitHub: `paths-ignore` only on the workflow that holds the early jobs; `concurrency` with `cancel-in-progress`.
- GitHub: the full-suite workflow triggers on every pull request, with no path filter, and its job is the required
  check before merge. Its first step compares the changed paths with the base (`git diff --name-only <base>...HEAD`,
  or a paths-filter action): all docs -> it finishes green in seconds; else it runs the suite.

## Cons

- A path filter that lists too few code paths lets a change merge untested: the full job's list is the test map's,
  kept in step with it. On GitHub the required check takes no trigger filter at all.
- GitHub: a required check whose workflow was skipped by `paths-ignore` reports nothing, stays pending, and blocks
  the pull request.
- Merged-results pipelines and merge trains need a GitLab tier and runner setup that not every instance has.
- The map in `.claude/tests.json` and the CI path rules are two lists that drift; the tests session owns both.
  Deploy jobs, environments, CI secrets and runners are the platform session's; it applies the required-check
  setting the tests session names.

## Lessons

None recorded.

## Proven by

Not yet proven by a Sinter project: no pipeline here has run it. Written from Sinter's test strategy
and the CI tools' documented options. Record the first project that
runs it.

## Instead

- Full suite on every push, MR and merge: safe, and the cost the strategy removes.
- `rules:changes` on the full job with a short list: faster, but a missed code path merges untested.
