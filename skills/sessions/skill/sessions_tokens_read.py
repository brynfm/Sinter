"""tokens (j743): Claude Code transcript lines -> exact input token sums per bucket (local day, project, kind, model,
effort), split by content category and cache view, plus the wall time of shell test runs (j752 D8). Pure: reads one
transcript from a byte offset, resumable with ReadState; no store, no model calls. Definitions:
docs/2026-10-29-token-view-design.md, Data and Definitions. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import shlex
import struct
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

Key = tuple[str, str, str, str, str]  # (day YYYY-MM-DD local, project, kind, model, effort)

START_CHARS_PER_TOKEN = 3.0  # estimate: a first step's recorded content (instructions, listings, prompt) per token
IMAGE_PIXELS_PER_TOKEN = 750  # an image costs w*h/750 tokens (docs/2026-10-24-usage-scan/scan.py)
BUCKET_FLOOR = 1_000  # input histogram: index 0 = under this
BUCKET_RATIO = 1.12  # log-spaced; value = geometric middle -> error <= sqrt(1.12) - 1 = 5.8%
TOOL_IDS_KEPT = 64  # tool_use id -> name: results and Skill texts arrive within a few calls of their tool_use
# A shell command that runs tests (j752 D8), as docs/2026-10-29-test-strategy/measure.py decides it: TEST_COMMAND = its
# TEST_PATTERNS, matched per segment (command_segments) whose first word (TEST_FIRST_WORD) is not a non-running one
# (NOT_RUNNING_FIRST: grep, git, echo ...). The runner: only `testing.py run` without --plan (is_test_command).
TEST_COMMAND = re.compile('|'.join((
    r'\bpytest\b',
    r'\bcargo\s+(?:\S+\s+)*(?:test|nextest)\b',
    r'\bnpm\s+(?:run\s+)?test\b',
    r'\bnpx\s+(?:--?\S+\s+)*(?:vitest|jest)\b',
    r'\b(?:vitest|jest)\b',
    r'\bclaude\s+plugin\s+test\b',
    r'(?:^|[\\/\s"\'&.])(?:test|test-python|gates?|netcheck|run|perf|perf-survey|botmatch)\.ps1\b',
    r'(?:^|[\\/\s"\'&.])gate-(?!build\b)[\w-]+\.ps1\b',
    r'scripts[\\/]gates[\\/]\w+\.py')), re.I)
# measure.py's two test-script patterns ([\w.-]*test[\w.-]*\.ps1; python|node|bash|sh [-flags] *test*.py) backtrack
# cubically on a long word of "test"s: checked per [\w.-] run instead (_test_script), linear.
TEST_SHELL_SCRIPT = re.compile(r'\.(?:ps1|sh|cmd|bat)\b', re.I)
TEST_RUN_SCRIPT = re.compile(r'\.(?:py|js|mjs|cjs|sh)\b', re.I)
TEST_INTERPRETER = re.compile(r'\bpython|(?:^|\W)(?:py|node|bash|sh)$', re.I)
TEST_WORD_RUN = re.compile(r'[\w.-]+')
TEST_SEGMENT_CHARS = 4096  # text examined per segment: a long inline script is read no further
TEST_HEREDOC = re.compile(r'<<-?\s*([\'"]?)(\w+)\1')
TEST_FIRST_WORD = re.compile(r'^\s*(?:[&.]\s+)?["\']?([^\s"\']+)')  # past a `&` / `.` call operator and a quote
NOT_RUNNING_FIRST = frozenset({
    'grep', 'rg', 'cat', 'git', 'ls', 'echo', 'sed', 'head', 'tail', 'wc', 'find', 'awk', 'less', 'get-content',
    'select-string', 'get-childitem', 'write-host', 'write-output', 'test-path', 'dir', 'type', 'cd', 'set-location',
    'mkdir', 'cp', 'mv', 'rm', 'touch', 'stat', 'diff', 'gh', 'start-sleep', 'sleep', 'tee', 'sort', 'uniq', 'cut',
    'tr', 'ps', 'tasklist', 'taskkill'})
RUNNER = re.compile(r'\btesting\.py\b', re.I)  # the test runner: its other commands (status, check-map) run no test
RUNNER_RUN = re.compile(r'\btesting\.py\s+run\b(?!.*\s--plan\b)', re.I)
SHELL_TOOLS = frozenset({'Bash', 'PowerShell'})
LONG_TEST_SECONDS = 180  # a test run longer than this is `test_runs_long`
# Sent entries remembered by uuid, so a compaction's preserved segment (seen 7-35 entries) keeps its categories;
# past the bound its oldest entries are lost and fall to system and tools.
RECORD_KEPT = 120
# Job attribution (j71, docs/2026-11-12-tokens-per-job-spec.md items 1-5): each call counts for the job current at its
# line, set by the transcript's own sessions.py job events, taking effect from the call after the event's result.
JOB_VERSION = 1  # raise when job attribution changes: a stored read below it gets a job-only pass (sessions_tokens)
JOB_EVENT_IDS_KEPT = 256  # tool_use ids whose events took effect: a copy of one takes none
THINKING_CHARS_PER_TOKEN = 4  # thinking text of a call no entry of which carries thinking_tokens: an estimate
JOB_TOOL_PREFIXES = ('tool:', 'mcp:')  # categories that are a job's tool tokens
SESSIONS_TOOLS = frozenset({'mcp__coordinator__sessions'})  # its input: {"args": [...]}, sessions.py's arguments
AGENT_TOOLS = frozenset({'Agent', 'Task'})
# A shell text's commands: words cut at `;` `&` `|` or a line end outside quotes (`&` of a redirection `2>&1`, `&>`
# none); a `#` starting a word comments out its line. A line continued (Bash: `\` at its end, PowerShell: a backtick)
# is one line. Escape: Bash `\`, PowerShell backtick; in double quotes only before `"` or itself.
SHELL_SEPARATORS = frozenset(';&|\n')
SHELL_BREAKS = frozenset(' \t\r()<>')  # end a word, not a command
CONTINUATION = {'Bash': re.compile(r'\\\r?\n'), 'PowerShell': re.compile(r'`\r?\n')}
SHELL_ESCAPE = {'Bash': '\\', 'PowerShell': '`'}
SESSIONS_SCRIPT = re.compile(r'(^|.*[\\/])sessions\.py$')  # the script's word: a test_sessions.py is another file
INTERPRETER = re.compile(r'(.*[\\/])?(python3?(\.\d+)?|py)(\.exe)?', re.I)  # `python`, `python3`, `py`, a path to one
INTERPRETER_VALUE_OPTIONS = frozenset({'-X', '-W', '--check-hash-based-pycs'})  # the next word is the option's
INTERPRETER_NO_SCRIPT = frozenset({'-c', '-m'})  # code or a module runs, no script
ASSIGNMENT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*=')  # Bash `NAME=value` before a command
JOB_WORD = re.compile(r'j(\d+)')  # a whole word: a plan label (`j90B`) is no job
PROMOTED = re.compile(r'^Closed j(\d+)\b.*\bCurrent: j(\d+)\.[ \t\r]*$', re.M)  # a close's answer: the job made current
CLOSE_VERBS = frozenset({'done', 'drop', 'dropped'})  # sessions_base JOB_ACTIONS, `dropped` harmless
CURRENT_VERBS = frozenset({'current', 'reopen'})  # reopen makes the job current
GO_ANSWER = re.compile(r'\s*Go\b')  # go's answer when it clears the entry; else (Stop ...) the job stays
EXIT_LINE = re.compile(r'\(exit (\d+)\)\s*$')  # the coordinator tool's last line for a refused command (never is_error)
JOB_ID = re.compile(r'\bj(\d+)\b')
# An agent brief's `Job: jN` line: any case, the j optional, indented. One rule with the coordinator mod's JOB_LINE
# (mods/coordinator/hooks/agents.ts): a line either reads as a Job line, the other does too.
BRIEF_JOB = re.compile(r'^\s*Job:\s*j?(\d+)\b', re.M | re.I)
WORKTREE = re.compile(r'(^|/)\.(?:claude/)?worktrees/[^/]+/')  # `.claude/worktrees/<x>/`, `.worktrees/<x>/`
WINDOWS_PATH = re.compile(r'^[A-Za-z]:')
GIT_BASH_DRIVE = re.compile(r'^/([A-Za-z])/')

SYSTEM = 'system and tools'
OUTPUT_KEPT = 'output kept'
THINKING_DROPPED = 'thinking dropped'
MODEL_CHANGE = 'model change'
UNEXPLAINED = 'unexplained'
IMAGE = 'image'
MALFORMED = 'malformed line'

# Entry types never sent to the model (spec Data).
NOT_SENT_TYPES = frozenset({
    'api-request', 'api-request-blob', 'api-request-shape', 'custom-title', 'ai-title', 'agent-name',
    'queue-operation', 'atis-latch', 'last-prompt', 'mode', 'frame-link', 'file-history-snapshot',
    'file-history-delta', 'cost-state', 'artifact-autoreact-ledger',
    # Local records: no message, no uuid (field names of real lines, 2026-10-29).
    'dev-mods', 'bridge-session', 'history-suppression', 'worktree-state', 'relocated', 'artifact-comment-monitor',
    'tools-used', 'fork-context-ref'})
# `system` entries: local records, except local_command output (found in request blobs); compact_boundary starts a
# segment. Another subtype: tallied in skipped.
SYSTEM_NOT_SENT = frozenset({'stop_hook_summary', 'informational', 'api_error', 'model_refusal_fallback',
                             'model_refusal_no_fallback'})
# Attachments never sent: none carries `rendered` text (sent ones do; sample of 600 transcripts, 2026-10-29).
NOT_SENT_ATTACHMENTS = frozenset({
    'prompt_snapshot', 'deferred_tools_record', 'credential_org', 'command_permissions', 'batching_reminder_sent',
    'budget_usd', 'session_cron_carry'})
# Sent only when the entry carries `rendered` (the rule above, per entry): none -> not sent, not skipped.
RENDERED_ONLY_ATTACHMENTS = frozenset({'plan_mode_exit'})
# Announce thinking removed from the context: a negative step after one is `thinking dropped`.
DROP_ATTACHMENTS = frozenset({'thinking_drop', 'thinking_stripped'})
ATTACHMENT_CATEGORY = {
    'instructions': 'instructions', 'nested_memory': 'instructions',
    'skill_listing': 'listings', 'agent_listing_delta': 'listings', 'deferred_tools_delta': 'listings',
    'mcp_instructions_delta': 'listings',
    'session_context': 'harness', 'environment': 'harness', 'model': 'harness', 'date_change': 'harness',
    'total_tokens_reminder': 'harness', 'file': 'harness', 'edited_text_file': 'harness',
    'compact_file_reference': 'harness',
    # Sent (carry `rendered` text), not in the spec's first list: its "other sent attachments".
    'date': 'harness', 'silent_turn_reminder': 'harness', 'read_truncation_notice': 'harness',
    'task_status': 'harness', 'task_reminder': 'harness', 'skill_mention': 'harness', 'invoked_skills': 'harness',
    'auto_mode': 'harness', 'remote_session_change': 'harness', 'auto_mode_exit': 'harness',
    'workflow_size_guideline_change': 'harness', 'todo_reminder': 'harness', 'plan_mode_exit': 'harness',
    'queued_command': 'messages'}  # other sessions' messages, agent hand-backs
# An attachment without `rendered` (older transcripts): its content fields, never its whole JSON (review I5).
CONTENT_FIELDS = ('content', 'files', 'text', 'banner', 'addedLines', 'addedBlocks', 'context', 'prompt', 'skills',
                  'snippet')
BINARY_FIELDS = frozenset({'source', 'data', 'base64'})  # image payloads inside a content field: not text
_TYPE_PREFIX = re.compile(rb'\{"type": ?"([A-Za-z0-9_-]+)"')  # not-sent lines skipped unparsed (api-request-blob)


@dataclass
class Source:
    """What the transcript's location and agent meta say: Task 2 builds it."""
    project: str  # the folder key: the project when no entry carries a cwd
    kind: str  # `main` | `agent:<type>`
    meta_model: str
    meta_effort: str
    warm_minutes: int  # cache TTL assumed until a call's usage names one (sessions_base WARM_MINUTES)
    tool_use_id: str = ''  # an agent's meta toolUseId: the parent's Agent call that started it
    description: str = ''  # an agent's meta description
    depth: int = 0  # an agent's meta spawnDepth


@dataclass
class Totals:
    calls: int = 0
    uncached: int = 0
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0
    compactions: int = 0
    compaction_pre: int = 0  # compact_boundary preTokens: an estimate, never inside input or categories
    # Shell test runs started by this bucket's calls (TEST_COMMAND): wall seconds tool_use -> tool_result, which
    # include lock waits and permission prompts. Background runs are counted apart, untimed.
    test_runs: int = 0
    test_wait_seconds: int = 0
    test_runs_long: int = 0  # over LONG_TEST_SECONDS
    test_background: int = 0
    categories: dict[str, int] = field(default_factory=dict)  # sums to input exactly
    cache: dict[str, int] = field(default_factory=dict)  # read, uncached, new, rewrite cold / after drop / other
    input_buckets: dict[int, int] = field(default_factory=dict)  # bucket_of(call input) -> calls

    @property
    def input(self) -> int:
        return self.uncached + self.cache_write + self.cache_read

    def add(self, other: Totals) -> None:
        for name in ('calls', 'uncached', 'cache_write', 'cache_read', 'output', 'compactions', 'compaction_pre',
                     'test_runs', 'test_wait_seconds', 'test_runs_long', 'test_background'):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        _merge(self.categories, other.categories)
        _merge(self.cache, other.cache)
        _merge(self.input_buckets, other.input_buckets)


@dataclass
class AgentStats:
    """One agent transcript's share of one read: Task 2 adds reads together."""
    first_input: int | None  # the agent's first call's input, when this read holds that call
    total_input: int
    output: int
    calls: int
    day: str  # the first call's, as are project, model and effort
    project: str
    kind: str
    model: str
    effort: str


@dataclass
class ReadState:
    """The open state between reads (spec Stored); ReadState() = a transcript not started."""
    project: str = ''  # fixed by the first entry with a cwd, else at the first call from Source.project
    last_time: float | None = None  # epoch seconds of the previous entry: an entry without a timestamp takes it
    running: dict[str, int] = field(default_factory=dict)  # the segment's input per category (sums to last_in)
    last_in: int = 0  # the previous call's input in this segment
    first_step: bool = True  # the next call starts the transcript or a segment
    pending: dict[str, int] = field(default_factory=dict)  # chars per category sent since the previous call
    pending_images: int = 0  # image tokens sent since the previous call
    dropped: bool = False  # a thinking_drop attachment since the previous call
    tools: dict[str, str] = field(default_factory=dict)  # recent tool_use id -> tool name
    # Test runs awaiting their result: tool_use id -> [epoch seconds, the call's Key]; the last TOOL_IDS_KEPT.
    test_starts: dict[str, list] = field(default_factory=dict)
    schemas: dict[str, int] = field(default_factory=dict)  # deferred tool name -> schema chars (deferred_tools_record)
    record: list = field(default_factory=list)  # [uuid] or [uuid, {category: chars}, image tokens]: recent sent
    last_id: str = ''  # the last call's message.id (else requestId, else input fields): later entries raise output
    output_so_far: int = 0
    last_key: list[str] = field(default_factory=list)  # the last call's Key
    last_call_time: float | None = None  # the last call's first entry, epoch seconds
    last_ttl: int | None = None  # minutes the cache was last bought for (5 or 60)
    calls: int = 0  # calls counted in this transcript
    first_call: list[str] = field(default_factory=list)  # day, project, model, effort of the first call
    seen: str = ''  # base64 of every entry's uuid_mark (8 bytes each), in read order: a uuid again = a copy
    # Job attribution (j71): JOB_STATE_FIELDS, which a job-only pass hands to a stored read (with_job_state).
    job: str = ''  # the job current now, `j<N>`; '' = none, where a transcript starts
    job_pending: dict[str, list] = field(default_factory=dict)  # tool_use id -> its [event, job]s, until its result
    job_applied: list[str] = field(default_factory=list)  # tool_use ids whose events took effect (JOB_EVENT_IDS_KEPT)
    last_job: str = ''  # the open call's job: its later entries add there
    thinking_so_far: int = 0  # the open call's thinking_tokens: the most any of its entries carried
    thinking_exact: bool = False  # an entry of the open call carried thinking_tokens
    thinking_chars: int = 0  # the open call's thinking text, while none of its entries carried thinking_tokens
    segment: int = 0  # compact_boundary lines read so far: a read's segment
    brief_seen: bool = False  # an agent's first user entry, its brief, read
    brief_job: str = ''  # that brief's `Job: j<N>` line
    job_version: int = 0  # JOB_VERSION once the job figures cover the transcript from its first line
    windows_cwd: bool = False  # an entry's cwd is a Windows path: a Read's Git Bash `/c/` is drive c (read_key)

    def to_json(self) -> dict:
        return json.loads(json.dumps(self.__dict__))

    @classmethod
    def from_json(cls, data: dict) -> ReadState:
        state = cls()
        for name in state.__dict__:
            if name in data:
                setattr(state, name, data[name])
        return state


JOB_STATE_FIELDS = ('job', 'job_pending', 'job_applied', 'last_job', 'thinking_so_far', 'thinking_exact',
                    'thinking_chars', 'segment', 'brief_seen', 'brief_job', 'job_version', 'windows_cwd')
JOB_COUNTS = ('calls', 'uncached', 'cache_write', 'cache_read', 'output', 'thinking', 'thinking_estimated', 'reads')


@dataclass
class JobTotals:
    """One transcript's calls for one job on one day (spec item 4); output includes thinking."""
    calls: int = 0
    uncached: int = 0
    cache_write: int = 0
    cache_read: int = 0
    output: int = 0
    thinking: int = 0  # usage.output_tokens_details.thinking_tokens
    thinking_estimated: int = 0  # thinking text / THINKING_CHARS_PER_TOKEN: calls none of whose entries carry the figure
    reads: int = 0  # Read calls
    first_at: float | None = None  # epoch seconds of the first and the last call
    last_at: float | None = None
    tools: dict[str, int] = field(default_factory=dict)  # JOB_TOOL_PREFIXES categories' input, as in `categories`

    def add(self, other: JobTotals) -> None:
        for name in JOB_COUNTS:
            setattr(self, name, getattr(self, name) + getattr(other, name))
        firsts = [value for value in (self.first_at, other.first_at) if value is not None]
        lasts = [value for value in (self.last_at, other.last_at) if value is not None]
        self.first_at, self.last_at = (min(firsts) if firsts else None), (max(lasts) if lasts else None)
        _merge(self.tools, other.tools)


@dataclass
class AgentLink:
    """An agent transcript's link to the Agent call that started it (spec item 3): resolved at report time."""
    tool_use_id: str  # meta toolUseId: the parent's Agent call
    brief_job: str  # its brief's `Job: j<N>` line, else the one job id its meta description names; '' = neither
    depth: int  # meta spawnDepth


@dataclass
class Contribution:
    buckets: dict[Key, Totals] = field(default_factory=dict)
    agent: AgentStats | None = None
    skipped: dict[str, int] = field(default_factory=dict)  # kind -> lines: new kinds, malformed lines
    jobs: dict[tuple[str, str], JobTotals] = field(default_factory=dict)  # (job, day) -> its calls
    reads: dict[tuple[str, int, str, str], int] = field(default_factory=dict)  # (job, segment, read_key, range) -> n
    agent_calls: dict[str, str] = field(default_factory=dict)  # Agent tool_use id -> the job current at that call
    link: AgentLink | None = None  # an agent transcript's, once its job figures cover it from the start

    def add_jobs(self, other: Contribution) -> None:
        """Add another read's job parts (a job-only pass, a later read of the same transcript)."""
        for key, totals in other.jobs.items():
            self.jobs.setdefault(key, JobTotals()).add(totals)
        _merge(self.reads, other.reads)
        self.agent_calls.update(other.agent_calls)
        self.link = other.link or self.link

    def drop_jobs(self) -> None:
        """A read whose job figures do not cover its transcript from the start: no job rows (spec item 5)."""
        self.jobs, self.reads, self.agent_calls, self.link = {}, {}, {}, None


def with_job_state(state: ReadState, job_state: ReadState) -> ReadState:
    """`state` with `job_state`'s JOB_STATE_FIELDS: a job-only pass over a stored read's lines joined to that read, to
    resume both at once (spec item 5). The two read the same lines, so their open call is the same."""
    data = state.to_json()
    data.update({name: value for name, value in job_state.to_json().items() if name in JOB_STATE_FIELDS})
    return ReadState.from_json(data)


def job_events(name: str, arguments: dict) -> list[tuple[str, str]]:
    """A tool call's job events in order (spec item 1): ('go' | 'current' | 'clear', 'j<N>'); ('clear', '') = close
    the current job. Read from the sessions tool's args, or each `sessions.py ...` command of a shell text."""
    if name in SESSIONS_TOOLS:
        args = arguments.get('args')
        commands = [[str(arg) for arg in args] if isinstance(args, list) else _words(_str(args))]
    elif name in SHELL_TOOLS:
        commands = _shell_commands(name, _str(arguments.get('command')))
    else:
        return []
    return [event for words in commands for event in _command_events(words)]


def _words(text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError:  # an unclosed quote: the plain words
        return text.split()


def _shell_commands(shell: str, text: str) -> list[list[str]]:
    """Each sessions.py command's arguments in a shell text, in order (_script_arguments): a command naming the
    script elsewhere (echo, grep, a commit message) runs none."""
    commands: list[list[str]] = []
    command: list[str] = []
    for word in _shell_words(shell, text) + [None]:
        if word is not None:
            command.append(word)
            continue
        arguments = _script_arguments(command)
        if arguments is not None:
            commands.append(arguments)
        command = []
    return commands


def _shell_words(shell: str, text: str) -> list[str | None]:
    """A shell text's words in order, None where a command ends (SHELL_SEPARATORS outside quotes; a quoted `"|"` is a
    word). An unclosed quote (a heredoc's or here-string's apostrophe the shell never reads as one): the words up to
    the last command end before it."""
    text, escape = CONTINUATION[shell].sub(' ', text), SHELL_ESCAPE[shell]
    words: list[str | None] = []
    word: list[str] = []
    started, quote, index = False, '', 0  # started: a word begun (`""` is one)
    while index < len(text):
        char, following = text[index], text[index + 1:index + 2]
        if quote:
            if char == quote:
                quote = ''
            elif char == escape and quote == '"' and following in ('"', escape):
                word.append(following)
                index += 1
            else:
                word.append(char)
        elif char == escape and following:
            word.append(following)
            started, index = True, index + 1
        elif char in '\'"':
            quote, started = char, True
        elif char == '#' and not started:
            end = text.find('\n', index)
            index = len(text) if end < 0 else end
            continue
        elif char in SHELL_BREAKS or char in SHELL_SEPARATORS:
            if started:
                words.append(''.join(word))
                word, started = [], False
            redirection = char == '&' and ((index > 0 and text[index - 1] in '<>') or following == '>')
            if char in SHELL_SEPARATORS and not redirection:
                words.append(None)
        else:
            word.append(char)
            started = True
        index += 1
    if quote:
        while words and words[-1] is not None:
            words.pop()
        return words
    return words + ([''.join(word)] if started else [])


def _script_arguments(command: list[str]) -> list[str] | None:
    """A command's sessions.py arguments when it runs the script: its first word (past Bash `NAME=value` words) the
    script, or an interpreter whose first word past its options is; else None."""
    index = 0
    while index < len(command) and ASSIGNMENT.match(command[index]):
        index += 1
    if index < len(command) and INTERPRETER.fullmatch(command[index]):
        index += 1
        while index < len(command) and command[index].startswith('-'):
            if command[index] in INTERPRETER_NO_SCRIPT:
                return None
            index += 2 if command[index] in INTERPRETER_VALUE_OPTIONS else 1
    if index < len(command) and SESSIONS_SCRIPT.match(command[index]):
        return command[index + 1:]
    return None


def _job_word(word: str) -> str:
    found = JOB_WORD.fullmatch(word)
    return 'j' + str(int(found.group(1))) if found else ''  # `j07` = j7: the CLI reads the number (JOB_HANDLE)


def _command_events(words: list[str]) -> list[tuple[str, str]]:
    """One sessions.py command's job events: go --entry jN; job [jN] done|drop|current|reopen; job [jM] --merge jN
    (jN current); backlog done jN; status ... --job-done [jN]. A bare close is the current job's."""
    words = [part for word in words for part in (word.split('=', 1) if word.startswith('--') else [word])]
    command, rest = (words[0], words[1:]) if words else ('', [])
    following = dict(zip(rest, rest[1:] + ['']))  # an option -> the word after it
    if command == 'go' and _job_word(following.get('--entry', '')):
        return [('go', _job_word(following['--entry']))]
    if command == 'job' and _job_word(following.get('--merge', '')):  # sessions_work run_job: the target is current
        return [('current', _job_word(following['--merge']))]
    if command == 'job' and rest:
        named = _job_word(rest[0])
        verb = (rest[1:] if named else rest)[:1]
        if verb and verb[0] in CLOSE_VERBS:
            return [('clear', named)]
        if verb and verb[0] in CURRENT_VERBS and named:
            return [('current', named)]
    if command == 'backlog' and rest[:1] == ['done'] and _job_word(following.get('done', '')):
        return [('clear', _job_word(following['done']))]
    if command == 'status' and '--job-done' in rest:
        return [('clear', _job_word(following['--job-done']))]
    return []


def _promoted(answer: str, job: str) -> str:
    """The job current after closing the current one: the one a close's answer names (`Closed jN ... Current: jM.`,
    sessions_work run_job, sessions_handover), for job `job` ('' = any close); else none."""
    for found in PROMOTED.finditer(answer):
        if not job or _job_word('j' + found.group(1)) == job:
            return _job_word('j' + found.group(2))
    return ''


def description_job(text: str) -> str:
    """The job an agent's meta description names, when it names exactly one."""
    ids = {str(int(number)) for number in JOB_ID.findall(text)}  # `j07` = j7
    return 'j' + ids.pop() if len(ids) == 1 else ''


def read_key(file_path: str, windows_cwd: bool = False) -> str:
    """A Read's file as job_reads keys it (spec item 4): `/` separators; lower case for a Windows path (drive letter or
    backslash); a worktree's `.claude/worktrees/<x>/` or `.worktrees/<x>/` taken out, so its file and the main tree's
    are one. `windows_cwd` (the transcript's cwd is a Windows path): Git Bash `/c/...` = `c:/...`; else `/c/` is a
    folder (POSIX, WSL `/mnt/c/` untouched)."""
    key = file_path.replace('\\', '/')
    if windows_cwd:
        key = GIT_BASH_DRIVE.sub(r'\1:/', key)
    if WINDOWS_PATH.match(key) or '\\' in file_path:
        key = key.lower()
    return WORKTREE.sub(r'\1', key)


def read_range(arguments: dict) -> str:
    """A Read's `offset:limit`; '' = the whole file."""
    offset, limit = arguments.get('offset'), arguments.get('limit')
    if offset is None and limit is None:
        return ''
    return f"{'' if offset is None else offset}:{'' if limit is None else limit}"


def _merge(mine: dict, theirs: dict) -> None:
    for key, value in theirs.items():
        mine[key] = mine.get(key, 0) + value


def bucket_of(tokens: int) -> int:
    if tokens < BUCKET_FLOOR:
        return 0
    return 1 + int(math.log(tokens / BUCKET_FLOOR) / math.log(BUCKET_RATIO))


def bucket_value(index: int) -> int:
    if index <= 0:
        return BUCKET_FLOOR // 2
    return round(BUCKET_FLOOR * BUCKET_RATIO ** (index - 0.5))


def command_segments(command: str) -> list[str]:
    """The command split at `&&`, `||`, `;`, `|` and line ends (measure.py's SPLIT_RE) outside quotes; a heredoc's
    body (the lines after `<<EOF` up to its terminator line) is no segment. Escapes are not read. Linear."""
    segments: list[str] = []
    current: list[str] = []
    quote, index = '', 0
    heredocs: list[str] = []  # terminators of heredocs opened on this line
    while index < len(command):
        char = command[index]
        if quote:
            quote = '' if char == quote else quote
        elif char == '\n':
            segments.append(''.join(current))
            current = []
            index += 1
            for terminator in heredocs:  # skip each body, in order, through its terminator line
                while index < len(command):
                    end = command.find('\n', index)
                    end = len(command) if end < 0 else end
                    line, index = command[index:end], end + 1
                    if line.strip() == terminator:
                        break
            heredocs = []
            continue
        elif char in '"\'':
            quote = char
        elif char == '<' and (heredoc := TEST_HEREDOC.match(command, index)):
            heredocs.append(heredoc.group(2))
            current.append(heredoc.group(0))
            index = heredoc.end()
            continue
        elif char in '&;|' and (char != '&' or command.startswith('&&', index)):
            segments.append(''.join(current))
            current = []
            index += 2 if command.startswith(('&&', '||'), index) else 1
            continue
        current.append(char)
        index += 1
    segments.append(''.join(current))
    return [segment.strip() for segment in segments if segment.strip()]


def _names_test(token: str, extension: re.Pattern[str]) -> bool:
    """A [\\w.-] run of the token holds `test`, then the extension: measure.py's `[\\w.-]*test[\\w.-]*\\.ext\\b`."""
    for run in TEST_WORD_RUN.findall(token):
        at = run.lower().find('test')
        if at >= 0 and extension.search(run, at + 4):
            return True
    return False


def _test_script(segment: str) -> bool:
    """A test-named shell script (.ps1 .sh .cmd .bat), or an interpreter (python node bash sh) whose first argument
    after its flags is a test-named script (.py .js .mjs .cjs .sh)."""
    words = segment.split()
    for index, word in enumerate(words):
        if _names_test(word, TEST_SHELL_SCRIPT):
            return True
        if TEST_INTERPRETER.search(word):
            after = index + 1
            while after < len(words) and len(words[after]) > 1 and words[after].startswith('-'):
                after += 1
            if after < len(words) and _names_test(words[after], TEST_RUN_SCRIPT):
                return True
    return False


def is_test_command(command: str) -> bool:
    """A segment of the command runs tests: its first word (path dropped) not a non-running one, and it matches
    TEST_COMMAND or _test_script, read to TEST_SEGMENT_CHARS; a segment naming the runner counts only as
    `testing.py run` without --plan."""
    for whole in command_segments(command):
        segment = whole[:TEST_SEGMENT_CHARS]
        first = TEST_FIRST_WORD.match(segment)
        word = (first.group(1) if first else '').lower().replace('\\', '/').rsplit('/', 1)[-1]
        if word in NOT_RUNNING_FIRST:
            continue
        if RUNNER.search(segment):
            if RUNNER_RUN.search(segment):
                return True
        elif TEST_COMMAND.search(segment) or _test_script(segment):
            return True
    return False


def normalise_model(model: str) -> str:
    """`claude-opus-5-5[1m]` -> `claude-opus-5-5`: meta and cost-state add the context suffix, message.model not."""
    return re.sub(r'\[[^\]]*\]$', '', model.strip())


def model_family(model: str) -> str:
    """`claude-opus-5-5` -> `opus`, `claude-3-5-sonnet-20241022` -> `sonnet`: the first word of letters after
    `claude-`; none -> the id. A shrink is `model change` only across families (spec Definitions)."""
    words = re.findall(r'[a-z]+', model.casefold().removeprefix('claude-'))
    return words[0] if words else model


def project_of(cwd: str, key: str) -> str:
    """The project an entry's cwd is in. Under the system temp dir -> `temporary`. Else the cwd's prefix (ending at a
    folder boundary) whose encoding (`:` `\\` `/` -> `-`, any case) is the transcript's folder key names it, by its
    last folder: an agent inherits its parent's `cd` into a subfolder (final review I2). The encoding keeps length,
    so only the prefix as long as the key can match. None: an agent worktree (`<project>/.claude/worktrees/<name>`)
    -> its project, else the cwd's last folder; no folder -> the key."""
    normal = os.path.normcase(os.path.normpath(cwd))
    for temp in {tempfile.gettempdir(), os.path.realpath(tempfile.gettempdir())}:
        root = os.path.normcase(os.path.normpath(temp))
        if normal == root or normal.startswith(root.rstrip(os.sep) + os.sep):
            return 'temporary'
    prefix = cwd[:len(key)]
    if (key and cwd[len(key):len(key) + 1] in ('', '\\', '/')
            and re.sub(r'[:\\/]', '-', prefix).casefold() == key.casefold()):
        named = [part for part in re.split(r'[\\/]+', prefix) if part]
        if named:
            return named[-1]
    parts = [part for part in re.split(r'[\\/]+', cwd) if part]
    for index in range(len(parts) - 1):
        if parts[index] == '.claude' and parts[index + 1] == 'worktrees' and index > 0:
            return parts[index - 1]
    return parts[-1] if parts else key


def dims(b64: str, media: str) -> tuple[int | None, int | None]:
    """Width and height from a base64 PNG or JPEG header (docs/2026-10-24-usage-scan/scan.py)."""
    try:
        if 'png' in media:
            raw = base64.b64decode(b64[:64])
            width, height = struct.unpack('>II', raw[16:24])
            return width, height
        if 'jpeg' in media or 'jpg' in media:
            raw = base64.b64decode(b64[:200000][: len(b64[:200000]) // 4 * 4])
            i = 2
            while i < len(raw) - 9:
                if raw[i] != 0xFF:
                    i += 1
                    continue
                marker = raw[i + 1]
                if marker in (0xC0, 0xC1, 0xC2):
                    h, w = struct.unpack('>HH', raw[i + 5:i + 9])
                    return w, h
                i += 2 + struct.unpack('>H', raw[i + 2:i + 4])[0]
    except Exception:
        pass
    return None, None


def image_tokens(part: dict) -> int:
    """w*h/750; dimensions unreadable -> decoded kilobytes, as scan.py did."""
    source = _dict(part.get('source'))
    data, media = _str(source.get('data')), _str(source.get('media_type'))
    width, height = dims(data, media)
    if width and height:
        return int(width * height / IMAGE_PIXELS_PER_TOKEN)
    return int(len(data) * 3 / 4 / 1000)


def text_chars(value: object) -> int:
    """Characters of a content field: strings through lists; a dict counts its own content fields when it has any
    (`files[].content`; nested_memory's `content.content`, not `rawContent`; file's `content.file.content`), else
    every string in it (session_context's `context`) except image payloads."""
    if isinstance(value, str):
        return len(value)
    if isinstance(value, list):
        return sum(text_chars(item) for item in value)
    if isinstance(value, dict):
        keys = [key for key in CONTENT_FIELDS + ('file',) if key in value]
        if keys:
            return sum(text_chars(value[key]) for key in keys)
        return sum(text_chars(item) for key, item in value.items() if key not in BINARY_FIELDS)
    return 0


def uuid_mark(uuid: str) -> bytes:
    """64-bit hash of an entry's uuid: a collision needs ~4e9 entries. Stored packed, base64 (ReadState.seen): ~11
    bytes a mark, against 20 as a JSON list of hex strings (ledger #3: 39.9 MB over the store, 2026-10-29)."""
    return hashlib.blake2b(uuid.encode('utf-8'), digest_size=8).digest()


def apportion(total: int, weights: dict[str, int]) -> dict[str, int]:
    """Split total by integer weights, largest remainder: the parts sum to total exactly."""
    whole = sum(weights.values())
    parts = {key: total * weight // whole for key, weight in weights.items()}
    order = sorted(weights, key=lambda key: (-(total * weights[key] % whole), key))
    for key in order[:total - sum(parts.values())]:
        parts[key] += 1
    return {key: value for key, value in parts.items() if value}


def tool_category(name: str) -> str:
    if name.startswith('mcp__'):
        return 'mcp:' + name.split('__')[1]
    return 'tool:' + name


def _compact_json(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(',', ':')))


def _epoch(text: object) -> float | None:
    """Epoch seconds of an ISO timestamp; None when absent, unreadable or outside 1970-2242 (fromtimestamp's
    range on Windows)."""
    if not isinstance(text, str) or not text:
        return None
    try:  # Python 3.10's fromisoformat reads no `Z`
        moment = datetime.fromisoformat(text[:-1] + '+00:00' if text.endswith('Z') else text).timestamp()
    except (ValueError, OverflowError, OSError):
        return None
    return moment if 0 < moment < 2 ** 33 else None


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _str(value: object) -> str:
    return value if isinstance(value, str) else ''


class _Reader:
    def __init__(self, path: Path, state: ReadState, source: Source):
        self.path = path
        self.state = state
        self.source = source
        self.contribution = Contribution()
        self.entry_chars: dict[str, int] = {}  # what the current entry sent, for the record
        self.entry_images = 0
        self.marks = bytearray(base64.b64decode(state.seen))  # packed into state.seen when the read ends
        self.seen = {bytes(self.marks[index:index + 8]) for index in range(0, len(self.marks), 8)}

    def line(self, raw: bytes) -> None:
        if not raw.strip():
            return
        prefix = _TYPE_PREFIX.match(raw)
        if prefix and prefix.group(1).decode('ascii') in NOT_SENT_TYPES:
            return
        try:
            entry = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, ValueError):
            entry = None
        if not isinstance(entry, dict):
            self._skip(MALFORMED)
            return
        uuid = entry.get('uuid')
        if isinstance(uuid, str) and uuid:
            mark = uuid_mark(uuid)
            if mark in self.seen:
                return  # a resume or /compact re-wrote the chain: counted when first read (spec Data)
            self.seen.add(mark)
            self.marks += mark
        when = _epoch(entry.get('timestamp'))
        if when is None:  # the previous entry's; the file's first entries: its mtime
            if self.state.last_time is None:
                self.state.last_time = self.path.stat().st_mtime
            when = self.state.last_time
        self.state.last_time = when
        cwd = entry.get('cwd')
        if not self.state.project and isinstance(cwd, str) and cwd:
            self.state.project = project_of(cwd, self.source.project)
        if not self.state.windows_cwd and isinstance(cwd, str):  # a transcript's cwd: one system throughout
            self.state.windows_cwd = bool(WINDOWS_PATH.match(cwd))
        self.entry_chars, self.entry_images = {}, 0
        kind = entry.get('type')
        if kind == 'assistant':
            self._assistant(entry, when)
        elif kind == 'user':
            self._user(entry, when)
        elif kind == 'attachment':
            self._attachment(entry)
        elif kind == 'system':
            self._system(entry, when)
            return
        else:
            if kind not in NOT_SENT_TYPES:
                self._skip(str(kind))
            return
        self._remember(entry)

    def _remember(self, entry: dict) -> None:
        uuid = entry.get('uuid')
        if not isinstance(uuid, str) or not uuid:
            return
        record = self.state.record
        record.append([uuid, self.entry_chars, self.entry_images] if self.entry_chars or self.entry_images
                      else [uuid])
        if len(record) > RECORD_KEPT:
            del record[:len(record) - RECORD_KEPT]

    def _skip(self, kind: str) -> None:
        self.contribution.skipped[kind] = self.contribution.skipped.get(kind, 0) + 1

    def _add(self, category: str, chars: int) -> None:
        if chars > 0:
            self.state.pending[category] = self.state.pending.get(category, 0) + chars
            self.entry_chars[category] = self.entry_chars.get(category, 0) + chars

    def _add_image(self, tokens: int) -> None:
        self.state.pending_images += tokens
        self.entry_images += tokens

    def _project(self) -> str:
        if not self.state.project:
            self.state.project = self.source.project
        return self.state.project

    def _bucket(self, key: Key) -> Totals:
        return self.contribution.buckets.setdefault(key, Totals())

    # -- job attribution (j71)

    def _job_totals(self, job: str, day: str) -> JobTotals:
        return self.contribution.jobs.setdefault((job, day), JobTotals())

    def _job_call(self, day: str, when: float, numbers: tuple[int, int, int, int]) -> None:
        """A new call, counted for the job current at its line, as the buckets count it."""
        state = self.state
        state.last_job = state.job
        state.thinking_so_far, state.thinking_exact, state.thinking_chars = 0, False, 0
        totals = self._job_totals(state.job, day)
        totals.calls += 1
        totals.uncached += numbers[0]
        totals.cache_write += numbers[1]
        totals.cache_read += numbers[2]
        totals.output += numbers[3]
        totals.first_at = when if totals.first_at is None else min(totals.first_at, when)
        totals.last_at = when if totals.last_at is None else max(totals.last_at, when)
        for category, tokens in state.running.items():
            if tokens and category.startswith(JOB_TOOL_PREFIXES):
                totals.tools[category] = totals.tools.get(category, 0) + tokens

    def _thinking(self, message: dict, usage: dict) -> None:
        """The open call's thinking (spec item 2): thinking_tokens, the most any of its entries carries. While none
        carries it, its thinking text at THINKING_CHARS_PER_TOKEN, counted apart; taken back once one does."""
        state = self.state
        if len(state.last_key) != 5:
            return
        totals = self._job_totals(state.last_job, state.last_key[0])
        details = _dict(usage.get('output_tokens_details'))
        if 'thinking_tokens' in details:
            if not state.thinking_exact:
                totals.thinking_estimated -= state.thinking_chars // THINKING_CHARS_PER_TOKEN
                state.thinking_exact, state.thinking_chars = True, 0
            extra = max(0, _int(details.get('thinking_tokens')) - state.thinking_so_far)
            totals.thinking += extra
            state.thinking_so_far += extra
        elif not state.thinking_exact:
            content = message.get('content')
            chars = sum(len(_str(part.get('thinking'))) for part in (content if isinstance(content, list) else [])
                        if isinstance(part, dict) and part.get('type') == 'thinking')
            before = state.thinking_chars // THINKING_CHARS_PER_TOKEN
            state.thinking_chars += chars
            totals.thinking_estimated += state.thinking_chars // THINKING_CHARS_PER_TOKEN - before

    def _job_tool(self, part: dict) -> None:
        """A tool call, first seen, in job attribution: a Read, an Agent call, job events waiting for their result."""
        state = self.state
        if len(state.last_key) != 5:
            return
        use_id, name, arguments = part['id'], str(part.get('name') or ''), _dict(part.get('input'))
        if name == 'Read':
            file_key = read_key(_str(arguments.get('file_path')), state.windows_cwd)
            key = (state.last_job, state.segment, file_key, read_range(arguments))
            self.contribution.reads[key] = self.contribution.reads.get(key, 0) + 1
            self._job_totals(state.last_job, state.last_key[0]).reads += 1
        elif name in AGENT_TOOLS:
            self.contribution.agent_calls[use_id] = state.last_job
        events = job_events(name, arguments)
        if events and use_id not in state.job_applied:
            state.job_pending[use_id] = [list(event) for event in events]
            for old in list(state.job_pending)[:-TOOL_IDS_KEPT]:
                del state.job_pending[old]

    def _job_result(self, part: dict) -> None:
        """A tool result putting its call's job events into effect (spec item 1), from the next call on. A go counts
        only when answered Go; an error result counts for none."""
        state = self.state
        use_id = str(part.get('tool_use_id'))
        events = state.job_pending.pop(use_id, None)
        if events is None:
            return
        state.job_applied.append(use_id)
        del state.job_applied[:-JOB_EVENT_IDS_KEPT]
        if part.get('is_error') is True:
            return
        result = part.get('content')
        text = result if isinstance(result, str) else ''.join(
            _str(block.get('text')) for block in (result if isinstance(result, list) else []) if isinstance(block, dict))
        refused = EXIT_LINE.search(text)
        if refused and refused.group(1) != '0':
            return
        for action, job in events:
            if action == 'clear':
                state.job = _promoted(text, job) if not job or state.job == job else state.job
            elif action == 'current' or GO_ANSWER.match(text):
                state.job = job

    def _brief(self, content: object) -> None:
        """An agent's first user entry, its brief: the job its `Job: j<N>` line names."""
        self.state.brief_seen = True
        if isinstance(content, list):
            content = '\n'.join(_str(part.get('text')) for part in content if isinstance(part, dict))
        found = BRIEF_JOB.search(content if isinstance(content, str) else '')
        self.state.brief_job = 'j' + str(int(found.group(1))) if found else ''  # `j07` = j7

    # -- calls

    def _assistant(self, entry: dict, when: float) -> None:
        message = entry.get('message')
        usage = message.get('usage') if isinstance(message, dict) else None
        if not isinstance(message, dict) or not isinstance(usage, dict):
            return
        uncached = _int(usage.get('input_tokens'))
        write = _int(usage.get('cache_creation_input_tokens'))
        read = _int(usage.get('cache_read_input_tokens'))
        output = _int(usage.get('output_tokens'))
        if uncached + write + read <= 0:
            return  # synthetic (an API error, a rate limit): no request was made, nothing of it is sent later
        # One call per message.id; without one, its requestId; without either, consecutive entries with the same
        # input fields (a response's entries repeat them). Known limit (ledger #2): a real second call with identical
        # input fields and neither id would merge into the first; it would be a zero step, never seen.
        call_id = (str(message.get('id') or '') or str(entry.get('requestId') or '')
                   or 'inputs:%d/%d/%d' % (uncached, write, read))
        state = self.state
        if call_id == state.last_id:
            extra = max(0, output - state.output_so_far)  # first entries can hold a placeholder output
            last = state.last_key
            if extra and len(last) == 5:
                self._bucket((last[0], last[1], last[2], last[3], last[4])).output += extra
                self._job_totals(state.last_job, last[0]).output += extra
                if self.source.kind.startswith('agent'):
                    self._agent().output += extra
            state.output_so_far += extra
        else:
            self._call(entry, message, usage, when, (uncached, write, read, output))
            state.last_id = call_id
        self._thinking(message, usage)
        self._keep_output(message, when)

    def _call(self, entry: dict, message: dict, usage: dict, when: float, numbers: tuple[int, int, int, int]) -> None:
        uncached, write, read, output = numbers
        state, source = self.state, self.source
        total = uncached + write + read
        step = total - state.last_in
        model = normalise_model(str(message.get('model') or '')) or normalise_model(source.meta_model) or '-'
        previous = state.last_key[3] if len(state.last_key) == 5 and not state.first_step else model
        # Known limit (ledger #4): a positive step at a change splits as any step, its re-tokenisation charged to the
        # content sent (not separable from it).
        changed = '-' not in (previous, model) and model_family(previous) != model_family(model)
        for category, tokens in self._split(step, changed).items():
            state.running[category] = state.running.get(category, 0) + tokens
        effort = str(entry.get('effort') or source.meta_effort or '-')
        day = datetime.fromtimestamp(when).date().isoformat()
        key: Key = (day, self._project(), source.kind, model, effort)
        totals = self._bucket(key)
        totals.calls += 1
        totals.uncached += uncached
        totals.cache_write += write
        totals.cache_read += read
        totals.output += output
        _merge(totals.categories, {name: value for name, value in state.running.items() if value})
        totals.input_buckets[bucket_of(total)] = totals.input_buckets.get(bucket_of(total), 0) + 1
        self._job_call(day, when, numbers)
        new = min(write, max(step, 0))
        cache = {'read': read, 'uncached': uncached, 'new': new}
        if write > new:
            ttl = state.last_ttl if state.last_ttl is not None else source.warm_minutes
            gap = (when - state.last_call_time) / 60 if state.last_call_time is not None else 0.0
            label = ('rewrite after thinking drop' if state.dropped else
                     'rewrite cold' if gap >= ttl else 'rewrite other')
            cache[label] = write - new
        _merge(totals.cache, {name: value for name, value in cache.items() if value})
        bought = _dict(usage.get('cache_creation'))
        if _int(bought.get('ephemeral_5m_input_tokens')):  # the shorter TTL expires first
            state.last_ttl = 5
        elif _int(bought.get('ephemeral_1h_input_tokens')):
            state.last_ttl = 60
        if source.kind.startswith('agent'):
            first = state.calls == 0
            if first:
                state.first_call = [day, key[1], model, effort]
            agent = self._agent()
            if first:
                agent.first_input = total
            agent.total_input += total
            agent.output += output
            agent.calls += 1
        state.calls += 1
        state.last_in = total
        state.first_step = False
        state.pending = {}
        state.pending_images = 0
        state.dropped = False
        state.output_so_far = output
        state.last_key = list(key)
        state.last_call_time = when

    def _split(self, step: int, model_changed: bool = False) -> dict[str, int]:
        """A step's tokens by category, summing to the step exactly."""
        state = self.state
        if step < 0:  # another model family tokenises the same context in fewer tokens (spec Definitions)
            return {THINKING_DROPPED if state.dropped else MODEL_CHANGE if model_changed else UNEXPLAINED: step}
        if step == 0:
            return {}
        chars = {category: count for category, count in state.pending.items() if count > 0}
        if state.first_step:
            # Recorded content estimated at START_CHARS_PER_TOKEN; the rest (system prompt, tool schemas: not
            # recorded) is system and tools. Estimate above the step -> scaled down to it.
            weights = dict(chars)
            if state.pending_images:
                weights[IMAGE] = round(state.pending_images * START_CHARS_PER_TOKEN)
            estimate = sum(weights.values()) / START_CHARS_PER_TOKEN
            if estimate > step:
                return apportion(step, weights)
            estimated = {category: int(weight / START_CHARS_PER_TOKEN) for category, weight in weights.items()}
            estimated = {category: value for category, value in estimated.items() if value}
            rest = step - sum(estimated.values())
            if rest:  # adds to a loaded schema's own share (a ToolSearch result kept across a compaction)
                estimated[SYSTEM] = estimated.get(SYSTEM, 0) + rest
            return estimated
        # Images first (w*h/750), then the previous reply at its output tokens: its thinking is re-sent but recorded
        # without text (survey 2026-10-29: step ~ chars/3 + 1.2 x previous thinking tokens). The rest by chars.
        parts: dict[str, int] = {}
        images = min(state.pending_images, step)
        if images:
            parts[IMAGE] = images
        rest = step - images
        kept = min(state.output_so_far, rest)
        if kept:
            parts[OUTPUT_KEPT] = kept
        rest -= kept
        others = {category: count for category, count in chars.items() if category != OUTPUT_KEPT}
        if rest and others:
            _merge(parts, apportion(rest, others))
        elif rest:
            category = OUTPUT_KEPT if OUTPUT_KEPT in chars else UNEXPLAINED
            parts[category] = parts.get(category, 0) + rest
        return parts

    def _agent(self) -> AgentStats:
        if self.contribution.agent is None:
            day, project, model, effort = (self.state.first_call + ['-'] * 4)[:4]
            self.contribution.agent = AgentStats(first_input=None, total_input=0, output=0, calls=0, day=day,
                                                 project=project, kind=self.source.kind, model=model, effort=effort)
        return self.contribution.agent

    def _keep_output(self, message: dict, when: float) -> None:
        """The assistant turn is sent back on the next call: its text and tool-call inputs."""
        content = message.get('content')
        for part in content if isinstance(content, list) else []:
            if not isinstance(part, dict):
                continue
            if part.get('type') == 'text':
                self._add(OUTPUT_KEPT, text_chars(part.get('text')))
            elif part.get('type') == 'tool_use':
                self._add(OUTPUT_KEPT, _compact_json(part.get('input')))
                if isinstance(part.get('id'), str):
                    repeat = part['id'] in self.state.tools  # a copy of a recent tool call
                    self.state.tools[part['id']] = str(part.get('name') or '?')
                    for old in list(self.state.tools)[:-TOOL_IDS_KEPT]:
                        del self.state.tools[old]
                    self._test_start(part, when)
                    if not repeat:
                        self._job_tool(part)
        if isinstance(content, str):
            self._add(OUTPUT_KEPT, len(content))

    def _test_start(self, part: dict, when: float) -> None:
        """A shell tool_use running tests: in the background counted at once (its wait is not a wait), else kept
        until its result with the call's Key."""
        arguments = _dict(part.get('input'))
        last = self.state.last_key
        if (part.get('name') not in SHELL_TOOLS or len(last) != 5
                or not is_test_command(_str(arguments.get('command')))):
            return
        if arguments.get('run_in_background') is True:
            self._bucket((last[0], last[1], last[2], last[3], last[4])).test_background += 1
            return
        starts = self.state.test_starts
        starts[part['id']] = [when, list(last)]
        for old in list(starts)[:-TOOL_IDS_KEPT]:
            del starts[old]

    def _test_end(self, tool_use_id: str, when: float) -> None:
        """A test run's result: its wall seconds to the call that started it."""
        start = self.state.test_starts.pop(tool_use_id, None)
        if not start:
            return
        began, key = start
        seconds = max(0, round(when - began))
        totals = self._bucket((key[0], key[1], key[2], key[3], key[4]))
        totals.test_runs += 1
        totals.test_wait_seconds += seconds
        totals.test_runs_long += int(seconds > LONG_TEST_SECONDS)

    # -- content sent between calls

    def _user(self, entry: dict, when: float) -> None:
        message = entry.get('message')
        content = message.get('content') if isinstance(message, dict) else None
        category = self._user_category(entry)
        if self.source.kind.startswith('agent') and not self.state.brief_seen:
            self._brief(content)
        if isinstance(content, str):
            self._add(category, len(content))
            return
        for part in content if isinstance(content, list) else []:
            if not isinstance(part, dict):
                continue
            kind = part.get('type')
            if kind == 'text':
                self._add(category, text_chars(part.get('text')))
            elif kind == 'image':
                self._add_image(image_tokens(part))
            elif kind == 'tool_result':
                name = self.state.tools.get(str(part.get('tool_use_id')), '?')
                self._test_end(str(part.get('tool_use_id')), when)
                self._job_result(part)
                result = part.get('content')
                if isinstance(result, str):
                    self._add(tool_category(name), len(result))
                for block in result if isinstance(result, list) else []:
                    if not isinstance(block, dict):
                        continue
                    if block.get('type') == 'image':
                        self._add_image(image_tokens(block))
                    elif block.get('type') == 'tool_reference':  # ToolSearch loads a deferred tool's schema
                        schema = self.state.schemas.get(str(block.get('tool_name')))
                        self._add(SYSTEM, schema if schema is not None else _compact_json(block))
                    else:
                        self._add(tool_category(name), text_chars(block.get('text')))

    def _user_category(self, entry: dict) -> str:
        if entry.get('isCompactSummary'):
            return 'compaction summary'
        if not entry.get('isMeta'):
            return 'prompt'
        origin = entry.get('origin')
        if isinstance(origin, dict) and origin.get('kind') == 'peer':
            return 'messages'  # an agent's hand-back, another session's message
        tool = self.state.tools.get(str(entry.get('sourceToolUseID')))
        return tool_category(tool) if tool else 'harness'  # a Skill's text goes to its tool

    def _attachment(self, entry: dict) -> None:
        attachment = entry.get('attachment')
        kind = attachment.get('type') if isinstance(attachment, dict) else None
        if not isinstance(attachment, dict) or not isinstance(kind, str):
            self._skip('attachment:?')
            return
        if kind in DROP_ATTACHMENTS:
            # Known limit (ledger #9): thinking_stripped seen only right after compact_boundary, where the next call is
            # a first step: neither the split nor the cache label reads the flag there.
            self.state.dropped = True
            return
        if kind == 'deferred_tools_record':  # not sent; sizes the schemas a later tool_reference loads
            for tool in attachment.get('entries') or []:
                if isinstance(tool, dict) and isinstance(tool.get('name'), str):
                    self.state.schemas[tool['name']] = _compact_json(tool)
            return
        if kind in NOT_SENT_ATTACHMENTS:
            return
        if kind in RENDERED_ONLY_ATTACHMENTS and not isinstance(entry.get('rendered'), list):
            return
        category = 'hooks' if kind.startswith('hook_') else ATTACHMENT_CATEGORY.get(kind)
        if category is None:
            self._skip('attachment:' + kind)
            return
        rendered = entry.get('rendered')
        if isinstance(rendered, list):  # the exact text sent; `renderedInHumanTurn` is an alternative, never both
            self._add(category, sum(text_chars(part.get('content')) for part in rendered if isinstance(part, dict)))
        else:
            self._add(category, sum(text_chars(attachment[name]) for name in CONTENT_FIELDS if name in attachment))

    def _system(self, entry: dict, when: float) -> None:
        subtype = str(entry.get('subtype'))
        if subtype == 'compact_boundary':
            self._compaction(entry, when)
        elif subtype == 'local_command':
            self._add('harness', text_chars(entry.get('content')))
            self._remember(entry)
        elif subtype not in SYSTEM_NOT_SENT:
            self._skip('system:' + subtype)

    def _compaction(self, entry: dict, when: float) -> None:
        state, source = self.state, self.source
        metadata = _dict(entry.get('compactMetadata'))
        last = state.last_key if len(state.last_key) == 5 else []
        model = last[3] if last else normalise_model(source.meta_model) or '-'
        effort = last[4] if last else source.meta_effort or '-'
        day = datetime.fromtimestamp(when).date().isoformat()
        totals = self._bucket((day, self._project(), source.kind, model, effort))
        totals.compactions += 1
        totals.compaction_pre += _int(metadata.get('preTokens'))
        state.segment += 1
        state.running = {}
        state.last_in = 0
        state.first_step = True
        state.pending = {}
        state.pending_images = 0
        state.dropped = False
        # Messages kept verbatim (head..tail, before the boundary) open the new segment under their own categories.
        segment = _dict(metadata.get('preservedSegment'))
        uuids = [item[0] for item in state.record]
        tail = segment.get('tailUuid')
        if tail in uuids:
            head = segment.get('headUuid')
            start = uuids.index(head) if head in uuids else 0  # past the bound: from the oldest kept
            for item in state.record[start:uuids.index(tail) + 1]:
                if len(item) == 3:
                    _merge(state.pending, item[1])
                    state.pending_images += item[2]


def read_file(path: Path, offset: int, state: ReadState, source: Source,
              end: int | None = None) -> tuple[Contribution, int, ReadState]:
    """Read complete lines from byte `offset` (up to byte `end`, when given); return this read's contribution, the
    offset just past the last newline consumed (a half-written last line waits for the next read), and the state to
    resume from. A read from 0 covers the job figures from the start: its state takes JOB_VERSION."""
    reader = _Reader(path, ReadState.from_json(state.to_json()), source)
    if offset == 0:
        reader.state.job_version = JOB_VERSION
    with open(path, 'rb') as handle:
        handle.seek(offset)
        for raw in handle:
            if not raw.endswith(b'\n') or (end is not None and offset + len(raw) > end):
                break
            offset += len(raw)
            reader.line(raw)
    reader.state.seen = base64.b64encode(reader.marks).decode('ascii')
    if source.kind.startswith('agent') and reader.state.job_version >= JOB_VERSION:
        reader.contribution.link = AgentLink(tool_use_id=source.tool_use_id, depth=source.depth,
                                             brief_job=reader.state.brief_job or description_job(source.description))
    return reader.contribution, offset, reader.state
