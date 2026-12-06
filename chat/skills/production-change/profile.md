# The ITSM profile (production-change step 3)

The house's description of its ITSM: in chat a file in Project knowledge or an upload, in Claude Code a file in the
repo (`docs/changes/change-profile.md`, or the path the user names). Markdown, read by Claude; no script parses
it. Its lines:

- `ITSM:` the product, or `none` (the record is then the system of record, kept by the user: in chat a download, in Claude Code committed with the repo).
- `Submit:` how a change reaches it, and the form's name. Paste only: never push through its API.
- `Computed:` fields the ITSM fills itself; the record leaves them blank.
- `Paste:` which record sections go into which field of the form.
- `Fields:` a table of the form's fields (field, values, notes), every enum with the values the ITSM has.
- `Working hours:` days and hours with the time zone, and the house rule when stricter than interview.md's.
- `Approvals:` the default line for Risk and Impact, Approvals.
- `Emergency:` the house's rule for an emergency change.
- `Records:` where the house keeps its change records (in chat the user saves the downloads there).

**Drafting one.** No profile and an ITSM in use: draft it from what exists: a change template or field list in
Project knowledge, an upload or the repo, or the ITSM's form pasted by the user, with this file as the shape. Show
it; on the user's word offer it as a download for Project knowledge (chat) or write it to the repo (Claude Code).
Never invent a value the ITSM does not have: ask. In Claude Code: a repo skill that also plans changes would trigger
beside this one; offer once that the user retire it (its SKILL.md becomes one line pointing at this skill); edit it
only on the user's word.

## Example: a stock ITSM change form (copy to a file of its own, fill every `<...>`)

    ITSM: <your ITSM>
    Submit: paste into <your change form's name> in the ITSM's UI; never the API
    Computed: <fields your ITSM fills itself>: leave them blank
    Paste: Executive Summary, then Description and Justification, go into description and justification;
      Risk and Impact into <your risk field, else description>; each plan into its own field
    Working hours: <your house's days and hours, time zone>; disruptive or risky work out of hours
    Approvals: <your house's default, e.g. peer reviewer plus team lead, change board notified>
    Emergency: <your house's rule>
    Records: <where your house keeps change records>; the ITSM is the system of record

| Field | Values | Notes |
|---|---|---|
| summary | text | imperative, at most 80 characters |
| description | text | Executive Summary first, then what changes |
| justification | text | the driver |
| change_type | `<your form's values>` | ITIL 4: Standard, Normal, Emergency; record.md's rule when the form leaves it to you |
| risk | `<your form's values>` | from the risk evaluation (interview.md) |
| impact | `<your form's values>` | record.md's meanings: Low, Medium, High |
| affected_services | `<your form's services or configuration items>` | every one the change touches |
| planned_start, planned_end | date and time, local | end after start |
| implementation_plan | text | numbered steps, a role per step, procedures cited |
| test_plan | text | the tests that prove success; which failures trigger backout |
| backout_plan | text | trigger, steps, post-backout check; irreversible: say so, give forward recovery |
| approvals | `<your form's approver groups>` | the profile's Approvals line |

## Where the plans go, by ITSM

- ServiceNow: stock fields Justification, Implementation plan, Risk and impact analysis, Backout plan, Test plan.
- Freshservice: Planning holds Reason for Change, Impact, Rollout Plan, Backout Plan; no test field: the test plan
  goes into Rollout Plan.
- Jira Service Management: Change type, Change reason, Change risk and Impact are stock; the plans go into custom
  fields or Description.
- Halo: change templates are configured per instance: copy the field names from your form.
