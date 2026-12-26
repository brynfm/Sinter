"""Build a routine skill from a filled routine.md.

Writes routine-<name>.zip (SKILL.md + the normalised routine.md), routine-<name>-instructions.md (the same body, for a
Project's instructions) and, with --folder, the unzipped routine-<name>/ folder. Every field is checked before
anything is written: a routine with no check that can fail, no passed proving run, or not marked non-confidential is
refused in one plain line, exit 1, nothing written. Wrong arguments: exit 2.

Ships alone inside a skill zip: stdlib only. NAME through YAML_TYPED and _plain copy the claude.ai skill rules of the
pack builder; a test proves each copy equals the original.
"""
import argparse
import datetime
import io
import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path

NAME = re.compile(r'^[a-z0-9]+(-[a-z0-9]+)*$')  # claude.ai skill name
NAME_LIMIT = 64
DESCRIPTION_LIMIT = 200  # claude.ai skill upload
ZIP_DATE = (1980, 1, 1, 0, 0, 0)  # fixed: two builds of one routine.md are byte-equal
ZIP_MODE = 0o100644 << 16
YAML_INDICATOR = tuple('-?:,[]{}#&*!|>\'"%@`')
YAML_TYPED = re.compile(r'(?i)(true|false|yes|no|on|off|y|n|null|~|[-+]?\.?\d[\d_.e+-]*)')  # read as no string

PREFIX = 'routine-'
EXAMPLES = {  # field -> example value, in the canonical order
    'name': 'weekly-note',
    'purpose': 'Turns the week\'s sales sheet into a one-page note for the team',
    'frequency': 'weekly',
    'input': 'upload',
    'output': 'a one-page note',
    'readers': 'the sales team',
    'owner': 'the sales lead',
    'confidential': 'no',
    'last proven': '2026-03-31',
}
KEYS = tuple(EXAMPLES)
FREQUENCIES = ('daily', 'weekdays', 'weekly', 'monthly', 'quarterly', 'yearly', 'when needed')
INPUTS = {
    'connector': 'Each run starts by reading the input through the connected app named in the steps. If it is not '
                 'connected, ask for it to be connected first.',
    'upload': 'Each run starts with the file uploaded to the chat. If there is none, ask for it before doing anything '
              'else.',
    'file on my computer': 'Each run starts with a file from the person\'s own computer. Ask them to share it, then '
                           'read it.',
}
SECTIONS = ('Steps', 'Checks', 'Proving run', 'Guide')
GUIDE_LINES = (3, 5)
SCHEDULE_PHRASES = ('/schedule', 'scheduled task')  # v1: every routine is started by hand
FAILS_IF = 'fails if'
FAILS_IF_TEXT = re.compile(r'(?i)fails if\s+(\S.*)')
STEP = re.compile(r'(\d+)[.)]\s+(\S.*)')
DATE = re.compile(r'\d{4}-\d{2}-\d{2}')

CONFIDENTIAL_LINE = ('This routine is for non-confidential data only. If today\'s file is confidential, stop and use '
                     'the private-data skill instead.')
NEVER_SCHEDULE_LINE = 'Start this routine by hand each time. Never set it to run on a schedule.'
CHECK_RULE = ('Run every check below before you hand over the result. If a check fails, start the reply with '
              '"Check failed:", name the check that failed, and hand over nothing.')
CHANGE_LINE = ('To change this routine, use the routine skill: edit its routine.md, run it once on a real case, and '
               'save the new version in place of this one.')

NO_CHECK = ('This routine has no check yet. Add at least one under "## Checks" that says what a wrong result looks '
            'like.')
NOT_PROVEN = 'Run the routine once on a real case and write the date under "last proven" first.'
CONFIDENTIAL = 'Confidential routines are not built yet. Use the private-data skill for this work.'


class Refusal(Exception):
    """One plain line for the person; nothing has been written."""


def _plain(value: str) -> bool:
    """Whether YAML reads the bare text as this string: no indicator first, no `: `, ` #` or closing `:`, and no
    boolean, null or number."""
    return (bool(value) and not value.startswith(YAML_INDICATOR) and ': ' not in value and ' #' not in value
            and not value.endswith(':') and not YAML_TYPED.fullmatch(value))


def _yaml_value(value: str) -> str:
    return value if _plain(value) else json.dumps(value, ensure_ascii=False)


def _clean(text: str) -> str:
    return ' '.join(text.split())


def normalise(raw: bytes) -> str:
    """UTF-8 text, a BOM dropped, every line ending LF."""
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise Refusal('routine.md is not plain text. Save the file as plain text and try again.') from None
    return text.replace('\r\n', '\n').replace('\r', '\n')


def split_front(text: str) -> tuple[list[str], list[str]]:
    lines = text.split('\n')
    if not lines or lines[0].strip() != '---':
        raise Refusal('routine.md must start with its fields between two "---" lines.')
    for index in range(1, len(lines)):
        if lines[index].strip() == '---':
            return lines[1:index], lines[index + 1:]
    raise Refusal('The fields at the top of routine.md need a closing "---" line.')


def read_fields(head: list[str]) -> dict[str, str]:
    """`key: value` lines; keys read case-insensitively; an unknown or repeated key refused."""
    fields: dict[str, str] = {}
    for line in head:
        if not line.strip():
            continue
        key, colon, value = line.partition(':')
        key = _clean(key).lower()
        if not colon or not key:
            raise Refusal(f'The line "{line.strip()}" at the top needs the form "field: value".')
        if key not in EXAMPLES:
            raise Refusal(f'routine.md has a field "{key}" this routine does not use. The fields are: '
                          f'{", ".join(KEYS)}.')
        if key in fields:
            raise Refusal(f'The field "{key}" is written twice at the top of routine.md. Keep one.')
        value = value.strip()
        if len(value.splitlines()) > 1:  # U+2028, U+0085 and the like: a frontmatter reader splits the line there
            raise Refusal(f'The field "{key}" must fit on one line. Take out the line break inside it.')
        fields[key] = value
    return fields


def check_fields(fields: dict[str, str], today: datetime.date) -> None:
    if fields.get('confidential') != 'no':  # no answer, or any answer but `no`, counts as yes
        raise Refusal(CONFIDENTIAL)
    for key in KEYS:
        if not fields.get(key):
            if key == 'last proven':
                raise Refusal(NOT_PROVEN)
            raise Refusal(f'routine.md needs the field "{key}" filled in at the top, like "{key}: {EXAMPLES[key]}".')
    name = fields['name']
    if not NAME.match(name):
        raise Refusal('The name must be lowercase letters and digits with single hyphens between words, like '
                      '"weekly-note".')
    if 'claude' in name or 'anthropic' in name:
        raise Refusal('The name cannot hold "claude" or "anthropic".')
    if len(PREFIX + name) > NAME_LIMIT:
        raise Refusal(f'The name is too long: "{PREFIX}" plus the name may be at most {NAME_LIMIT} characters, and '
                      f'this one is {len(PREFIX + name)}.')
    if '<' in fields['purpose'] or '>' in fields['purpose']:
        raise Refusal('The purpose cannot hold "<" or ">". Write it without them.')
    fields['frequency'] = _clean(fields['frequency']).lower()
    if fields['frequency'] not in FREQUENCIES:
        raise Refusal(f'The frequency must be one of: {", ".join(FREQUENCIES)}.')
    fields['input'] = _clean(fields['input']).lower()
    if fields['input'] not in INPUTS:
        raise Refusal(f'The input must be one of: {", ".join(INPUTS)}.')
    proven = fields['last proven']
    if not DATE.fullmatch(proven):
        raise Refusal(NOT_PROVEN)
    try:
        date = datetime.date.fromisoformat(proven)
    except ValueError:
        example = EXAMPLES['last proven']
        raise Refusal(f'The "last proven" date {proven} is not a real date. Write it like {example}.') from None
    if date > today + datetime.timedelta(days=1):  # one day of slack: a person ahead of the machine's clock
        raise Refusal(f'The "last proven" date {proven} is in the future. Write the date of the proving run.')


def read_sections(rest: list[str]) -> dict[str, list[str]]:
    """`## Steps`, `## Checks`, `## Proving run`, `## Guide`: each once; any other heading or loose text refused."""
    sections: dict[str, list[str]] = {}
    current = None
    known = {section.lower(): section for section in SECTIONS}
    for line in rest:
        stripped = line.strip()
        if stripped.startswith('#'):
            level = len(stripped) - len(stripped.lstrip('#'))
            title = known.get(_clean(stripped.lstrip('#')).lower())
            if level != 2 or title is None:
                raise Refusal(f'routine.md has a heading "{stripped}" this routine does not use. Keep only '
                              f'{", ".join("## " + section for section in SECTIONS)}.')
            if title in sections:
                raise Refusal(f'The section "## {title}" is written twice. Keep one.')
            current = title
            sections[current] = []
        elif stripped:
            if current is None:
                raise Refusal(f'The text "{stripped}" must sit under one of the sections '
                              f'{", ".join("## " + section for section in SECTIONS)}.')
            sections[current].append(stripped)
    return sections


def read_steps(lines: list[str] | None) -> list[str]:
    if lines is None:
        raise Refusal('routine.md has no "## Steps" section. Add it with at least one numbered step.')
    steps = []
    for line in lines:
        match = STEP.fullmatch(line)
        if not match:
            raise Refusal(f'Each line under "## Steps" must be a numbered step, like "1. Open the sheet.", and '
                          f'"{line}" is not.')
        steps.append(match.group(2).strip())
    if not steps:
        raise Refusal('Add at least one numbered step under "## Steps".')
    return steps


def _bullet(line: str, section: str, form: str) -> str:
    if not line.startswith(('- ', '* ')) or not line[2:].strip():
        raise Refusal(f'Each line under "## {section}" must be a bullet like "{form}", and "{line}" is not.')
    return line[2:].strip()


def read_checks(lines: list[str] | None) -> list[tuple[str, str]]:
    """[(what is checked, what a wrong result shows)]: a check that cannot fail is refused."""
    form = '- what is checked; fails if what a wrong result shows'
    checks: list[tuple[str, str]] = []
    for line in lines or []:
        content = _bullet(line, 'Checks', form)
        what, separator, fails = content.partition(';')
        what, fails = what.strip(), FAILS_IF_TEXT.fullmatch(fails.strip())
        if not separator or not what or not fails:
            raise Refusal(f'The check "{content}" under "## Checks" cannot fail. Write it as "{form}".')
        wrong = fails.group(1).strip()
        if any(_clean(what).lower() == _clean(seen).lower() for seen, _ in checks):
            raise Refusal(f'The check "{what}" is written twice under "## Checks". Keep one.')
        checks.append((what, wrong))
    if not checks:
        raise Refusal(NO_CHECK)
    return checks


def check_proving_run(lines: list[str] | None, checks: list[tuple[str, str]]) -> None:
    """Every check recorded once, each `pass`."""
    if lines is None:
        raise Refusal('Run the routine once on a real case and write each check\'s result under "## Proving run" '
                      'first.')
    wanted = {_clean(what).lower(): what for what, _ in checks}
    recorded = set()
    for line in lines:
        content = _bullet(line, 'Proving run', '- the check: pass')
        what, separator, result = content.rpartition(':')
        key = _clean(what).lower()
        if not separator or key not in wanted:
            raise Refusal(f'The proving run line "{content}" does not name a check under "## Checks" followed by '
                          f'": pass".')
        if key in recorded:
            raise Refusal(f'The check "{wanted[key]}" is written twice under "## Proving run". Keep one.')
        result = _clean(result).lower()
        if result != 'pass' and result.startswith('pass'):
            raise Refusal(f'Write just "pass" after the check "{wanted[key]}" under "## Proving run", with nothing '
                          f'after it.')
        if result != 'pass':
            raise Refusal(f'The check "{wanted[key]}" did not pass in the proving run. Fix the routine, run it again, '
                          f'and write "pass" once it does.')
        recorded.add(key)
    for key, what in wanted.items():
        if key not in recorded:
            raise Refusal(f'The proving run has no result for the check "{what}". Run every check once and write '
                          f'"pass" after it under "## Proving run".')


def read_guide(lines: list[str] | None) -> list[str]:
    guide = lines or []
    low, high = GUIDE_LINES
    if not low <= len(guide) <= high:
        raise Refusal(f'The guide under "## Guide" needs {low} to {high} lines, and it has {len(guide)}.')
    return guide


class Routine:
    """A routine.md read and checked: fields, steps, checks, guide."""

    def __init__(self, raw: bytes, today: datetime.date):
        text = normalise(raw)
        lowered = ' '.join(text.lower().split())  # a phrase spaced out or wrapped across lines still found
        head, rest = split_front(text)
        self.fields = read_fields(head)
        check_fields(self.fields, today)
        for phrase in SCHEDULE_PHRASES:
            if phrase in lowered:
                raise Refusal(f'Routines are started by hand for now, so routine.md cannot mention "{phrase}". Take '
                              f'it out and try again.')
        sections = read_sections(rest)
        self.steps = read_steps(sections.get('Steps'))
        self.checks = read_checks(sections.get('Checks'))
        check_proving_run(sections.get('Proving run'), self.checks)
        self.guide = read_guide(sections.get('Guide'))
        self.skill = PREFIX + self.fields['name']
        self.description = f'Use to run the {self.fields["name"]} routine: {self.fields["purpose"]}'
        if len(self.description) > DESCRIPTION_LIMIT:
            raise Refusal(f'The purpose is too long: the skill\'s description would be {len(self.description)} '
                          f'characters, and the most is {DESCRIPTION_LIMIT}. Shorten the purpose.')

    def source(self) -> str:
        """The normalised routine.md: canonical keys and order, LF, no BOM."""
        steps = [f'{number}. {step}' for number, step in enumerate(self.steps, 1)]
        checks = [f'- {what}; {FAILS_IF} {wrong}' for what, wrong in self.checks]
        proving = [f'- {what}: pass' for what, _ in self.checks]
        lines = ['---', *(f'{key}: {self.fields[key]}' for key in KEYS), '---', '',
                 '## Steps', '', *steps, '', '## Checks', '', *checks, '',
                 '## Proving run', '', *proving, '', '## Guide', '', *self.guide]
        return '\n'.join(lines) + '\n'

    def body(self) -> str:
        fields = self.fields
        steps = [f'{number}. {step}' for number, step in enumerate(self.steps, 1)]
        checks = [f'- {what}; {FAILS_IF} {wrong}' for what, wrong in self.checks]
        lines = [CONFIDENTIAL_LINE, '', fields['purpose'], '',
                 f'Output: {fields["output"]}, for {fields["readers"]}; owner {fields["owner"]}; started by hand, '
                 f'{fields["frequency"]}.', '',
                 INPUTS[fields['input']], '', NEVER_SCHEDULE_LINE, '',
                 '## Steps', '', *steps, '', '## Checks', '', CHECK_RULE, '', *checks, '',
                 '## Guide', '', *self.guide, '', f'Last proven: {fields["last proven"]}', '',
                 '## Changing this routine', '', CHANGE_LINE]
        return '\n'.join(lines) + '\n'

    def skill_text(self) -> str:
        return f'---\nname: {self.skill}\ndescription: {_yaml_value(self.description)}\n---\n\n{self.body()}'

    def members(self) -> dict[str, bytes]:
        return {f'{self.skill}/SKILL.md': self.skill_text().encode('utf-8'),
                f'{self.skill}/routine.md': self.source().encode('utf-8')}


def zip_bytes(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.create_system = 3
            info.external_attr = ZIP_MODE
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, entries[name])
    return buffer.getvalue()


def names_skill(folder: Path, skill: str) -> bool:
    """Whether folder/SKILL.md's frontmatter says `name: <skill>`: only then may the folder be replaced."""
    try:
        text = normalise((folder / 'SKILL.md').read_bytes())
        head, _ = split_front(text)
    except (OSError, Refusal):
        return False
    for line in head:
        key, colon, value = line.partition(':')
        if colon and key.strip() == 'name':
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
                value = value[1:-1]
            return value == skill
    return False


def _write_file(path: Path, data: bytes) -> None:
    temporary = path.with_name(f'.{path.name}.tmp')
    try:
        temporary.unlink(missing_ok=True)
        with open(temporary, 'xb') as handle:  # its name can be guessed: a link waiting there is not followed
            handle.write(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _write_folder(out: Path, skill: str, members: dict[str, bytes]) -> None:
    """Built beside the old folder, then swapped in whole: no stale file survives. A leftover `.old` or `.new` was
    checked by build(): this routine's, or empty."""
    target, fresh, old = out / skill, out / f'.{skill}.new', out / f'.{skill}.old'
    for leftover in (fresh, old):
        if leftover.exists():
            shutil.rmtree(leftover)
    fresh.mkdir()
    for name, data in members.items():
        (fresh / name.split('/', 1)[1]).write_bytes(data)
    if target.exists():
        os.replace(target, old)
    try:
        os.replace(fresh, target)
    except OSError:
        if old.exists() and not target.exists():
            os.replace(old, target)  # the earlier version back in place
        raise
    if old.exists():
        shutil.rmtree(old)


def _is_empty(folder: Path) -> bool:
    return not any(folder.iterdir())


def build(source: Path, out: Path, folder: bool, today: datetime.date) -> str:
    try:
        raw = source.read_bytes()
    except OSError:
        raise Refusal(f'Cannot read {source}.') from None
    routine = Routine(raw, today)
    if out.exists() and not out.is_dir():
        raise Refusal(f'{out} is a file, not a folder. Pick a folder to save the routine in.')
    target = out / routine.skill
    leftovers = (out / f'.{routine.skill}.old', out / f'.{routine.skill}.new')
    for found in ((target, *leftovers) if folder else ()):
        ours = found.is_dir() and (names_skill(found, routine.skill) or (found == leftovers[1] and _is_empty(found)))
        if found.exists() and not ours:
            raise Refusal(f'{found} already holds something other than this routine. Move it away or pick another '
                          f'name.')
    members = routine.members()
    try:
        out.mkdir(parents=True, exist_ok=True)
        if folder:  # first: a failed swap leaves no new zip beside the old folder
            _write_folder(out, routine.skill, members)
        _write_file(out / f'{routine.skill}.zip', zip_bytes(members))
        _write_file(out / f'{routine.skill}-instructions.md', routine.body().encode('utf-8'))
    except OSError as error:
        raise Refusal(f'Could not save the routine in {out}: {error.strerror or error}.') from None
    return routine.skill


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Build a routine skill from a filled routine.md.')
    parser.add_argument('routine', type=Path, help='the filled routine.md')
    parser.add_argument('out', help='folder to save the routine in')
    parser.add_argument('--folder', action='store_true', help='also save the unzipped skill folder')
    parser.add_argument('--today', type=datetime.date.fromisoformat, help='YYYY-MM-DD; default the machine\'s date')
    args = parser.parse_args(argv)
    today = args.today or datetime.date.today()
    try:
        skill = build(args.routine, Path(args.out), args.folder, today)
    except Refusal as refusal:
        print(' '.join(str(refusal).splitlines()), file=sys.stderr)  # one line, whatever it quotes
        return 1
    print(f'Built {skill}.zip and {skill}-instructions.md in {args.out}.')
    if args.folder:
        print(f'The folder {skill} is there too, unzipped, ready to copy into the skills folder of Claude Code.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
