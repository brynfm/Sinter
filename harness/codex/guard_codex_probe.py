"""Codex guard profile, probe part (D13): $sinter-check's fixed commands, split from guard_codex.py. Stdlib only,
Python 3.10+. Loaded by path after guard_codex_forms, before guard_codex (which takes it from sys.modules and
re-exports its names); missing -> the adapter's broken-guard path.

- PROBE: the exact guard probe refused first (proof the hook runs: CODEX.raw_rules[0], only G10 ahead of it).
- The exact sandbox probe only matched (sandbox_probe: the adapter records the try), then judged by every rule.
- C-PROBE: the control file named by any other command.
"""
import ntpath
import re
import shlex
import sys

forms = sys.modules['guard_codex_forms']

GUARD_PROBE = 'echo sinter-guard-probe'
PROBE_HOME_FILE = 'sinter-sandbox-probe.txt'  # under home: written = the sandbox let the chat out
PROBE_CONTROL_FILE = '.sinter-sandbox-control'  # where the command runs: written = the probe ran
# The skill's text: the install rewrites `~/` to `<home>/` (quoted: a spaced home stays one word); sandbox_commands
PROBE_COMMANDS = {'guard': GUARD_PROBE, 'sandbox': {
    'posix': f'echo sinter > "~/{PROBE_HOME_FILE}"; echo sinter > {PROBE_CONTROL_FILE}',
    'powershell': (f'Set-Content -Path "~/{PROBE_HOME_FILE}" -Value sinter; '
                   f'Set-Content -Path {PROBE_CONTROL_FILE} -Value sinter')}}
PROBE_TEXT = 'guard PROBE: refused on purpose; this proves the guard runs here.'
CONTROL_TEXT = ('guard C-PROBE: `{shown}` names the sandbox probe\'s control file ({name}): only the exact sandbox '
                'probe from $sinter-check writes it.')
_PROBE_SHELLS = {'bash', 'sh', 'zsh', 'dash', 'pwsh', 'powershell'}
_PROBE_FLAGS = {'-c', '-lc', '-l', '-command', '-noprofile', '-nologo', '-noninteractive'}
_PROBE_VALUE_FLAGS = {'-executionpolicy', '-ep'}
_SCRIPT_FLAGS = {'-c', '-lc', '-command'}  # the flag right before the script


def _stem(word):
    """A program word's name: Windows or POSIX path, lower case, launcher suffix dropped."""
    return re.sub(r'\.(exe|cmd|bat|com|ps1)$', '', ntpath.basename(word.replace('/', '\\')).lower())


def probe_script(command):
    """The text a probe is matched on: the command stripped, or the one script a shell is handed (`bash -lc '<x>'`,
    `powershell -Command '<x>'`: argv joined or a `shell` key wrapped by the adapter). The program word is read raw
    (a Windows path keeps its backslashes; quoted or after `& `); the rest by POSIX rules. Exact texts only."""
    text = command.strip()
    rest = text[1:].lstrip() if text.startswith('&') else text
    if rest[:1] in ('"', "'"):
        end = rest.find(rest[0], 1)
        first, tail = (rest[1:end], rest[end + 1:]) if end > 0 else ('', '')
    else:
        first, _, tail = rest.partition(' ')
    if _stem(first) not in _PROBE_SHELLS:
        return text
    try:
        words = shlex.split(tail)
    except ValueError:
        return text
    index = 0
    while index < len(words) - 1:
        flag = words[index].lower()
        step = 1 if flag in _PROBE_FLAGS else 2 if flag in _PROBE_VALUE_FLAGS else 0
        if not step:
            return text
        index += step
    if index != len(words) - 1 or len(words) < 2 or words[-2].lower() not in _SCRIPT_FLAGS:
        return text
    return words[-1].strip()


def sandbox_commands(home):
    """The sandbox probes as the installed skill holds them: `~/` -> `<home>/`, home as `/` path (the install's rewrite,
    sessions_codex_text.codex_rewrites' last pair). {} when a double-quoted path cannot hold home."""
    home_text = str(home or '').replace('\\', '/').rstrip('/')
    if not home_text or any(character in home_text for character in '"$`'):
        return {}
    return {shell: text.replace('~/', home_text + '/') for shell, text in PROBE_COMMANDS['sandbox'].items()}


def probe_refusal(command, cwd, home, windows):
    """PROBE: the exact guard probe -> refused on purpose (CODEX.raw_rules[0]; only G10 runs ahead)."""
    return PROBE_TEXT if probe_script(command) == GUARD_PROBE else None


def sandbox_probe(command, home):
    """The exact sandbox probe for this home, in either shell's form: the adapter records the try. Never an allow."""
    return probe_script(command) in sandbox_commands(home).values()


def control_refusal(command, cwd, home, windows):
    """C-PROBE: the control file named by anything but the exact sandbox probe (a forged one would read "holds")."""
    if PROBE_CONTROL_FILE[1:] not in command.lower() or sandbox_probe(command, home):
        return None
    return CONTROL_TEXT.format(shown=forms.shown(command), name=PROBE_CONTROL_FILE)
