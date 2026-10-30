# Handovers from project-design

`/sessions` §4 "Hand over" format, plus `hand over j<id>` in What and the `Project:` line. One message per session,
all its asks in it; never a broadcast. The receiver records it with
`backlog add --from <id> --job j<id> --text-file <file>`: the task moves to it with its project, phase and holds.

## Design questions

    Handover from <name>: answer the <domain> design questions for p<id> <project> (hand over j<id>).
    Project: p<id> <project> (design)
    Why: <the user's request; the decided option, from the analysis>
    What: hand over j<id>. Answer each question with its evidence (a measurement, a vendor doc, a config read),
      judged on the criteria given; record each answer in your own area (ADR, spec, component doc: what your area
      uses).
      1. <question> - constraints: <what is fixed already> - criteria: <from the analysis or the shape>
    Where: <design doc path>; <analysis doc path>
    Done when: each question answered with evidence and recorded; the hand-back names each record's path.
    Reply to: <name> (<id>)
    Rules: /sessions, Receiving

## Build piece

    Handover from <name>: build <piece> for p<id> <project> (hand over j<id>).
    Project: p<id> <project> (build)
    Why: <the user's request; the design, closed on <date>>
    What: hand over j<id>. Build <piece>, meeting the seams the design names for it, starting with
      superpowers:brainstorming from the design doc and your area's record of its decisions, then spec, plan and build by your area's rules. (when ordered) It comes
      after j<a> (<owner>): go holds it until that closes. (when it goes live through a change) Then plan and run
      its change, hand over j<change>, with /production-change once the build is done.
    Where: <design doc path>; <your record's path>
    Done when: built, its targeted tests green, committed (the full tier at the plan's key gate); the hand-back names
      the commits. (when it goes live through a change) j<change> is done when its outcome is recorded; that
      hand-back names record, ticket, result.
    Reply to: <name> (<id>)
    Rules: /sessions, Receiving
