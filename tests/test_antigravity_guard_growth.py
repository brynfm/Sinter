"""How long harness/antigravity/guard.py and its parts take on crafted text: growth in step with its length, each
command read once. Apart from test_antigravity_guard.py: a change of what that file's commands only name does not run
these."""
import pytest

from growth import GROWTH_BOUND, growth, growth_bound, times
from test_antigravity_guard import CR, NEWLINE, at_backslash, g10, guard, home, hook_reason  # noqa: F401 (home: fixture)

# Named here: a run is picked by the files a test names. test_antigravity_guard_parts.py holds the list whole.
PARTS = ('guard.py', 'guard_claudefiles.py', 'guard_git.py', 'guard_git_refs.py', 'guard_git_tree.py', 'guard_lexer.py',
         'guard_names.py', 'guard_reader.py', 'guard_requests.py', 'guard_shell.py', 'guard_toolfiles.py',
         'guard_windows.py')

READER_BASE = 1 / 32  # growth()'s scale 1 for the bash readers: a character costs them far more than the raw rules


@pytest.fixture
def no_time_limit(monkeypatch):
    """judge() stops its later passes when its time is up: a scaled run cut short there hides any growth. Off here."""
    limit = guard.AG.judge_seconds
    object.__setattr__(guard.AG, 'judge_seconds', 1e6)  # frozen, and the default of judge()'s own argument
    yield
    object.__setattr__(guard.AG, 'judge_seconds', limit)


# Growth ratio: tests/growth.py. Long runs of each spelling bash decodes, through both halves.
G10_QUOTED_RUNS = [
    pytest.param(lambda size: 'cat ' + times("$'@x41'", 20000 * size), id='ansi-c-run'),
    pytest.param(lambda size: "cat $'" + times('@c@@', 40000 * size) + "'", id='control-run'),
    pytest.param(lambda size: 'cat ' + times('$"a"', 30000 * size), id='locale-run'),
    pytest.param(lambda size: 'cat ' + times('a' + CR, 60000 * size), id='cr-run'),
    pytest.param(lambda size: 'cat ' + times("$'", 50000 * size), id='unclosed-run'),
]


@pytest.mark.parametrize('shape', G10_QUOTED_RUNS)
def test_g10_j510_quoting_reads_are_linear(shape, home, no_time_limit):
    single, quadruple, ratio = growth(lambda size: at_backslash(shape(size)), lambda text: hook_reason(text, home),
                                      base=READER_BASE)
    assert ratio < GROWTH_BOUND, (single, quadruple)


# From the second: crafted globs (M2, R1). Growth ratio: tests/growth.py.
G10_CONFIG_RUNS = [
    pytest.param(lambda size: 'cat ' + times('.claude/', 12800 * size), id='dot-claude-run'),
    pytest.param(lambda size: 'cat ~/.claude/' + times('*?', 20000 * size) + 'x', id='star-question-run'),
    pytest.param(lambda size: 'cat ~/.claude/' + times('[!a', 33000 * size), id='bracket-not-a-run'),
]


@pytest.mark.parametrize('platform', ['win32', 'linux'])
@pytest.mark.parametrize('shape', G10_CONFIG_RUNS)
def test_g10_m3_long_config_runs_are_linear(shape, platform, home, no_time_limit):
    single, quadruple, ratio = growth(shape, lambda command: g10(command, home, platform))
    assert ratio < GROWTH_BOUND, (single, quadruple)


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g10_i2_a_long_glob_in_backups_is_parsed_once(platform, home, monkeypatch, no_time_limit):
    """I2, N1: every copy shape tested on one parse of the glob (a parse per copy shape: three); linear (growth.py)."""
    prefix, suffix = 'cat ~/.claude/backups/', ' ~/.claude/.credentials.json'
    parsed = []
    tokens_of = guard._tokens_of
    g10_names = guard.claude_file.__globals__  # guard_claudefiles.py's (j436): where _glob_matches_any looks it up
    monkeypatch.setitem(g10_names, '_tokens_of', lambda text: parsed.append(text) or tokens_of(text))
    calls = []  # (glob, said, texts parsed) per judged command, checked after the timing

    def judge(command):
        parsed.clear()
        said = g10(command, home, platform) or ''
        calls.append((command[len(prefix):-len(suffix)], said, list(parsed)))

    single, quadruple, ratio = growth(lambda size: prefix + times('[', 160000 * size) + suffix, judge)
    assert ratio < GROWTH_BOUND, (single, quadruple)
    for glob, said, texts in calls:
        assert 'guard G10' in said and [text for text in texts if text == glob] == [glob], (len(glob), said)


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g10_j441_cd_walk_then_many_commands_scale_linearly(platform, home, no_time_limit):
    """j441: each word resolved against the cd-walked folder, folded and scanned whole: quadratic (scale 4 took about
    20x scale 1). On half this text that code shows under x6.5."""
    def crafted(size):
        return times('cd ' + 'a/' * 200 + '; ', 400 * size) + times('echo >r; ', 2000 * size)
    single, quadruple, ratio = growth(crafted, lambda line: g10(line, home, platform))
    assert ratio < GROWTH_BOUND, (single, quadruple)


@pytest.mark.parametrize('command', ['git status; ', 'bash -c "git status"; '], ids=['own', 'in-a-runner'])
def test_each_earlier_command_is_read_once(command, home, monkeypatch, no_time_limit):
    """The git rules follow the folder over what ran before each command: anew for each one is quadratic."""
    git, read = guard.git_rule.__globals__, []  # sys.modules holds another test file's copy
    step = git['_step']
    monkeypatch.setitem(git, '_step', lambda *args: read.append(1) or step(*args))
    counts = []
    for commands in (20, 80):
        read.clear()
        assert hook_reason(command * commands, home) is None
        counts.append(len(read))
    assert 0 < counts[1] < 5 * counts[0], counts


@pytest.mark.parametrize('platform', ['win32', 'linux'])
def test_g10_j477_named_folder_and_backtracking(platform, home, no_time_limit):
    """The parser judges these strings without running them. Exercise the late refusal as well as growth."""
    def shape(size):
        folder = 'cd .claude; ' + times('cd ' + 'a/' * 24 + '; ', 40 * size)
        return folder + times('cd b; cd ..; show ./note.txt; ', 160 * size)

    assert not g10(shape(1), home, platform)
    end = shape(1) + 'cd C:/Work/.claude; cd b; cd ..; '
    for name in ('.credentials.json', 'HISTOR~1.JSO'):
        assert 'guard G10' in (g10(end + 'show ' + name, home, platform) or '')
    assert not g10(end + 'show hist*', home, platform)
    assert 'guard G10' in (g10(shape(1) + 'cd ~/.claude; cd b; cd ..; show hist*', home, platform) or '')
    single, scaled, ratio = growth(shape, lambda line: g10(line, home, platform))
    assert ratio < growth_bound(), (single, scaled)


# Growth ratio: tests/growth.py. Long runs of each form the bash pre-pass reads.
J524_RUNS = [
    pytest.param(lambda size: times('ls' + NEWLINE, 40000 * size), id='lines'),
    pytest.param(lambda size: 'cat ' + times('<<A ', 20000 * size) + NEWLINE + times('A' + NEWLINE, 20000 * size),
                 id='heredocs'),
    pytest.param(lambda size: 'cat <<A' + NEWLINE + times('$(x)`y`', 5000 * size) + NEWLINE + 'A', id='body-runs'),
    pytest.param(lambda size: 'echo ' + times('a#', 60000 * size), id='mid-word-hashes'),
    pytest.param(lambda size: 'echo ' + times('$((1<<2))', 20000 * size), id='shifts'),
    # an even count at every size: an odd one leaves a quote open, fewer readings are judged and the ratio means nothing
    pytest.param(lambda size: 'echo ' + times('"$(', 32000 * size), id='open-substitutions'),
    pytest.param(lambda size: 'cat <<EOF' + NEWLINE + '$(' + times('"$(', 30000 * size), id='open-body-substitutions'),
    pytest.param(lambda size: 'echo ' + times('$(', 20000 * size) + times(NEWLINE + '$((', 20000 * size), id='open-lines'),
    pytest.param(lambda size: 'cat ' + times('<<"a ', 20000 * size), id='unclosed-delimiters'),
    pytest.param(lambda size: 'echo ' + times('"$(x)" ', 10000 * size), id='quoted-substitutions'),
    pytest.param(lambda size: 'echo ' + times('`x` ', 10000 * size), id='backticks'),
    pytest.param(lambda size: 'echo ' + times('$(', 5000 * size) + 'x' + times(')', 5000 * size),
                 id='deep-substitutions'),
    pytest.param(lambda size: times('a $(x) | ', 10000 * size) + 'b', id='piped-substitutions'),
    # fix pass B: groups and pipelines (J-I1), joined body lines and `$(...)` in delimiters (J-M1)
    pytest.param(lambda size: times('(a | b) ; ', 10000 * size), id='groups'),
    pytest.param(lambda size: times('(', 20000 * size) + times(')', 20000 * size), id='nested-groups'),
    pytest.param(lambda size: 'cat <<EOF' + NEWLINE + times('x@' + NEWLINE, 20000 * size), id='joined-body-lines'),
    pytest.param(lambda size: 'cat ' + times('<<$(x) ', 10000 * size), id='delimiter-substitutions'),
    pytest.param(lambda size: 'cat ' + times('<<$( ', 10000 * size), id='open-delimiter-substitutions'),
    # fix pass D: operators and blanks escaped in `${...}`, `$${`, nested quotes in `${...}`, `$((` read as `$( (`
    pytest.param(lambda size: 'echo ${x:-' + times(' |&;<>', 10000 * size) + '}', id='brace-operators'),
    pytest.param(lambda size: 'echo ' + times('$${ ', 20000 * size), id='pid-braces'),
    pytest.param(lambda size: 'echo "' + times('${x:-"', 10000 * size), id='nested-brace-quotes'),
    pytest.param(lambda size: 'x=' + times('$((a) ', 10000 * size), id='arithmetic-groups'),
    pytest.param(lambda size: 'x=$(cat ' + times('<<A ', 80000 * size) + NEWLINE + times('A )' + NEWLINE, 80000 * size),
                 id='early-ends'),
    # final review FR-M2: runners two deep, pipes and substitutions inside: every reading of every level judged
    pytest.param(lambda size: 'bash -c "bash -c @"' + times('$(x) | ', 8000 * size) + 'true@""', id='nested-runners'),
]


@pytest.mark.parametrize('shape', J524_RUNS)
def test_j524_bash_reads_are_linear(shape, home, no_time_limit):
    single, quadruple, ratio = growth(shape, lambda text: hook_reason(text, home), base=READER_BASE)
    assert ratio < GROWTH_BOUND, (single, quadruple)
