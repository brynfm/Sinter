"""Adopt this machine's edits into Sinter or mark files as local in the install record."""
import json
import re
from pathlib import Path

from sinterlib import cache_place, config, list_overlay
from sinterlib import contribute as contributing
from sinterlib import plan as planning
from sinterlib import settings as owned_settings
from sinterlib.config import (CLAUDE, CLAUDE_MD, LOCAL, NAME, NOT_FOR_ANTIGRAVITY, PROFILE_HEADING, PROFILE_RULE, Refusal,
                              check_own_rules, context_list_label, desired, desired_settings, harness_flag, ignored,
                              list_holding, own_rules, posix, read_json, render_profile, split_parts, unexpand)

# Text an Antigravity install wrote: adopt under antigravity refuses a file holding one (plus the plugin's own path).
ANTIGRAVITY_PATH_MARKS = ('~/.gemini', '.gemini/config/plugins/sinter', '.gemini/sinter/')


def _slug(heading: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', heading.lstrip('#').strip().lower()).strip('-') or 'part'


def _adopt_claude_md(ctx, live: bytes) -> list:
    """The machine's rules become the live file's parts, in its order: a changed part rewritten, a new heading a new
    part, a deleted one dropped from this machine's list (its file stays: another machine may use it)."""
    from sinterlib import apply as applying  # local here and below: apply re-exports adopt and keep_local
    text = live.replace(b'\r\n', b'\n').decode('utf-8')
    contributing_on, rules = contributing.without_rule(ctx.machine.get('rules', []))  # j376: never in the saved order
    contributing_chunks = []  # its sections: never adopted (contribute.adopt_lines)
    folder = ctx.sinter / 'rules'
    own = own_rules(ctx)  # E-F2: a section under one of own.md's headings goes back there, never to rules/
    own_text = own.read_bytes().replace(b'\r\n', b'\n').decode('utf-8') if own is not None else ''
    if own is not None:
        check_own_rules(own, own_text)
    own_headings = {heading for heading, _ in split_parts(own_text) if heading}
    own_chunks = []
    sections = split_parts(text)
    headings_of, by_heading = {}, {}
    # Every part's headings; this machine's parts last, so they win a heading two parts share.
    others = sorted(path.stem for path in folder.glob('*.md') if path.stem not in rules) if folder.is_dir() else []
    for name in others + rules:
        path = folder / f'{name}.md'
        headings = [heading for heading, _ in split_parts(path.read_text(encoding='utf-8'))] if path.is_file() else []
        headings_of[name] = headings
        by_heading.update(dict.fromkeys(headings, name))
        shared = sorted(set(headings) & own_headings) if name in rules else []
        if shared:  # review M1: that section would leave the rule for own.md, and the rule this machine's list
            raise Refusal(f'{posix(own)} and rule {name} share the heading "{shared[0]}": rename it in own.md, '
                          f'then adopt again. Nothing was written.')
    here = {heading for heading, _ in sections}
    # Another machine's rule takes a section only when its first one is here too: else its file would lose the rest.
    by_heading = {heading: name for heading, name in by_heading.items() if name in rules or
                  (headings_of[name][0] in here and by_heading[headings_of[name][0]] == name)}
    out, joined, latest = [], {}, None  # joined: part name -> its sections' text, in the machine's new order
    for heading, chunk in sections:
        if heading in own_headings:
            own_chunks.append(chunk)
            continue
        if heading == PROFILE_HEADING and PROFILE_RULE not in joined:  # A-F9: rendered from the list, no rules/ file
            joined[PROFILE_RULE] = chunk
            if chunk.encode('utf-8') != render_profile(ctx):  # review M5: a local list on top holds the profile
                holder = posix(ctx.overlay_path) if ctx.overlay_path is not None else context_list_label(ctx)
                out.append(f'Not adopted: the {PROFILE_HEADING} section is rendered from "profile" in '
                           f'{holder}: change it there; install puts the rendered text back.')
            continue
        if heading == contributing.HEADING:
            contributing_chunks.append(chunk)
            continue
        name = latest if heading in headings_of.get(latest, ()) else by_heading.get(heading)
        if name is None:
            name = _slug(heading)
            while name in joined or (folder / f'{name}.md').is_file():  # never another part's file
                name += '-2'
            out.append(f'New part: rules/{name}.md')
        latest = name if heading in headings_of.get(name, ()) else latest
        joined[name] = joined.get(name, '') + chunk
    order = list(joined)
    out += _write_parts(ctx, folder, {name: part for name, part in joined.items() if name != PROFILE_RULE})
    if own is not None and ''.join(own_chunks) != own_text:
        applying.write_bytes(own, ''.join(own_chunks).encode('utf-8'))
        out.append(f'Updated: {posix(own)}')
    out += contributing.adopt_lines(contributing_on, contributing_chunks, folder / f'{contributing.CONTRIBUTE_RULE}.md')
    dropped = [name for name in rules if name not in order]
    if dropped:
        out.append(f'Dropped from this machine\'s rules (the files stay in Sinter): {", ".join(dropped)}')
    if order != rules:
        target, listed, _ = list_holding(ctx, _holds_list('rules'))
        # order is the full list: an overlay's rules_add/rules_remove are redundant now (j114)
        applying._save_json(target, {**{key: value for key, value in listed.items()
                                        if key not in ('rules_add', 'rules_remove')},
                                     'rules': order})
    return out


def _write_parts(ctx, folder: Path, joined: dict) -> list:
    """Each part of the live CLAUDE.md that differs from its rules/ file, into that file, the full texts' folder back
    as its placeholder."""
    from sinterlib import apply as applying
    from sinterlib import on_demand  # here: a stopped update may hold this module before that one
    out = []
    for name, live in joined.items():
        path, part = folder / f'{name}.md', on_demand.placed_back(ctx, live)
        shipped = path.read_text(encoding='utf-8') if path.is_file() else None
        if shipped is not None and (part == shipped or part == f'{shipped}\n' and not shipped.endswith('\n')):
            continue  # the newline: own.md after the last rule adds it
        applying.write_bytes(path, part.encode('utf-8'))
        out.append(f'Updated: rules/{name}.md')
    return out


def _holds_list(key: str):
    """list_holding's predicate (j114): a local list holds `key` when it names it or edits it (`_add`, `_remove`)."""
    return lambda own: any(name in own for name in (key, f'{key}_add', f'{key}_remove'))


def _with_skill(listed: dict, name: str, in_overlay: bool) -> dict:
    """`listed` (the file's own data, never the merged view) with skill `name` in it. A local list laid over a kind
    that has no `skills` of its own gets it in `skills_add` (and out of `skills_remove`): its kind's later skills
    still arrive."""
    if in_overlay and 'skills' not in listed:
        added = listed.get('skills_add', [])
        out = {key: value for key, value in listed.items() if key != 'skills_remove'}
        out['skills_add'] = added if name in added else [*added, name]
        remaining = [each for each in listed.get('skills_remove', []) if each != name]
        return {**out, 'skills_remove': remaining} if remaining else out
    return {**listed, 'skills': [*listed.get('skills', []), name]}


def _skill_folder(wants: dict, name: str):
    """Sinter folder (relative) of a skill this machine installs, from its SKILL.md (an include's source lies elsewhere
    in Sinter, j357); None if none."""
    want = wants.get(f'skills/{name}/SKILL.md')
    return want.source[:-len('SKILL.md')].rstrip('/') if want is not None else None


def _local_file_refusal(ctx, record, item_id: str, wants: dict) -> str:
    """adopt of a file on a local list (review I1): Sinter's skills, hooks and agents are every list's, as rules/ is, and
    a zip update replaces them; the line names the way that works. Sinter's own file (installed or recorded, as keep_local
    judges it): --discard, or drop its skill from the list; the machine's own: keep-local."""
    managed = [each for each in set(wants) | set(record.files) if each == item_id or each.startswith(item_id + '/')]
    lead = "A local list adopts no files: Sinter's skills, hooks and agents are every list's."
    flag = harness_flag(ctx)
    if not managed:
        return f"{lead} keep-local {item_id}{flag} keeps it as this machine's own."
    discard = f'--discard {item_id}{flag}' if item_id in managed else f'--discard <id>{flag} (each file the plan lists)'
    return f"{lead} install --apply {discard} takes Sinter's version{_drop_skill(ctx, item_id)}."


def _drop_skill(ctx, item_id: str) -> str:
    """`, or <drop_skill> in <list>` when the item is in a skill the local list installs; else ''."""
    parts = item_id.split('/')
    return (f', or {planning.drop_skill(ctx, json.dumps(parts[1]))} in {context_list_label(ctx)}'
            if parts[0] == 'skills' and len(parts) >= 2 and parts[1] in ctx.machine.get('skills', []) else '')


def _refuse_generated(ctx, item_id: str, wants: dict, files: list) -> None:
    """Antigravity, every file of the item before any write: one Sinter rewrote or generated (its source missing, or
    unlike what was installed), or a new or edited one holding an Antigravity path, would carry ~/.gemini paths back
    into Sinter, whose source keeps Claude paths: refuse the whole item."""
    marks = (*ANTIGRAVITY_PATH_MARKS, posix(ctx.claude), str(ctx.claude))
    folder = f' Adopt the other files in {item_id} one by one.' if len(files) > 1 else ''
    for path in files:
        rel = posix(path.relative_to(ctx.claude))
        want = wants.get(rel)
        source = ctx.sinter / want.source if want is not None else None
        if source is not None and (not source.is_file() or want.data != source.read_bytes()):
            flag = harness_flag(ctx)
            raise Refusal(f'{rel} is rewritten for Antigravity: edit its source in Sinter ({want.source}), then '
                          f"install{flag}; install --apply --discard {rel}{flag} takes Sinter's.{folder}")
        data = path.read_bytes()
        if source is not None and data == want.data:
            continue  # as installed: nothing of this machine's to carry back
        held = source.read_bytes() if source is not None else b''  # a mark the source holds natively is not carried back
        found = next((mark for mark in marks
                      if mark.encode('utf-8') in data and mark.encode('utf-8') not in held), None)
        if found is not None:
            raise Refusal(f'{rel} holds an Antigravity path ({found}): Sinter keeps Claude paths in its source and '
                          'install rewrites them; edit the file in Sinter instead. Nothing was written.')


def _refuse_older_rules(ctx, record) -> None:
    """CLAUDE.md as a Sinter from before the short rules wrote it: its headings are not theirs, so every long rule would
    come back into rules/ as a new part."""
    from sinterlib import on_demand  # here: a stopped update may hold this module before that one
    if all(rel in record.files for rel in on_demand.files(ctx)):
        return
    flag = harness_flag(ctx)
    raise Refusal(f"This CLAUDE.md is from an older Sinter, whose rules had other parts. To keep your own text, put it into "
                  f"{posix(ctx.data)}/sinter/own.md (install adds it to CLAUDE.md), then install --apply --discard "
                  f"CLAUDE.md{flag} (this one goes to the backup folder first). Nothing was written.")


def _refuse_filled_in(ctx, record, wants: dict, files: list) -> None:
    """A rule's full text that install fills in (a level's row set) would take the other levels' out of Sinter."""
    from sinterlib import on_demand  # here: a stopped update may hold this module before that one
    for rel in (posix(path.relative_to(ctx.claude)) for path in files):
        want = wants.get(rel)
        if want is None or not want.source.startswith(f'{on_demand.SOURCE}/'):
            continue
        _refuse_between_levels(ctx, record)
        if want.data != (ctx.sinter / want.source).read_bytes().replace(b'\r\n', b'\n'):
            raise Refusal(f"{want.source} holds every level's text, {rel} only this one's: edit it there; install --apply "
                          f"--discard {rel} puts Sinter's text back. Nothing was written.")


def _refuse_between_levels(ctx, record, entry_id: str | None = None) -> None:
    """CLAUDE.md, or setting `entry_id` when a level sets it, while the list names another level than the installed
    one: what is live would be read as the list's level and go into the wrong place."""
    from sinterlib import levels  # here: a stopped update may hold this module before that one
    listed = ctx.machine.get('profile', {}).get('tier')
    if not record.level or record.level == listed:
        return
    if entry_id is not None:
        files = [name for name in (levels.settings_file(record.level), levels.settings_file(listed)) if name]
        if not any(entry_id in owned_settings.owned(read_json(ctx.sinter / name, "The level's settings"))
                   for name in files):
            return
    flag = harness_flag(ctx)
    install = (f' To take the level the list names instead: python sinter.py profile --tier {listed} --apply{flag}.'
               if listed else '')
    raise Refusal(f'The level {record.level} is installed, but the list names {listed or "none"}, so adopt cannot tell '
                  f'your edit from the level\'s own text. To keep the edit, set the list back first: python sinter.py '
                  f'profile --tier {record.level}{flag}, then adopt again.{install} Nothing was written.')


def adopt(ctx, record, item_id: str) -> list:
    from sinterlib import apply as applying
    if not item_id.startswith('settings:'):
        item_id = item_id.strip('/\\').replace('\\', '/')  # `skills\new` from a Windows habit
    if item_id.startswith('settings:hooks.'):
        raise Refusal('A hook entry is adopted by hand: edit settings/shared.json (or the machine list).')
    if item_id.startswith('settings:'):
        if ctx.harness != CLAUDE:
            raise Refusal(NOT_FOR_ANTIGRAVITY.format(what='adopt of a setting'))
        entry_id = item_id[len('settings:'):]
        machine_entries = owned_settings.owned(ctx.machine.get('settings', {}))
        live_entry = owned_settings.owned(desired_settings(ctx)).get(entry_id) or (
            owned_settings.Entry(entry_id, tuple(record.settings[entry_id]['path']), None)
            if entry_id in record.settings else None)
        if live_entry is None:
            raise Refusal(f'Sinter owns no settings entry {entry_id}.')
        value = owned_settings.read(owned_settings.load(ctx.claude / 'settings.json'), live_entry)
        if value is owned_settings.MISSING:
            raise Refusal(f'{entry_id} is not in this machine\'s settings.')
        if entry_id not in machine_entries and cache_place.derives(ctx, entry_id):
            raise Refusal(f'{entry_id} comes from the tool cache folder: name yours as "{cache_place.KEY}" in '
                          f'machine.local.json (INSTALL.md), or false for none. Nothing was written.')
        if entry_id not in machine_entries:
            _refuse_between_levels(ctx, record, entry_id)
        if entry_id in machine_entries or ctx.machine_name == LOCAL:  # local: its own list, never shared.json (I1)
            target, data, label = list_holding(
                ctx, lambda own: entry_id in owned_settings.owned(own.get('settings', {})))
            holder = data.setdefault('settings', {})
            if entry_id == 'permissions.deny' and target == ctx.overlay_path:
                list_overlay.refuse_kind_deny_dropped(ctx, data, value, label)
        else:
            from sinterlib import levels  # here: a stopped update may hold this module before that one
            by_level = entry_id in owned_settings.owned(ctx.level_settings or {})
            label = levels.settings_file(ctx.machine['profile']['tier']) if by_level else 'settings/shared.json'
            target = ctx.sinter / label
            data = read_json(target, "The level's settings" if by_level else 'The shared settings')
            holder = data
        held = owned_settings.read(holder, live_entry)  # its own lines keep their spelling (unexpand's keep)
        keep = frozenset(line for line in held if isinstance(line, str)) if isinstance(held, list) else frozenset()
        written = cache_place.without_folder(ctx, entry_id, value)
        owned_settings.write(holder, live_entry, unexpand(written, ctx.values, keep))
        applying._save_json(target, data)
        record.settings[entry_id] = {'path': list(live_entry.path), 'hook': False, 'value': value}
        applying.write_bytes(planning.record_path(ctx.data), planning.record_json(record))
        return [f'Adopted {entry_id} into {label}.']

    planning.inside(ctx, item_id, 'adopt')
    live_path = ctx.claude / item_id
    if not live_path.exists():
        raise Refusal(f'Nothing here at {item_id}.')
    if item_id == CLAUDE_MD:
        if ctx.machine_name == LOCAL:  # rules/ is shared by every list; a local list only picks among them
            raise Refusal(f"A local list's rules are yours: drop or add them in {context_list_label(ctx)}. To take "
                          f"Sinter's CLAUDE.md: install --apply --discard CLAUDE.md{harness_flag(ctx)} (this one goes to "
                          "the backup folder first); carry any text you keep into "
                          f"{posix(ctx.data)}/sinter/own.md (install adds it to CLAUDE.md) or a project's CLAUDE.md.")
        _refuse_between_levels(ctx, record)
        _refuse_older_rules(ctx, record)
        out = _adopt_claude_md(ctx, live_path.read_bytes())
        # The live bytes as they are (CRLF too): the next install then reads `replace` and writes LF; recording the
        # LF form would read `edited` forever (plan review I2).
        record.files[CLAUDE_MD] = planning.sha(live_path.read_bytes())
        applying.write_bytes(planning.record_path(ctx.data), planning.record_json(record))
        return out or ['CLAUDE.md already matches Sinter.']
    wants = desired(ctx)
    if ctx.machine_name == LOCAL:
        raise Refusal(_local_file_refusal(ctx, record, item_id, wants))
    adopted = []
    files = [live_path] if live_path.is_file() else \
        [path for path in sorted(live_path.rglob('*')) if path.is_file() and not ignored(path.relative_to(live_path))]
    parts = item_id.split('/')
    if ctx.harness != CLAUDE and parts[0] in ('hooks', 'agents'):  # Sinter's hooks/ and agents/ install into Claude
        raise Refusal(f'Sinter has no place for {item_id}: its hooks/ and agents/ are Claude-only folders, installed on '
                      f"every Claude machine. keep-local {item_id}{harness_flag(ctx)} keeps it as this machine's own. "
                      'Nothing was written.')
    made = [rel for rel in (posix(path.relative_to(ctx.claude)) for path in files) if _generated(ctx, wants, rel)]
    if made and live_path.is_file():  # j215 T7: ag-command.json holds this machine's paths; Sinter has no source for it
        again = f' install --apply --discard {made[0]}{harness_flag(ctx)} writes it again.' if made[0] in wants else ''
        raise Refusal(f'{made[0]} is generated by install, from no Sinter file: nothing to adopt.{again} Nothing was '
                      'written.')
    files = [path for path in files if posix(path.relative_to(ctx.claude)) not in made]  # review M7: a folder skips it
    if ctx.harness != CLAUDE:  # before any write: a folder never half-adopted
        _refuse_generated(ctx, item_id, wants, files)
    else:
        _refuse_filled_in(ctx, record, wants, files)
    for path in files:
        rel = posix(path.relative_to(ctx.claude))
        if rel in wants and wants[rel].source != 'rules':
            source = ctx.sinter / wants[rel].source
        elif parts[0] == 'skills' and len(parts) >= 2 and NAME.fullmatch(parts[1]) and \
                _skill_folder(wants, parts[1]) is not None:
            # A new file in a skill Sinter already ships: into that skill's own folder, a pack's included.
            source = ctx.sinter / _skill_folder(wants, parts[1]) / Path(rel).relative_to(f'skills/{parts[1]}')
        elif parts[0] == 'skills' and len(parts) >= 2 and NAME.fullmatch(parts[1]):
            source = ctx.sinter / 'skills' / parts[1] / 'skill' / Path(rel).relative_to(f'skills/{parts[1]}')
            if parts[1] not in ctx.machine.get('skills', []):
                target, listed, _ = list_holding(ctx, _holds_list('skills'))
                in_overlay = ctx.overlay_path is not None and target == ctx.overlay_path
                applying._save_json(target, _with_skill(listed, parts[1], in_overlay))
                ctx.machine.setdefault('skills', []).append(parts[1])
        elif parts[0] in ('hooks', 'agents') and len(parts) == 2:
            source = ctx.sinter / parts[0] / parts[1]
        else:
            raise Refusal(f'Sinter has no place for {rel}.')
        data = path.read_bytes()
        applying.write_bytes(source, data)
        record.files[rel] = planning.sha(data)
        adopted.append(rel)
    applying.write_bytes(planning.record_path(ctx.data), planning.record_json(record))
    skipped = [f'Not adopted (generated by install, from no Sinter file): {", ".join(made)}.'] if made else []
    return ([f'Adopted into Sinter: {", ".join(adopted)}.'] if adopted else ['Nothing to adopt.']) + skipped


def _generated(ctx, wants: dict, rel: str) -> bool:
    """Made by install from no Sinter file: wanted as GENERATED, or (Claude) a prefix copy no install wants now (the
    plugin copy or Pi went), the record still holding it (review M7: else it reads as a new file of the sessions skill)."""
    return (rel in wants and wants[rel].source == config.GENERATED) or \
        (ctx.harness == CLAUDE and rel in (config.AG_PREFIX_COPY, config.PI_PREFIX_COPY))


def keep_local(ctx, record, path: str) -> list:
    from sinterlib import apply as applying
    path = path.strip('/').replace('\\', '/')
    managed = sorted(each for each in set(desired(ctx)) | set(record.files)
                     if each == path or each.startswith(path + '/'))
    if managed:  # keep-local only quietens what Sinter does not install; a managed file's edit stays a choice
        flag = harness_flag(ctx)
        discard = f'install --apply --discard <id>{flag}'
        route = (f"{discard} takes Sinter's{_drop_skill(ctx, path)}." if ctx.machine_name == LOCAL
                 else f"adopt <id>{flag} keeps this machine's version; {discard} takes Sinter's.")
        raise Refusal(f'{path} is installed by Sinter ({managed[0]}' + (f' and {len(managed) - 1} more' if
                      len(managed) > 1 else '') + f'): {route}')
    if path not in record.keep_local:
        record.keep_local.append(path)
        applying.write_bytes(planning.record_path(ctx.data), planning.record_json(record))
    return [f'Kept as this machine\'s own: {path}.']
