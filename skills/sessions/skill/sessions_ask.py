"""`ask`: the user's commands and questions, --for, relayed answers. Part of sessions.py, one module per area
(j207); split from sessions_handover (j414)."""

from __future__ import annotations

import contextlib
import io
import textwrap
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path

from sessions_when import when_text  # beside this script: a park end's date when not today (j478 F4)
import sessions_relayed  # beside this script: the coordinator's relayed answers (j377)
import sessions_role_standby as standby  # beside this script: no work for a chat whose role moved on
import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import (
    _clock, _line, _one_line, process_state, Refusal, RUN_MAX, _stamp, State, Who)
from sessions_transcript import find_transcript, read_title
from sessions_files import load_session_files, _payload, _reading, SessionFile, _writing
from sessions_ask_items import (
    answer_verb, Ask, ask_key, asks_on_user, DECIDED, _folded, free_text, FROM_COORDINATOR, key_of, _unprintable)
from sessions_coordination import (
    BY_PROCESS, Coordinator, coordinator_process, _holds_role, own_process, project_coordinator, say_unavailable)
from sessions_day import _clearance_of, _grant_to
from sessions_park import park_of
from sessions_directory import build_directory, Caller, Directory, _mine, Row, send_address, _session_caller
from sessions_harness import session_word
from sessions_resolve import resolve_session
from sessions_ask_record import (  # beside this script: ask records in the payload (j414)
    _ask_ids, _ask_line, _check_ask_scope, _put_ask, _unstick_answered)
from sessions_handover import _write_own, _tied_job  # beside this script: own-file write, tied job (j414)


def _ask_number(raw: str, flag: str) -> int:
    """An ask's id as a flag takes it: a3, or 3."""
    text = raw.strip().lower()
    number = text[1:] if text.startswith('a') else text
    if not number.isdigit():
        raise Refusal(f'{flag} takes an ask by its id (a3, or 3); not {_one_line(raw)}.')
    return int(number)


def _their_ask(who: Who, held: Sequence[Ask], number: int) -> Ask:
    """Another session's ask by its id, or a refusal naming those it has."""
    found = next((item for item in held if item.id == number), None)
    if found is None:
        holding = f'it has {_ask_ids(held)}' if held else 'nothing waits on its card'
        raise Refusal(f'{who.name} has no a{number}: {holding}.')
    return found


# j443: one ask per action. The user was asked for one push on a session's card and the coordinator's, and doing it in
# one left the other asking. A session's ask comes first; done anywhere, every ask for that command clears.
def _same_command(one: str, other: str) -> bool:
    """Two commands one action: equal but for spacing and case."""
    return bool(one.strip()) and ' '.join(one.split()).lower() == ' '.join(other.split()).lower()


def _copies(files: Mapping[str, SessionFile], skip: str, run: str) -> list[tuple[SessionFile, Ask]]:
    """Every open ask for this command but those of session `skip`."""
    return [(file, item) for file in files.values() if file.session_id != skip for item in file.asks
            if item.run and _same_command(item.run, run)]


def _called(root: Path, file: SessionFile) -> str:
    transcript = find_transcript(root, file.session_id)
    return file.name or (read_title(transcript, file.session_id) if transcript else None) or file.session_id[:8]


def _drop_copies(root: Path, project: Path, copies: Sequence[tuple[SessionFile, Ask]], taken: bool = False) -> str:
    """Those asks taken out of their sessions' records; what went, as `guns a1, ships a2`. `taken`: a session's own
    ask holds them, so their ask_log rows go too (asked-most counts that question once)."""
    with _writing(project) as conn:
        for file, item in copies:
            store.drop_asks(conn, file.session_id, [item.id], unlog=taken)
    return ', '.join(f'{_called(root, file)} a{item.id}' for file, item in copies)


def _same_as(root: Path, files: Mapping[str, SessionFile], skip: Iterable[str], run: str, why: str,
             dropped: Iterable[tuple[SessionFile, Ask]] = ()) -> str:
    """j171 D3: ` Same as NAME aN: shown once.` when another session's open ask (not one just `dropped`) has this
    one's key (the oldest); '' else. The ask is stored all the same; phone list, buzz and digest show it once."""
    key, left_out = key_of(run, why), set(skip)
    gone = {(file.session_id, item.id) for file, item in dropped}
    same = sorted(((item.at, item.id, file) for file in files.values() if file.session_id not in left_out
                   for item in asks_on_user(file.asks)
                   if (file.session_id, item.id) not in gone and ask_key(item) == key), key=lambda found: found[:2])
    return f' Same as {_called(root, same[0][2])} a{same[0][1]}: shown once.' if same else ''


def _place_back(root: Path, env: Mapping[str, str], now: datetime, who: Who, row: Row | None, found: Ask,
                directory: Directory, coordinated: tuple[Caller, Coordinator],
                state_of: Callable[[int, int | None], State]) -> None:
    """An answered session with no clearance left, in an open day not paused, cleared for one more task: the answer
    lets it go on. A refused grant keeps the answer: the session goes on when it gets a place; a parked one, when
    lifted."""
    caller, coordinator = coordinated
    day = coordinator.day
    if day is None or not day.open or day.paused_at(now):
        return
    if row is not None and _clearance_of(coordinator, row, directory.files.get(row.session_id))[1]:
        return
    park = park_of(coordinator, who.session_id, directory.files.get(who.session_id), now)
    if park is not None:  # j55: a grant would be refused; it goes on when lifted, not when a place frees
        ends = f', or at {when_text(_stamp(park.until), now)} when it ends' if park.until is not None else ''
        print(f'No place given back: {who.name} is parked ({park.reason}); it goes on once '
              f"`park {session_word(who.name, who.session_id, directory)} --off` lifts it, on the user's word{ends}.")
        return
    try:
        with contextlib.redirect_stdout(io.StringIO()):  # grant's own line asks for a handover: not this one's
            _grant_to(root, env, now, who.session_id, 1, f'j{found.job}' if found.job else found.why, state_of,
                      caller, coordinator)
    except Refusal as refusal:
        print(f'No place given back ({str(refusal).rstrip(".")}): {who.name} goes on when it gets one.')
        return
    print(f'{who.name} has a place back for its next task.')


def _refuse_unrelayable(number: int, run: str, at_pc: bool) -> None:
    """A relay never answers a command or an at-PC ask: the user approves or answers those in the window."""
    if run:
        raise Refusal(f'a{number} is a command: run it in your window, the user approves it there, then '
                      f'sessions.py ask --ran "{run}".')
    if at_pc:
        raise Refusal(f'a{number} waits for the PC: it is never answered by relay.')


def _relay_answer(root: Path, env: Mapping[str, str], now: datetime, who: Who, held: Sequence[Ask], answer: str,
                  text: str | None, directory: Directory, coordinated: tuple[Caller, Coordinator],
                  state_of: Callable[[int, int | None], State]) -> int:
    """`ask --for S --answer ID --text WORDS` (j631 D4): the user's words, relayed, recorded for S's question. S reads
    them as the user's own (agreement), so only questions, never a command or an at-PC ask; the holder's process
    alone (checked before this). An ask S closed after `held` was read: refused in the same write (R3)."""
    caller = coordinated[0]
    found = _their_ask(who, held, _ask_number(answer, '--answer'))
    _refuse_unrelayable(found.id, found.run, found.at_pc)
    if text is None:
        raise Refusal("--for SESSION --answer ID needs --text: the user's words, word for word.")
    words = free_text('--text', text)
    with _writing(caller.root) as conn:
        replaced = sessions_relayed.unread_answer(conn, who.session_id, found.id)  # same write as the replace
        written = sessions_relayed.record_relayed(conn, who.session_id, found, words, _stamp(now),
                                                  caller.session_id)
    if written is None:  # the ask closed after `held` was read: its usual refusal
        _their_ask(who, [item for item in held if item.id != found.id], found.id)
    else:  # turned a command or at-PC after `held` was read (T4-m1): nothing written, its usual refusal
        _refuse_unrelayable(found.id, *written)
    row = next((row for row in directory.running if row.session_id == who.session_id), None)
    _place_back(root, env, now, who, row, found, directory, coordinated, state_of)
    address = send_address(row, directory.sharing(row)) if row is not None else None
    wake = f'Answered a{found.id}: run sessions.py ask --answer a{found.id}.'
    replacing = (f', replacing your own decision, which {who.name} had not read' if replaced == DECIDED else
                 f', replacing an earlier one {who.name} had not read' if replaced else '')
    print(f"Recorded the user's answer to {who.name} a{found.id}{replacing}. "
          + (f'Wake {who.name}: send to {address} the line: {wake}' if address else
             f'{who.name} has no address now: it sees the answer in sessions.py ask when it next runs.'))
    return 0


def _ask_for(root: Path, env: Mapping[str, str], now: datetime, name: str, run: str | None, why: str | None,
             done: str | None, ran: str | None, also: bool, state_of: Callable[[int, int | None], State],
             detail: str | None = None, at_pc: str | None = None, answer: str | None = None,
             text: str | None = None, later: bool = False) -> int:
    """`ask --for SESSION` (j533): the coordinator's question that is a session's goes on that session's card, so the
    user sees it once, beside the work it holds. Questions only: a command's ask holds its asker's task (CIDE #17), so
    the session asks for its own. The same question again (its stuck line on the user is one: j444) is the ask already
    there; another open question there is refused unless --also (one ask per thing). Only a running session: the board
    shows no closed one's asks. Alone: the card's asks; --done: one the user answered, and the stuck line asking it;
    --at-pc ID: that ask waits for the PC; --answer ID --text: the user's words relayed (j631)."""
    if ran is not None:
        raise Refusal('ask --ran takes no --for: it clears every ask for that command, whoever holds it.')
    if run is not None:
        raise Refusal(f"ask --for files a question on a session's card: a command it needs, {name.strip()} asks "
                      'itself (its ask holds its task till done).')
    if done is not None and why is not None:
        raise Refusal('ask --done takes no --run or --why: it marks asks the user ran or answered.')
    writes = why is not None or done is not None or answer is not None or at_pc is not None
    caller = _session_caller(root, env, writes=writes)
    files = load_session_files(caller.root)
    mine, _ = _mine(caller, files)
    coordinator = project_coordinator(caller.root)
    only = ("Only the coordinator files an ask on another session's card; ask the user on your own: "
            'sessions.py ask --why.')
    coordinated: tuple[Caller, Coordinator] | None = None
    if coordinator is None or (not writes and not _holds_role(caller.session_id, mine, coordinator)):
        raise Refusal(only)  # a listing writes nothing: the conversation check (spec D1)
    if writes:  # spec D4: a write on another's card, a relayed answer most, proves the holder's process, once
        verdict = coordinator_process(caller, coordinator, state_of)
        if verdict is False:
            raise Refusal(f'{only} {BY_PROCESS}')
        if verdict is None and answer is not None:
            raise Refusal('relay needs the process check here; the session asks the user in its own window')
        if verdict is None:
            say_unavailable()  # D1a: chain unreadable -> env identity for filing; never for a relayed answer
        else:
            coordinated = (caller, coordinator)
    directory = build_directory(root, env, now, state_of, caller=caller)
    who = resolve_session(directory, name, files=files)
    if who.session_id == caller.session_id or (mine is not None and who.session_id in mine.former_ids):
        raise Refusal('That is you: sessions.py ask --why "<question>" files it on your own card.')
    target = files.get(who.session_id)
    held = list(target.asks) if target is not None else []
    if coordinated is not None and answer is not None:
        return _relay_answer(root, env, now, who, held, answer, text, directory, coordinated, state_of)
    if at_pc and why is None:
        found = _their_ask(who, held, _ask_number(at_pc, '--at-pc'))
        with _writing(caller.root) as conn:
            store.set_at_pc(conn, who.session_id, found.id)
        print(f'{who.name} a{found.id} waits for the user at the PC now: off the phone list, never answered by relay.')
        return 0
    if why is None and done is None:
        print('\n'.join(map(_ask_line, held)) or f'Nothing waits for the user from {who.name}.')
        return 0
    if done is not None:
        found = _their_ask(who, held, _ask_number(done, '--done'))
        if found.run:
            raise Refusal(f'a{found.id} is a command: once it ran, sessions.py ask --ran "{found.run}" clears it '
                          'everywhere.')
        with _writing(caller.root) as conn:
            store.drop_asks(conn, who.session_id, [found.id])
            store.drop_answer(conn, who.session_id, found.id)
            store.unstick_answered(conn, who.session_id, found.why)
        print(f'Done: {who.name} a{found.id}.')
        return 0
    line = _line('--why', why)
    full = free_text('--detail', detail) if detail is not None else ''
    if target is None:
        raise Refusal(f'{who.name} has no record yet, so no card to put the ask on: it registers first (/sessions).')
    if all(row.session_id != who.session_id for row in directory.running):
        raise Refusal(f'{who.name} is not running, so nobody there would read the answer: ask on your own '
                      '(sessions.py ask --why), or once it runs again.')
    folded = _folded(line)
    questions = [item for item in held if not item.run]
    matches = [item for item in questions if _folded(item.why) == folded]
    if len(matches) > 1:
        raise Refusal(f'{who.name} has several questions with this wording. Check the original asks. Nothing added.')
    if matches:
        same = matches[0]
        _check_ask_scope(same, full)
        if at_pc is not None and not same.at_pc:
            raise Refusal(f'a{same.id} was not marked for the PC. To mark it, use '
                          f'sessions.py ask --for {session_word(who.name, who.session_id, directory, files)} '
                          f'--at-pc a{same.id}.')
        print(f'{who.name} already asks the user this, as {who.name} a{same.id}: nothing added.')
        return 0
    if questions and not also:
        listed = '; '.join(map(_ask_line, questions))
        stop = '' if listed.endswith(('.', '?', '!', '…')) else '.'
        raise Refusal(f'{who.name} already asks the user: {listed}{stop} One ask per thing: if this is that decision, '
                      'leave it there; if it is another, again with --also.')
    with _writing(caller.root) as conn:  # d111: the id is taken in the write that stores the ask
        standby.refuse_ask(conn, who.session_id, who.name)
        number_given = store.add_ask(conn, who.session_id, {'why': line, 'at': _stamp(now), 'job': target.current_job,
                                                            'detail': full, 'atPc': at_pc is not None,
                                                            'later': later, 'origin': FROM_COORDINATOR})
    stop = '' if line.endswith(('.', '?', '!', '…')) else '.'
    print(f'Asked the user for {who.name}, as {who.name} a{number_given}: {line}{stop} It shows under {who.name} in '
          f'Needs you until answered; then pass the answer on and mark it done: sessions.py ask --for '
          f'{session_word(who.name, who.session_id, directory, files)} --done {number_given}.'
          f'{_same_as(root, files, [who.session_id], "", line)}')
    _quote_note(line, f'ask --for {session_word(who.name, who.session_id, directory, files)} --done {number_given}')
    return 0


DECIDED_FRAME = ("Decided for the user by the coordinator at {at}, not the user's own words. It covers this question's option, "
                 'nothing more. If the option needs something on the owner-only list, stop: ask the user with --at-pc.')


def _read_answer(caller: Caller, mine: SessionFile | None, previous: Path | None, asks: Sequence[Ask],
                 answer: str, state_of: Callable[[int, int | None], State], decision: bool = False) -> int:
    """`ask --answer ID`: a session's own ask, with the user's words the coordinator recorded; `ask --decision ID`
    (`decision`): what the coordinator decided. Read once; the ask is then done. Whatever remote is by now: recorded is
    given."""
    # Only the asker's own process reads (and so consumes) its answer; every refusal keeps the row
    if not caller.records_read:
        raise Refusal('Session records are unreadable just now: retry; the answer stays.')
    own, unavailable = own_process(caller, state_of)
    if own is None or not (own.session_id == caller.session_id
                           or (mine is not None and own.session_id in mine.former_ids)):
        raise Refusal('read your answer from your own session')
    if unavailable:
        say_unavailable()  # D1a: chain unreadable -> env identity, the conversation match still applied
    flag = '--decision' if decision else '--answer'
    found = next((item for item in asks if item.id == _ask_number(answer, flag)), None)
    if found is None:
        holding = f'you have {_ask_ids(asks)}' if asks else 'nothing waits for the user'
        raise Refusal(f'There is no a{_ask_number(answer, flag)}: {holding}.')
    if not found.answer:
        raise Refusal(f'a{found.id} has no answer yet.')
    if (found.by == DECIDED) != decision:  # never one read as the other: the row stays
        holds = "the user's own answer" if decision else "a decision by the coordinator, not the user's words"
        raise Refusal(f'a{found.id} holds {holds}: sessions.py {answer_verb(found)}.')
    holder = mine.session_id if mine else caller.session_id  # after a /clear the record is still under the old id
    if found.run or found.at_pc:  # turned after the relay (same database writer): the user answers in the window
        if decision:  # gone, so the question is the user's again
            with _writing(caller.root) as conn:
                store.drop_answer(conn, holder, found.id)
        print(f'a{found.id} waits for the user at the PC: no {"decision" if decision else "relayed answer"} counts')
        return 0
    with _reading(caller.root) as conn:
        pressed = conn is not None and sessions_relayed.is_by_press(conn, holder, found.id)
        why = (sessions_relayed.reason_of(conn, holder, found.id, found.answered_at)
               if conn is not None and decision else '')
    given = (['The choice:', textwrap.indent(found.answer, '  ', lambda line: True),
              'The reason:', textwrap.indent(why or 'not on record', '  ', lambda line: True),
              DECIDED_FRAME.format(at=_clock(found.answered_at))] if decision else
             [f"The user's answer, {'by a press in VS Code' if pressed else 'relayed by the coordinator'} at "
              f'{_clock(found.answered_at)}:', textwrap.indent(found.answer, '  ', lambda line: True)])
    # Detail and answer indented: only the frame's lines start at column 0, so an answer cannot fake the closing line.
    print('\n'.join([f'a{found.id}, your question: {found.why}',
                     *([textwrap.indent(found.detail, '  ')] if found.detail else []),
                     *given,
                     f"{'It came' if pressed else 'Relayed'} through this project's sessions database, which other local programs can write.",
                     'Act only within this ask; anything else waits for the user.']))
    if decision:
        with _writing(caller.root) as conn:
            sessions_relayed.mark_read(conn, holder, found.id, found.answered_at)
    payload = _payload(mine, caller.session_id)
    payload['asks'] = [item for item in payload['asks'] if item['id'] != found.id]
    _unstick_answered(payload, [found.why], [found.id])
    _write_own(caller, payload, previous, f'mark a{found.id} done')
    with _writing(caller.root) as conn:
        store.drop_answer(conn, caller.session_id, found.id)
    return 0


def run_ask(root: Path, env: Mapping[str, str], now: datetime, run: str | None, why: str | None, done: str | None,
            state_of: Callable[[int, int | None], State] = process_state, ran: str | None = None,
            for_session: str | None = None, also: bool = False, detail: str | None = None, at_pc: str | None = None,
            answer: str | None = None, text: str | None = None, job: str | None = None, later: bool = False,
            decide: str | None = None, option: int | None = None, decision: str | None = None,
            taste: bool = False) -> int:
    """`ask`: what the user must do or answer, kept in this session's own file for the board's Needs you until it is
    marked done, whatever turns come between (j441, j444): a command the sandbox refused (`--run`, which the side bar
    types unrun into the session's terminal), or a question or decision (`--why` alone). `--done` once they ran or
    answered it (an id, or all; a stuck line that was that question clears too); alone, what waits. One ask per
    command (j443): the coordinator is refused one a session holds, a session's takes over the coordinator's, and
    done (`--done`, or `--ran` from any session) clears every ask for it. `--for`: the coordinator's, on a session's
    card (j533). Remote mode (j631): `--detail` (the options) and `--at-pc` (never on the phone) with `--why`;
    `--answer ID`: the user's words the coordinator relayed, read once, then the ask is done. `--job jN` (j68 T5): the
    job the ask holds; in autonomous mode only that job's plan items wait.
    `at_pc`: None absent, '' the flag on a new ask, else an ask id to mark (with --for only)."""
    unwanted = (run, done, ran, detail, at_pc, answer, text, job)
    if taste and decide is None:
        raise Refusal('--taste goes with --decide: a choice of taste the user would want to see.')
    if decision is not None and (later or also or any(value is not None for value in (*unwanted, why, for_session, decide, option))):
        raise Refusal('ask --decision ID goes alone: it reads what the coordinator decided for your ask.')
    if decide is not None or option is not None:
        if (decide is None or option is None or why is None or for_session is None or later or also
                or any(value is not None for value in unwanted)):
            raise Refusal('--decide goes with --for SESSION, --option K and --why "<the reason, one line>", and '
                          'nothing else but --taste.')
        from sessions_decide import run_decide  # call time: it imports this module
        return run_decide(root, env, now, for_session, decide, option, why, state_of, taste)
    if later and (why is None and run is None or done is not None or ran is not None or answer is not None):
        raise Refusal('--later goes with --why or --run (with --for SESSION, --why): a question the work carries on '
                      'without, answered when the user can.')
    if job is not None and (for_session is not None or (why is None and run is None)):
        raise Refusal('--job goes with --why or --run on your own ask: the job it holds.')
    if also and (for_session is None or why is None):
        raise Refusal("--also goes with --for and --why: a second question on a session's card.")
    if text is not None and (answer is None or for_session is None):
        raise Refusal("--text goes with --for SESSION --answer ID: the user's words, which the coordinator relays.")
    if answer is not None and (why is not None or run is not None or done is not None or ran is not None):
        raise Refusal('ask --answer takes no --why, --run, --done or --ran: it reads or records the answer to an ask.')
    if at_pc:
        if for_session is None or any(value is not None for value in (why, run, done, ran, answer, detail)):
            raise Refusal('--at-pc ID goes with --for SESSION alone: the coordinator marks that ask as waiting for the '
                          'user at the PC.')
    elif (detail is not None or at_pc is not None) and why is None:
        raise Refusal('--detail and --at-pc go with --why: the question, its options, and whether it needs the PC.')
    if for_session is not None:
        return _ask_for(root, env, now, for_session, run, why, done, ran, also, state_of, detail=detail, at_pc=at_pc,
                        answer=answer, text=text, later=later)
    if (done is not None or ran is not None) and (run is not None or why is not None):
        raise Refusal(f'ask --{"done" if done is not None else "ran"} takes no --run or --why: it marks asks the user '
                      'ran or answered.')
    caller = _session_caller(root, env, need_records=False, writes=run is not None or why is not None
                             or done is not None or ran is not None or answer is not None
                             or decision is not None)
    files = load_session_files(caller.root)
    mine, previous = _mine(caller, files)
    asks = list(mine.asks) if mine is not None else []
    if answer is not None:
        return _read_answer(caller, mine, previous, asks, answer, state_of)
    if decision is not None:
        return _read_answer(caller, mine, previous, asks, decision, state_of, decision=True)
    if ran is not None:
        what = _unprintable(ran)
        if what is not None:
            raise Refusal(f'--ran must be 1-{RUN_MAX} printable ASCII characters, as --run; this one has {what}.')
        copies = _copies(files, '', ran)
        print(f'Cleared: {_drop_copies(root, caller.root, copies)}.' if copies else 'No ask waits for that command.')
        return 0
    if run is None and why is None and done is None:
        print('\n'.join(map(_ask_line, asks)) or 'Nothing waits for the user.')
        return 0
    payload = _payload(mine, caller.session_id)
    if done is not None:
        raw = done.strip().lower()
        if raw == 'all':
            if not asks:
                print('Nothing waits for the user.')
                return 0
            payload['asks'] = []
            _unstick_answered(payload, [item.why for item in asks], [item.id for item in asks])
            _write_own(caller, payload, previous, 'mark the asks done')
            copies = [copy for item in asks if item.run for copy in _copies(files, caller.session_id, item.run)]
            cleared = f' Cleared with them: {_drop_copies(root, caller.root, copies)}.' if copies else ''
            print(f'Done: all {len(asks)}.{cleared}')
            return 0
        number = raw[1:] if raw.startswith('a') else raw
        if not number.isdigit():
            raise Refusal(f'--done takes an ask by its id (a3, or 3), or all; not {_one_line(done)}.')
        found = next((item for item in asks if item.id == int(number)), None)
        if found is None:
            holding = f'you have {_ask_ids(asks)}' if asks else 'nothing waits for the user'
            raise Refusal(f'There is no a{int(number)}: {holding}.')
        payload['asks'] = [item for item in payload['asks'] if item['id'] != found.id]
        # Completing a command leaves a same-worded question waiting unless the line names the command.
        keep_question = bool(found.run) and any(not item.run and item.why == found.why for item in asks)
        _unstick_answered(payload, [] if keep_question else [found.why], [found.id])
        _write_own(caller, payload, previous, f'mark a{found.id} done')
        copies = _copies(files, caller.session_id, found.run) if found.run else []
        cleared = f' Cleared with it: {_drop_copies(root, caller.root, copies)}.' if copies else ''
        print(f'Done: a{found.id}.{cleared}')
        return 0
    if run is not None:
        what = _unprintable(run)
        if what is not None:
            raise Refusal(f'--run must be 1-{RUN_MAX} printable ASCII characters (0x20-0x7E): no tabs, newlines or '
                          f'other characters; this one has {what}.')
    line = _line('--why', why)
    full = free_text('--detail', detail) if detail is not None else ''
    taken: list[tuple[SessionFile, Ask]] = []
    if run is not None:
        coordinator = project_coordinator(caller.root)
        copies = _copies(files, caller.session_id, run)
        if _holds_role(caller.session_id, mine, coordinator):
            theirs = next(((file, item) for file, item in copies
                           if not _holds_role(file.session_id, file, coordinator)), None)
            if theirs is not None:
                raise Refusal(f'{_called(root, theirs[0])} already asks the user to run this, as '
                              f'a{theirs[1].id}: one ask per action, and a session\'s comes first, so it stays on its '
                              f'card. If the user has it done from your window: sessions.py ask --ran "{run}" clears '
                              'it everywhere.')
        else:
            taken = [(file, item) for file, item in copies if _holds_role(file.session_id, file, coordinator)]
    tied = _tied_job(caller.root, job, caller, mine) if job is not None else None
    number = _put_ask(payload, mine, line, now, run or '', detail=full, at_pc=at_pc is not None, blocks=tied,
                      project=caller.root, later=later)
    pending = next(item for item in payload['asks'] if item['id'] == number)
    existing = next((item for item in asks if item.id == number), None)
    _write_own(caller, payload, previous, 'record the ask')
    if taken:
        _drop_copies(root, caller.root, taken, taken=True)
        print(f'The coordinator asked for it too ({_ask_ids(item for _, item in taken)}); that ask is dropped: one '
              'ask per action.')
    others = {caller.session_id, *(mine.former_ids if mine is not None else ())}
    same = _same_as(root, files, others, run or '', line, taken)
    if existing and existing.answer:
        if pending['run'] or pending.get('atPc'):
            print(f'a{number} waits for the user at the PC. No relayed answer counts.')
        elif mine is None or existing.job != mine.current_job or (
                tied is None and existing.blocks is not None and existing.blocks != mine.current_job):
            print(f'a{number} has an unread answer for the original request. Use a distinct --why for a different job.')
        else:
            print(f'a{number} has an unread answer. Read it in your own session with '
                  f'sessions.py {answer_verb(existing)}. Reading it closes the ask.')
        return 0
    # A turn's question still blocks even if repeated with --later (j171).
    pace = 'Continue work that does not depend on it.' if pending.get('later') else 'Stop here.'
    if run is not None:
        if existing is None:
            print(f'Asked the user to run it, as a{number}: {run}')
        delivery = 'give the user the exact command for their terminal'
        kind = 'command'
        when = 'they confirm it ran'
    else:
        if existing is None:
            stop = '' if line.endswith(('.', '?', '!', '…')) else '.'
            print(f'Asked the user, as a{number}: {line}{stop}')
        delivery = 'tell the user what they need to decide and the options'
        kind = 'question'
        when = 'they answer'
    print(f'In Needs you. On first delivery, {delivery} in one factual line. For status updates, state what is '
          f'pending without repeating the {kind}. End the update with (ask a{number}). {pace} '
          f'Once {when}, use sessions.py ask --done {number}.{same}')
    _quote_note(line, f'ask --done {number}')
    return 0


def _quote_note(line: str, done: str) -> None:
    """j500 B: --why is kept whole here; a caller's shell quoting that cuts at a quote leaves one unpaired."""
    if line.count('"') % 2:
        print(f'Note: --why holds an unpaired double quote ("). If the text was cut there, `{done}` and ask again '
              'with the quote escaped for your shell.')
