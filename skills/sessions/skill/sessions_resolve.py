"""Name -> session: the resolver every command naming a session goes through, a merged session's retired names
included (j219). Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping

from sessions_base import Refusal, Who
from sessions_files import SessionFile
from sessions_outside_rows import is_outside, outside_target
from sessions_directory import Directory


class UnknownSession(Refusal):
    """resolve_session found no session by that name or id: a caller may answer it in its own words (send)."""


NAME_PREFIX = 'sinter '  # a session's name starts so (the project's word, then the part)
OLD_NAME_PREFIX = 'cide '  # reader: the prefix names carried before the rename; this skill never imports cidelib
MERGED_INTO = '{old} was merged into {target}: name {target}'  # a structural caller (adopt, key, park...) refuses
MERGED_NOTE = '{old} was merged into {target}'  # a routing caller (grant, queue, wait...) follows, saying so


def name_alias(text: str, new: str = NAME_PREFIX, old: str = OLD_NAME_PREFIX) -> str | None:
    """`text` with its prefix swapped to the other one (old -> new, new -> old; case-folded match, the rest kept as
    typed); None when it starts with neither, has nothing after the prefix, or the swap changes nothing."""
    fold = text.casefold()
    for have, want in ((old, new), (new, old)):
        if have and fold.startswith(have.casefold()) and len(text) > len(have):
            swapped = want + text[len(have):]
            return swapped if swapped.casefold() != fold else None
    return None


def resolve_session(directory: Directory, text: str, include_closed: bool = False,
                    files: Mapping[str, SessionFile] | None = None, antigravity: bool = False,
                    follow_merged: bool = False) -> Who:
    """`_resolve_any`'s session; a bound outside row (Antigravity, Pi) only with `antigravity` (grant, queue, status
    --on), else its harness's TARGET refusal. A merged session's retired name or id: `follow_merged` (routing
    callers) its target, else MERGED_INTO."""
    who = _resolve_any(directory, text, include_closed, files, follow_merged)
    refused = outside_target(who.session_id, who.name)
    if refused is not None and not antigravity:
        raise Refusal(refused)
    return who


def _resolve_any(directory: Directory, text: str, include_closed: bool,
                 files: Mapping[str, SessionFile] | None, follow_merged: bool = False, aliased: bool = False) -> Who:
    """A session named as the listing names it, or by the start of its conversation id (at least eight
    characters). Never by address: addresses change at every restart. With `files`, also any closed session with a
    file, past the listing's two weeks (queue, adopt, forget: review S10). An unbound outside row: no one. A merged
    conversation is never a candidate; a merge's new name is its target's (j219 M7)."""
    key = text.strip()
    merged = directory.merged
    candidates = [(row.name, row.session_id, row.address) for row in directory.running
                  if row.session_id not in merged.ids]
    candidates += [(row.name, row.session_id, None) for row in [*directory.antigravity, *directory.pi_sessions]]
    if include_closed or files is not None:
        candidates += [(entry.name, entry.session_id, None) for entry in (*directory.dormant, *directory.old)
                       if entry.session_id not in merged.ids]
    known = {c[1] for c in candidates} | set(directory.aliases)
    # The rest of the files only when the listing's own sessions match nothing: an old closed file never makes a
    # running session's name ambiguous.
    extra: list[tuple[str | None, str, str | None]] = [
        (file.name, sid, None) for sid, file in (files or {}).items()
        if sid not in known and not is_outside(sid) and sid not in merged.ids]
    for pool in (candidates, candidates + extra) if extra else (candidates,):
        if len(key) >= 8:
            by_id = [c for c in pool if c[1].casefold().startswith(key.casefold())]
            if len(by_id) == 1:
                return Who(by_id[0][0] or by_id[0][1][:8], by_id[0][1])
        by_name = [c for c in pool if c[0] and c[0].casefold() == key.casefold()]
        if len(by_name) == 1:
            return Who(by_name[0][0], by_name[0][1])
        if len(by_name) > 1:
            ids = ', '.join(c[1][:8] for c in by_name)
            raise Refusal(f'{len(by_name)} sessions are called {key}: name one by the start of its id ({ids}).')
    target = merged.new_names.get(key.casefold())
    if target is not None and (new := _in_pool(directory, candidates + extra, target)) is not None:
        return new  # NEW is the target's name until its title says so (Rev 2.1): never a retired one
    # A name no session goes by now: the one a session registered under before a /rename finds it, said in a line.
    by_former = [c for c in candidates if directory.renamed.get(c[1], '').casefold() == key.casefold()]
    if len(by_former) == 1:
        name, session_id = by_former[0][0] or by_former[0][1][:8], by_former[0][1]
        print(f'{directory.renamed[session_id]} is now called {name}.', file=sys.stderr)
        return Who(name, session_id)
    if len(by_former) > 1:
        ids = ', '.join(c[1][:8] for c in by_former)
        raise Refusal(f'{len(by_former)} sessions were called {key}: name one by its name now or the start of its '
                      f'id ({ids}).')
    alias = None if aliased else name_alias(key, NAME_PREFIX, OLD_NAME_PREFIX)
    if alias is not None:  # a name from before the rename reaches its session, and says what it is called now
        try:
            by_alias = _resolve_any(directory, alias, include_closed, files, follow_merged, aliased=True)
        except UnknownSession:
            pass
        else:
            if key.casefold().startswith(OLD_NAME_PREFIX.casefold()):
                print(f'{key} is now {by_alias.name}', file=sys.stderr)
            return by_alias
    retired = _retired(directory, key, files)
    if retired is not None:
        old, target = retired
        found = _in_pool(directory, candidates + extra, target)
        shown = found.name if found is not None else directory.display.get(directory.aliases.get(target, target),
                                                                           target[:8])
        if not follow_merged:
            raise Refusal(MERGED_INTO.format(old=old, target=shown))
        if found is None:  # the caller's own pool: a running-only caller never reaches a closed target
            raise UnknownSession(f'{MERGED_NOTE.format(old=old, target=shown)}, which is not running.')
        print(MERGED_NOTE.format(old=old, target=found.name), file=sys.stderr)
        return found
    by_address =[c for c in candidates if c[2] and c[2].casefold() == key.casefold()]
    if by_address:
        raise Refusal(f'{key} is an address, which changes at every restart: use the session\'s name '
                      f'({by_address[0][0] or by_address[0][1][:8]}).')
    raise UnknownSession(f'No session in this project is called {key}: the listing shows who is (/sessions).')


def _in_pool(directory: Directory, pool: Iterable[tuple[str | None, str, str | None]], target: str) -> Who | None:
    """The pool's session under conversation `target`, or under the id it carries now (a /clear since)."""
    current = directory.aliases.get(target, target)
    found = next((c for c in pool if c[1] == current), None)
    return Who(found[0] or found[1][:8], found[1]) if found is not None else None


def _retired(directory: Directory, key: str, files: Mapping[str, SessionFile] | None) -> tuple[str, str] | None:
    """(name as recorded, target conversation id) when `key` is a retired name no session with a file goes by, now or
    as registered (precedence R12), or the start (eight or more characters) of a merged conversation's id."""
    merged = directory.merged
    fold = key.casefold()
    if fold in merged.names:
        entries = [(row.name, row.session_id) for row in directory.running]
        entries += [(entry.name, entry.session_id) for entry in (*directory.dormant, *directory.old)]
        entries += [(file.name, sid) for sid, file in (files or {}).items()]
        if not any(sid not in merged.ids and fold in ((name or '').casefold(),
                                                      directory.renamed.get(sid, '').casefold())
                   for name, sid in entries):
            target, recorded = merged.names[fold]
            return recorded, target
    if len(key) < 8:
        return None
    targets = {target for sid, target in merged.ids.items() if sid.casefold().startswith(fold)}
    return (key, targets.pop()) if len(targets) == 1 else None
