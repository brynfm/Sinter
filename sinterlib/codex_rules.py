"""Rules a Codex chat reads when it needs them: a file each under ~/.agents/sinter/rules/, one line each in AGENTS.md, so
their text is outside its size cap. Codex's words for them: harness/codex/rules-on-demand.json."""
import json

from sinterlib import codex_texts, on_demand
from sinterlib.config import Refusal, Want

SOURCE = f'{codex_texts.HARNESS_SOURCE}/rules-on-demand.json'
RULES_DIR = f'{on_demand.CODEX_FOLDER}/'


def _described(ctx) -> dict:
    """{rule: {"line": AGENTS.md's, "first": text put under the rule's title, "instead": [[old, new], ...]}}."""
    data, source = codex_texts.sinter_file(ctx, SOURCE)
    try:
        return json.loads(data.decode('utf-8'))
    except ValueError as error:
        raise Refusal(f'{source} is not valid JSON ({error}). Nothing was written.') from None


def names(ctx) -> tuple[str, ...]:
    return tuple(_described(ctx))


def _text(ctx, rule: str, words: dict) -> bytes:
    raw, source = codex_texts.sinter_file(ctx, f'{on_demand.SOURCE}/{rule}.md')
    text = raw.decode('utf-8').replace('\r\n', '\n')
    for old, new in words['instead']:
        if text.count(old) != 1:  # the rule changed: its Codex wording has to follow, never drop out unseen
            raise Refusal(f'{SOURCE}: the text it replaces in {source} is not there once: "{old[:60]}". Nothing was '
                          'written.')
        text = text.replace(old, new)
    title, _, rest = text.partition('\n')
    return _rewritten(ctx, f'{title}\n\n{words["first"]}\n{rest}', source)


def _rewritten(ctx, text: str, source: str) -> bytes:
    command = codex_texts.command(ctx).encode('utf-8')
    return codex_texts.rewritten(ctx, text.encode('utf-8').replace(codex_texts.RUN_PLACEHOLDER, command), source)


def missing(ctx) -> dict[str, list[str]]:
    """{rule: the scripts it names that the root lacks}: these do not ship."""
    found = {rule: codex_texts.missing_scripts(ctx, {rule: _text(ctx, rule, words)})
             for rule, words in _described(ctx).items()}
    return {rule: scripts for rule, scripts in found.items() if scripts}


def files(ctx) -> dict[str, Want]:
    lacking = missing(ctx)
    described = _described(ctx)
    named = {rel: Want(codex_texts.rewritten(ctx, want.data, want.source), want.source)
             for rel, want in on_demand.files(ctx).items() if rel[len(RULES_DIR):-len('.md')] not in described}
    return {**named, **{f'{RULES_DIR}{rule}.md': Want(_text(ctx, rule, words), f'{on_demand.SOURCE}/{rule}.md')
                        for rule, words in described.items() if rule not in lacking}}


def index(ctx) -> bytes:
    """AGENTS.md's lines, one per rule that ships."""
    lacking = missing(ctx)
    return b''.join(_rewritten(ctx, f'- {words["line"]}\n', SOURCE)
                    for rule, words in _described(ctx).items() if rule not in lacking)
