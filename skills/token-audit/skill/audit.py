#!/usr/bin/env python3
"""token-audit: measures a setup for token waste. Reads settings and transcripts' usage numbers; prints; the one write is
`mark`'s own state. Never prints an environment value, never reads a login file, keeps no message text. `lookback` alone
reads typed prompts and prints 80 chars of each repeated one: owner-only output, nothing stored."""
import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Windows: an exe in the starting folder must not run in place of schtasks; Claude Code sets this, a plain terminal does not.
os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')

ONE_FILE_TOKENS = 5_000
ALL_FILES_TOKENS = 10_000
CHARS_PER_TOKEN = 4  # file sizes only: the transcripts' numbers are exact
SHELL_CHARS = 8_000
CACHE_TTL_MINUTES = 60
DUE_DAYS = 30
COLD_RED, COLD_AMBER = 10.0, 5.0  # share of all cost
PROXY_VARIABLES = ('ANTHROPIC_BASE_URL', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BEDROCK_BASE_URL', 'ANTHROPIC_VERTEX_BASE_URL',
                   'CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_VERTEX', 'CLAUDE_CODE_USE_FOUNDRY')
MODEL_VARIABLES = ('ANTHROPIC_MODEL', 'CLAUDE_CODE_SUBAGENT_MODEL', 'CLAUDE_CODE_EFFORT_LEVEL')
SWITCHING_MODELS = ('opusplan',)  # a model name that changes model by itself
IMPORT = re.compile(r'^@(\S+)\s*$', re.MULTILINE)
FRONT_MODEL = re.compile(r'^model:\s*(\S+)', re.MULTILINE)
EVERY_MINUTES = re.compile(r'^\*/(\d+)\s')
SCHEDULED_WORDS = re.compile(r'claude|sinter', re.IGNORECASE)
TIMEOUT_S = 30
LOOKBACK_DAYS = 30
REPEAT_COUNT, REPEAT_DAYS, REPEAT_TOP, REPEAT_WORDS, EXAMPLE_CHARS = 3, 2, 15, 6, 80  # a repeat: count on distinct days
IDLE_PROMPTS = ('go', 'continue', 'yes', 'ok', 'carry on')  # never worth automating
DIGITS = re.compile(r'\d+')
SLASH_COMMAND = re.compile(r'<command-name>/?([^<\s]+)</command-name>')
# Cache read against the model's own input price (Anthropic's pricing page). Others 0.1.
READ_WEIGHTS = (('opus-5-6', .05), ('sonnet-5-6', .05), ('opus-5-5', .05), ('sonnet-5-5', .05), ('fable-5-1', .025),
                ('fable-5-2', .025))


def config_dir(env) -> Path:
    value = env.get('CLAUDE_CONFIG_DIR')
    return Path(value) if value else Path(env.get('USERPROFILE') or env.get('HOME') or Path.home()) / '.claude'


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def tokens_of(path: Path) -> int:
    try:
        return len(path.read_text(encoding='utf-8', errors='replace')) // CHARS_PER_TOKEN
    except OSError:
        return 0


def instruction_files(project: Path, claude: Path) -> list[Path]:
    """Every CLAUDE.md in scope with its @imports, or every AGENTS.md where there is none (Claude Code reads it in their
    place only), and the rule files that load in every session (no `paths:`)."""
    own, folders = claude / 'CLAUDE.md', [project, *project.parents]
    memory = [folder / name for folder in folders for name in ('CLAUDE.md', '.claude/CLAUDE.md')]
    users = (own, Path.home() / '.claude' / 'CLAUDE.md')  # the machine's own: beside it AGENTS.md is still read
    shadowing = [path for path in [*memory, *(folder / 'CLAUDE.local.md' for folder in folders)]
                 if path.is_file() and path not in users]
    fallback = [] if shadowing else [folder / name for folder in folders for name in ('AGENTS.md', '.claude/AGENTS.md')]
    found = [own, *memory, *fallback]
    for rules in (claude / 'rules', project / '.claude' / 'rules'):
        if rules.is_dir():
            found += [path for path in sorted(rules.rglob('*.md'))
                      if not re.match(r'---\n(?:.*\n)*?paths:', path.read_text(encoding='utf-8', errors='replace'))]
    seen: dict[str, Path] = {}
    queue = [path for path in found if path.is_file()]
    while queue:
        path = queue.pop(0)
        key = str(path.resolve())
        if key in seen:
            continue
        seen[key] = path
        for name in IMPORT.findall(path.read_text(encoding='utf-8', errors='replace')):
            target = Path(name).expanduser() if name.startswith('~') else path.parent / name
            if target.is_file():
                queue.append(target)
    return list(seen.values())


def memory_section(project: Path, claude: Path) -> dict:
    sizes = {str(path): tokens_of(path) for path in instruction_files(project, claude)}
    return {'files': sizes, 'total': sum(sizes.values()),
            'over': [name for name, size in sizes.items() if size > ONE_FILE_TOKENS]}


def tool_section(project: Path, claude: Path, env) -> dict:
    settings = read_json(claude / 'settings.json')
    servers = set(settings.get('mcpServers') or {}) | set(read_json(project / '.mcp.json').get('mcpServers') or {})
    plugins = [name for name, on in (settings.get('enabledPlugins') or {}).items() if on is True]
    for plugin in plugins:
        short, _, market = plugin.partition('@')
        for manifest in (claude / 'plugins' / 'cache' / market / short).glob('*/.mcp.json'):
            servers |= {f'{short}:{name}' for name in read_json(manifest).get('mcpServers', read_json(manifest))}
            break
    from_settings = settings.get('env') or {}
    proxies = sorted(name for name in PROXY_VARIABLES if env.get(name) or from_settings.get(name))
    return {'servers': sorted(servers), 'plugins': sorted(plugins), 'proxyVariables': proxies,  # names, never values
            'deferral': 'UNKNOWN: a session sees it', 'connectors': 'UNKNOWN: a session sees them'}


def model_section(claude: Path, env) -> dict:
    settings = read_json(claude / 'settings.json')
    model = settings.get('model')
    shown = {key: settings[key] for key in ('model', 'effortLevel', 'modelSettings', 'fallbackModel') if key in settings}
    set_by_env = sorted(name for name in MODEL_VARIABLES if env.get(name))
    return {'settings': shown, 'environment': set_by_env, 'switchesByItself': model in SWITCHING_MODELS}


def hook_section(claude: Path) -> dict:
    hooks = read_json(claude / 'settings.json').get('hooks') or {}
    commands = [f"{group.get('matcher', '')}: {hook.get('command', '')}"
                for group in hooks.get('PreToolUse', []) for hook in group.get('hooks', [])]
    return {'events': sorted(hooks), 'preToolUse': commands}


def agent_section(project: Path, claude: Path) -> dict:
    agents = {}
    for folder in (claude / 'agents', project / '.claude' / 'agents'):
        for path in sorted(folder.glob('*.md')) if folder.is_dir() else []:
            found = FRONT_MODEL.search(path.read_text(encoding='utf-8', errors='replace').split('\n---', 1)[0])
            agents[str(path)] = found.group(1) if found else 'inherits'
    return agents


def _run(args: list[str]) -> str:
    try:
        done = subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=TIMEOUT_S,
                              stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError):
        return ''
    return done.stdout if done.returncode == 0 else ''


def scheduled_section(run=_run) -> list[dict]:
    """Local schedules that name Claude or Sinter; a cron `*/N` gets its interval, others say UNKNOWN."""
    rows = []
    if sys.platform == 'win32':
        for line in run(['schtasks', '/query', '/fo', 'csv', '/nh']).splitlines():
            name = line.split('","')[0].strip('"')
            if SCHEDULED_WORDS.search(name):
                rows.append({'what': name, 'minutes': None})
    else:
        for line in run(['crontab', '-l']).splitlines():
            if SCHEDULED_WORDS.search(line) and not line.lstrip().startswith('#'):
                every = EVERY_MINUTES.match(line)
                rows.append({'what': line.strip(), 'minutes': int(every.group(1)) if every else None})
    for row in rows:
        row['missesCache'] = None if row['minutes'] is None else row['minutes'] > CACHE_TTL_MINUTES
    return rows


@dataclass
class Spend:
    read: float = 0
    write: float = 0
    uncached: float = 0
    output: float = 0
    main: float = 0
    agents: float = 0
    cold: float = 0
    cold_wakes: int = 0
    wake_contexts: list = field(default_factory=list)
    shell_results: int = 0
    shell_large: int = 0
    shell_large_chars: int = 0

    @property
    def total(self) -> float:
        return self.read + self.write + self.uncached + self.output


def read_weight(model: object) -> float:
    return next((weight for name, weight in READ_WEIGHTS if name in str(model)), .1)


def _rows(path: Path, spend: Spend | None = None, since: datetime | None = None) -> list[tuple]:
    """One row per request, oldest first: (time, read, write, write cost, uncached, output, read weight). A request's lines repeat
    with one id: the last wins. With `spend`, also tallies shell result sizes from `since` on (a length, never the text)."""
    seen: dict = {}
    names: dict = {}
    stamp = since.strftime('%Y-%m-%dT%H:%M:%S') if since else ''
    with open(path, encoding='utf-8', errors='replace') as lines:
        for line in lines:
            shell = spend is not None and ('"tool_use"' in line or '"tool_result"' in line)
            if not shell and '"usage"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            message = entry.get('message') if isinstance(entry, dict) else None
            if not isinstance(message, dict):
                continue
            if shell and isinstance(message.get('content'), list) and str(entry.get('timestamp', '')) >= stamp:
                _tally_shell(message['content'], names, spend)
            usage = message.get('usage')
            if entry.get('type') != 'assistant' or not isinstance(usage, dict) or message.get('model') == '<synthetic>':
                continue
            write = usage.get('cache_creation_input_tokens') or 0
            short = (usage.get('cache_creation') or {}).get('ephemeral_5m_input_tokens') or 0
            try:
                when = datetime.fromisoformat(entry['timestamp'].replace('Z', '+00:00'))
            except (KeyError, ValueError, AttributeError):
                continue
            seen[message.get('id') or entry.get('uuid')] = (
                when, usage.get('cache_read_input_tokens') or 0, write, short * 1.25 + (write - short) * 2,
                usage.get('input_tokens') or 0, usage.get('output_tokens') or 0, read_weight(message.get('model')))
    return sorted(seen.values(), key=lambda row: row[0])


def _tally_shell(content: list, names: dict, spend: Spend) -> None:
    for part in content:
        if not isinstance(part, dict):
            continue
        if part.get('type') == 'tool_use':
            names[part.get('id')] = part.get('name')
        elif part.get('type') == 'tool_result' and names.get(part.get('tool_use_id')) in ('Bash', 'PowerShell'):
            body = part.get('content')
            size = len(body) if isinstance(body, str) else sum(
                len(item.get('text', '')) for item in body or [] if isinstance(item, dict))
            spend.shell_results += 1
            if size >= SHELL_CHARS:
                spend.shell_large += 1
                spend.shell_large_chars += size


def _context(row: tuple) -> int:
    return row[1] + row[2] + row[4]


def cache_section(claude: Path, now: datetime, days: int) -> dict:
    since = now - timedelta(days=days)
    spend = Spend()
    newest: tuple[float, Path] | None = None
    root = claude / 'projects'
    for path in root.rglob('*.jsonl') if root.is_dir() else []:
        try:
            changed = path.stat().st_mtime
        except OSError:
            continue
        if datetime.fromtimestamp(changed, timezone.utc) < since:
            continue
        is_agent = 'subagents' in path.parts
        if not is_agent and (newest is None or changed > newest[0]):
            newest = (changed, path)
        rows = _rows(path, None if is_agent else spend, since)
        for before, row in zip([None, *rows], rows):
            if row[0] < since:
                continue
            spend.read += row[1] * row[6]
            spend.write += row[3]
            spend.uncached += row[4]
            spend.output += row[5] * 5
            worth = row[1] * row[6] + row[3] + row[4] + row[5] * 5
            if is_agent:
                spend.agents += worth
                continue
            spend.main += worth
            if before and (row[0] - before[0]).total_seconds() / 60 >= CACHE_TTL_MINUTES and row[2] > 0 \
                    and _context(row) >= _context(before) * .7:
                spend.cold += row[3]
                spend.cold_wakes += 1
                spend.wake_contexts.append(_context(row))
    latest = _rows(newest[1]) if newest else []
    total = spend.total or 1
    return {
        'days': days, 'inputEquivalentM': round(spend.total / 1e6, 1),
        'shares': {name: round(100 * value / total, 1) for name, value in (
            ('cache read', spend.read), ('cache write', spend.write), ('uncached', spend.uncached), ('output', spend.output))},
        'agentsShare': round(100 * spend.agents / total, 1),
        'coldWakes': spend.cold_wakes, 'coldCostM': round(spend.cold / 1e6, 1), 'coldShare': round(100 * spend.cold / total, 1),
        'wakeContextMedian': int(statistics.median(spend.wake_contexts)) if spend.wake_contexts else 0,
        'shellResults': spend.shell_results, 'shellLarge': spend.shell_large,
        'shellLargeTokens': spend.shell_large_chars // CHARS_PER_TOKEN,
        'newestSession': {'firstContext': _context(latest[0]), 'lastContext': _context(latest[-1]), 'calls': len(latest)}
        if latest else None}


def findings(report: dict) -> list[tuple]:
    """(cost for the sort, finding, severity, evidence, what it costs); severity by the constants above."""
    cache, memory = report['cache'], report['memory']
    rows: list[tuple] = []
    calls_note = f"{cache['days']} days"
    cold = cache['coldShare']
    rows.append((cache['coldCostM'], 'Cold wakes rewrite the cache', 'RED' if cold >= COLD_RED else 'AMBER' if cold >= COLD_AMBER
                 else 'GREEN', f"{cache['coldWakes']} wakes, context median {cache['wakeContextMedian']}", f"{cache['coldCostM']}M = {cold}% ({calls_note})"))
    share = cache['agentsShare']
    rows.append((cache['inputEquivalentM'] * share / 100, 'Agents', 'GREEN', f'{share}% of cost',
                 f"{round(cache['inputEquivalentM'] * share / 100, 1)}M ({calls_note}); weigh against main-session context saved"))
    over_all = memory['total'] > ALL_FILES_TOKENS
    rows.append((0, 'Instruction files loaded every session', 'RED' if over_all and memory['over'] else 'AMBER' if over_all or memory['over']
                 else 'GREEN', f"{memory['total']} tokens by size; over {ONE_FILE_TOKENS}: {memory['over'] or 'none'}",
                 'in every call of every session; `sessions.py tokens` category instructions has the share'))
    large = cache['shellLargeTokens'] / 1e6
    rows.append((large * 2, f'Shell results over {SHELL_CHARS} chars', 'AMBER' if cache['shellLarge'] else 'GREEN',
                 f"{cache['shellLarge']} of {cache['shellResults']}", f'{round(large, 1)}M tokens on arrival, then re-read every call until compaction'))
    if report['model']['switchesByItself']:
        rows.append((0, 'A model that switches by itself', 'RED', str(report['model']['settings'].get('model')), 'each switch rewrites the whole cache'))
    if report['tools']['proxyVariables']:
        rows.append((0, 'Proxy variables set', 'AMBER', ', '.join(report['tools']['proxyVariables']), 'UNKNOWN: check tool deferral'))
    for row in report['scheduled']:
        if row['missesCache']:
            rows.append((0, f"Scheduled every {row['minutes']} min", 'AMBER', row['what'], f'misses the {CACHE_TTL_MINUTES} min cache on every fire'))
    inheriting = [path for path, model in report['agents'].items() if model == 'inherits']
    if inheriting:
        rows.append((0, 'Agent files with no model', 'GREEN', ', '.join(inheriting), "the session's model unless the call names one"))
    rows.sort(key=lambda row: -row[0])
    return rows


def build(project: Path, claude: Path, env, now: datetime, days: int, run=_run) -> dict:
    report = {'memory': memory_section(project, claude), 'tools': tool_section(project, claude, env),
              'model': model_section(claude, env), 'hooks': hook_section(claude), 'agents': agent_section(project, claude),
              'scheduled': scheduled_section(run), 'cache': cache_section(claude, now, days)}
    report['findings'] = [list(row[1:]) for row in findings(report)]
    return report


STATE_NAME = 'sinter'  # the product's state folder name under <claude>, ~/.gemini, %LOCALAPPDATA%, ~/.local/state
OLD_STATE_NAME = 'cide'  # reader: an old install's folder, used until its state is moved
MIGRATED_MARK = '.migrated'  # in the new folder: the state move finished, the old folder is no longer read


def state_dir(parent: Path, name: str = STATE_NAME, old: str = OLD_STATE_NAME) -> Path:
    """The state folder under `parent`: `name` once it holds installed.json or MIGRATED_MARK (an install or the state
    move wrote it), else an old install's `old` while that folder exists, else `name` (a fresh machine). Copied into
    every script that needs it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    current = parent / name
    if (current / 'installed.json').is_file() or (current / MIGRATED_MARK).exists():
        return current
    previous = parent / old
    return previous if previous.is_dir() else current


def state_path(claude: Path) -> Path:
    return state_dir(claude) / 'token-audit.json'


def signature(project: Path, claude: Path) -> dict:
    """What, once changed, makes the next audit due: plugins, MCP servers, agents, instruction files by size."""
    tools = tool_section(project, claude, {})
    return {'plugins': tools['plugins'], 'servers': tools['servers'], 'agents': sorted(agent_section(project, claude)),
            'instructions': {str(path): tokens_of(path) for path in instruction_files(project, claude)}}


def _major(old: dict, new: dict) -> list[str]:
    """A file added, or changed by over a tenth: a small edit is no reason to audit."""
    changed = [name for name, size in new.items() if name not in old or abs(size - old[name]) > old[name] / 10]
    return [f'instruction file {name}' for name in changed]


def due(project: Path, claude: Path, now: datetime) -> tuple[bool, str]:
    state = read_json(state_path(claude))
    if 'at' not in state:
        return True, 'due: no audit recorded on this machine'
    last = datetime.fromisoformat(state['at'])
    reasons = []
    if now - last >= timedelta(days=DUE_DAYS):
        reasons.append(f'{DUE_DAYS} days since {last.date()}')
    old, new = state.get('signature', {}), signature(project, claude)
    for name in ('plugins', 'servers', 'agents'):
        added = sorted(set(new[name]) - set(old.get(name, [])))
        if added:
            reasons.append(f"new {name}: {', '.join(added)}")
    reasons += _major(old.get('instructions', {}), new['instructions'])
    return (True, f"due: {'; '.join(reasons)} (last {last.date()})") if reasons else (False, f'not due (last {last.date()})')


def mark(project: Path, claude: Path, now: datetime) -> str:
    path = state_path(claude)
    text = json.dumps({'at': now.isoformat(), 'signature': signature(project, claude)}, indent=2)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix('.part')
        part.write_text(text, encoding='utf-8')
        os.replace(part, path)
    except OSError as error:
        return f'Not recorded: {path} cannot be written ({error}).'
    return f'Recorded {now.date()} in {path}.'


def show(report: dict) -> str:
    lines = []
    for name in ('memory', 'tools', 'model', 'hooks', 'agents', 'scheduled', 'cache'):
        lines.append(f'{name.upper()}\n{json.dumps(report[name], indent=1)}')
    lines.append('FINDING | SEVERITY | EVIDENCE | WHAT IT IS COSTING')
    lines += [' | '.join(row) for row in report['findings']]
    return '\n'.join(lines)


def installed_skills(claude: Path) -> list[str]:
    """Folder names under skills/, plus plugin skills as `<plugin>:<folder>` from installed_plugins.json."""
    names = {path.parent.name for path in (claude / 'skills').glob('*/SKILL.md')}
    plugins = read_json(claude / 'plugins' / 'installed_plugins.json').get('plugins')
    for plugin, installs in (plugins.items() if isinstance(plugins, dict) else []):
        for install in installs if isinstance(installs, list) else []:
            root = install.get('installPath') if isinstance(install, dict) else None
            if isinstance(root, str):
                names |= {f"{plugin.partition('@')[0]}:{path.parent.name}" for path in Path(root).glob('skills/*/SKILL.md')}
    return sorted(names)


def _typed_text(entry: dict) -> str | None:
    """What the person typed: a plain user message, no meta entry, tool result, summary or <wrapper>; else None.
    Who sent it: `origin.kind`, else `turnOrigin` (plugin, peer, task notice = not typed); transcripts without either
    (older versions): `entrypoint` sdk-cli = a headless run, `promptSource` system = a harness message.
    `promptSource` sdk alone decides nothing: the VS Code panel marks typed prompts so."""
    origin = entry.get('origin')
    sender = origin.get('kind') if isinstance(origin, dict) else entry.get('turnOrigin')
    if sender is not None and sender != 'human':
        return None
    if sender is None and (entry.get('entrypoint') == 'sdk-cli' or entry.get('promptSource') == 'system'):
        return None
    message = entry.get('message')
    content = message.get('content') if isinstance(message, dict) else None
    if isinstance(content, list):
        if any(not isinstance(part, dict) or part.get('type') == 'tool_result' for part in content):
            return None
        parts = (str(part.get('text', '')).lstrip('﻿').strip() for part in content if part.get('type') == 'text')
        content = '\n'.join(part for part in parts if part and not part.startswith('<'))  # editor context parts
    if not isinstance(content, str) or entry.get('isMeta') or entry.get('isCompactSummary'):
        return None
    content = content.lstrip('﻿').strip()
    return content if content and not content.startswith(('<', '[Request interrupted')) else None


def repeat_key(text: str) -> str:
    return ' '.join(DIGITS.sub('#', text.lower()).split()[:REPEAT_WORDS])


def _skill_names(entry: dict) -> list[str]:
    """Skills this entry uses: Skill tool calls of an assistant entry, or the slash commands a user typed."""
    message = entry.get('message')
    content = message.get('content') if isinstance(message, dict) else None
    if entry.get('type') == 'user':
        text = content if isinstance(content, str) else ' '.join(
            str(part.get('text', '')) for part in content or [] if isinstance(part, dict)) if isinstance(content, list) else ''
        return [] if entry.get('isMeta') else SLASH_COMMAND.findall(text)
    return [part['input']['skill'] for part in content or [] if isinstance(part, dict) and part.get('type') == 'tool_use'
            and part.get('name') == 'Skill' and isinstance(part.get('input'), dict) and isinstance(part['input'].get('skill'), str)] \
        if isinstance(content, list) else []


def lookback_events(path: Path, since: datetime):
    """(time, kind, text) per skill use ('skill') or typed prompt ('prompt') since `since`; bad lines skipped."""
    with open(path, encoding='utf-8', errors='replace') as lines:
        for line in lines:
            if '"user"' not in line and '"Skill"' not in line:
                continue
            try:
                entry = json.loads(line)
                when = datetime.fromisoformat(entry['timestamp'].replace('Z', '+00:00'))
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if not isinstance(entry, dict) or when < since:
                continue
            for name in _skill_names(entry):
                yield when, 'skill', name
            text = _typed_text(entry) if entry.get('type') == 'user' else None
            if text is not None:
                yield when, 'prompt', text


def lookback(claude: Path, now: datetime, days: int) -> dict:
    """Skill use counts (retire candidates = installed, 0 uses) and prompts typed again and again; main transcripts only."""
    since = now - timedelta(days=days)
    uses: dict[str, list] = {}
    prompts = []
    root = claude / 'projects'
    for path in sorted(root.glob('*/*.jsonl')) if root.is_dir() else []:  # one level: skips <session>/subagents/
        try:
            if datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) < since:
                continue
            for when, kind, text in lookback_events(path, since):
                if kind == 'skill':
                    uses.setdefault(text, []).append(when)
                else:
                    prompts.append((when, path.parent.name, text))
        except OSError:
            continue
    installed = installed_skills(claude)
    last = {name: max(times).strftime('%Y-%m-%d') for name, times in uses.items()}
    skills = sorted(({'name': name, 'uses': len(uses.get(name, [])), 'last': last.get(name)} for name in installed),
                    key=lambda row: (-row['uses'], row['name']))
    groups: dict[str, list] = defaultdict(list)
    for when, project, text in sorted(prompts, key=lambda prompt: prompt[0]):
        groups[repeat_key(text)].append((when, project, text))
    repeats = []
    for key, items in groups.items():
        if len(key.split()) < 2 or key.strip(' .!?,;:') in IDLE_PROMPTS:
            continue
        spread = {when.strftime('%Y-%m-%d') for when, _, _ in items}
        if len(items) >= REPEAT_COUNT and len(spread) >= REPEAT_DAYS:
            repeats.append({'key': key, 'count': len(items), 'days': len(spread), 'projects': len({p for _, p, _ in items}),
                            'example': ' '.join(items[0][2].split())[:EXAMPLE_CHARS]})
    repeats.sort(key=lambda row: (-row['count'], row['key']))
    return {'skills': skills, 'unused': sorted(row['name'] for row in skills if not row['uses']),
            'not_installed': [{'name': name, 'uses': len(times)} for name, times in
                              sorted(uses.items(), key=lambda item: (-len(item[1]), item[0])) if name not in installed],
            'repeats': repeats[:REPEAT_TOP]}


def show_lookback(report: dict, days: int) -> str:
    lines = [f'SKILLS ({days} days)', 'SKILL | USES | LAST']
    lines += [f"{row['name']} | {row['uses']} | {row['last'] or 'never'}" for row in report['skills']]
    if report['not_installed']:
        lines.append('USED, NOT INSTALLED (built-in): ' + ', '.join(f"{row['name']} {row['uses']}" for row in report['not_installed']))
    lines.append(f"RETIRE CANDIDATES (0 uses in {days} days): {', '.join(report['unused']) or 'none'}")
    lines += ['REPEATS', 'COUNT | DAYS | PROJECTS | EXAMPLE']
    lines += [f"{row['count']} | {row['days']} | {row['projects']} | {row['example']}" for row in report['repeats']]
    return '\n'.join(lines)


def main(argv=None, env=None, now=None) -> int:
    env = os.environ if env is None else env
    now = now or datetime.now(timezone.utc)
    parser = argparse.ArgumentParser(description='Measure a setup for token waste. Reports only.')
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('report', 'due', 'mark', 'lookback'):
        command = sub.add_parser(name)
        if name != 'lookback':
            command.add_argument('--project', default='.')
        if name in ('report', 'lookback'):
            command.add_argument('--days', type=int, default=LOOKBACK_DAYS if name == 'lookback' else 7)
            command.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    claude = config_dir(env)
    if args.command == 'lookback':
        getattr(sys.stdout, 'reconfigure', lambda **_: None)(errors='replace')  # typed text: a cp1252 pipe must not crash
        report = lookback(claude, now, args.days)
        print(json.dumps(report, indent=1) if args.json else show_lookback(report, args.days))
        return 0
    project = Path(args.project).resolve()
    if args.command == 'due':
        print(due(project, claude, now)[1])
    elif args.command == 'mark':
        print(mark(project, claude, now))
    else:
        report = build(project, claude, env, now, args.days)
        print(json.dumps(report, indent=1) if args.json else show(report))
    return 0


if __name__ == '__main__':
    sys.exit(main())
