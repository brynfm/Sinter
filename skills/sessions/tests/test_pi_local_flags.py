"""pi/llama-server-flags.json: the llama-server flags a proposed start command may carry besides the ones the start
rule checks itself (model, host, port, key file). Taken from the pinned build's --help; in-memory serving flags only.
OUT_NAMES = every name in that --help left out: downloads, paths, URLs and addresses, listeners, tools, keys on the
command line, print-and-exit, removed flags. A new build: re-read its --help, sort each new name into the file or
OUT_NAMES."""
import json
import re
from pathlib import Path

import pytest

FLAGS_FILE = Path(__file__).resolve().parents[1] / 'skill' / 'pi' / 'llama-server-flags.json'

DOWNLOAD_NAMES = ('-hf', '--hf-repo', '-hff', '--hf-file', '-hfr', '-hfd', '-hfv', '-hffv', '--hf-repo-v', '--hf-file-v',
                  '-mu', '--model-url', '-dr', '--docker-repo')
OUT_NAMES = (
    '--agent', '--allow-unauthenticated-tools', '--api-key', '--api-key-file', '--api-prefix', '--cache-list',
    '--chat-template-file', '--completion-bash', '--connect', '--connect-code', '--control-vector',
    '--control-vector-layer-range', '--control-vector-scaled', '--cors-credentials', '--cors-headers', '--cors-methods',
    '--cors-origins', '--docker-repo', '--draft', '--draft-max', '--draft-min', '--draft-n', '--draft-n-min',
    '--embd-gemma-default', '--embd-normalize', '--embedding', '--embeddings', '--fim-qwen-1.5b-default',
    '--fim-qwen-14b-spec', '--fim-qwen-30b-default', '--fim-qwen-3b-default', '--fim-qwen-7b-default',
    '--fim-qwen-7b-spec', '--gpt-oss-120b-default', '--gpt-oss-20b-default', '--grammar-file', '--help', '--hf-file',
    '--hf-repo', '--hf-repo-draft', '--hf-token', '--host', '--json-schema-file', '--list-devices', '--log-file',
    '--log-prompts-dir', '--lookup-cache-dynamic', '--lookup-cache-static', '--lora', '--lora-init-without-apply',
    '--lora-scaled', '--mcp-servers-config', '--mcp-servers-json', '--media-allow-private-urls', '--media-path',
    '--mmproj', '--mmproj-auto', '--mmproj-url', '--model', '--model-draft', '--model-url', '--models-autoload',
    '--models-dir', '--models-max', '--models-memory-margin', '--models-preset', '--no-agent', '--no-cors-credentials',
    '--no-mmproj', '--no-mmproj-auto', '--no-models-autoload', '--no-ui-mcp-proxy', '--no-webui-mcp-proxy',
    '--offline', '--path', '--ple', '--pooling', '--port', '--props', '--rerank', '--reranking', '--reuse-port', '--rpc',
    '--shard', '--slot-save-path', '--spec-default', '--spec-draft-hf', '--spec-draft-model', '--spec-ngram-min-hits',
    '--spec-ngram-size-m', '--spec-ngram-size-n', '--spec-synth-len', '--spec-synth-rates', '--ssl-cert-file',
    '--ssl-key-file', '--tools', '--tools-runtime', '--tts-lang', '--tts-voice', '--ui-agent', '--ui-config',
    '--ui-config-file', '--ui-mcp-proxy', '--ui-mcp-proxy-allow-private-urls', '--usage', '--version',
    '--video-ffmpeg-dir', '--vision-gemma-12b-default', '--vision-gemma-4b-default', '--webui-config',
    '--webui-config-file', '--webui-mcp-proxy', '-ag', '-cl', '-dr', '-h', '-hf', '-hfd', '-hff', '-hfr', '-hfrd',
    '-hft', '-jf', '-lcd', '-lcs', '-m', '-md', '-mm', '-mmu', '-mu', '-no-ag')
NAME = re.compile('--?[A-Za-z0-9][A-Za-z0-9.-]*')


def _problems(data: object) -> list[str]:
    if not isinstance(data, dict) or set(data) != {'schema', 'build', 'flags'}:
        return ['top level must be exactly schema, build, flags']
    problems = [] if data['schema'] == 1 else ['schema must be 1']
    if not isinstance(data['build'], str) or not re.fullmatch('b[0-9]+', data['build']):
        problems.append('build must be a numbered llama.cpp release (bNNNNN)')
    if not isinstance(data['flags'], dict) or not data['flags']:
        return problems + ['flags must be a non-empty object']
    owner: dict[str, str] = {}
    refused = set(OUT_NAMES) | set(DOWNLOAD_NAMES)
    for key, entry in data['flags'].items():
        if not key.startswith('--') or not isinstance(entry, dict) or set(entry) != {'aliases', 'value'}:
            problems.append(f'{key}: a long name holding exactly aliases and value')
            continue
        if not isinstance(entry['value'], bool) or not isinstance(entry['aliases'], list):
            problems.append(f'{key}: value true/false, aliases a list')
            continue
        for name in [key, *entry['aliases']]:
            if not isinstance(name, str) or not NAME.fullmatch(name):
                problems.append(f'{key}: bad name {name!r}')
            elif name in owner:
                problems.append(f'{name} in both {owner[name]} and {key}')
            elif name in refused:
                problems.append(f'{name} ({key}) is refused: download, path, URL, address, listener or tool flag')
            owner.setdefault(str(name), key)
    return problems


def test_llama_server_flags_schema() -> None:
    assert _problems(json.loads(Path(FLAGS_FILE).read_text(encoding='utf-8'))) == []


GOOD = {'schema': 1, 'build': 'b1234', 'flags': {'--ctx-size': {'aliases': ['-c'], 'value': True}}}


def _with_flags(flags: object) -> dict:
    return {**GOOD, 'flags': flags}


def test_flags_checker_accepts_a_good_file() -> None:
    assert _problems(GOOD) == []


@pytest.mark.parametrize('data, mentions', [
    ({**GOOD, 'schema': 2}, 'schema must be 1'),
    ({**GOOD, 'build': 'latest'}, 'bNNNNN'),
    ({'schema': 1, 'build': 'b1', 'flags': {}, 'extra': 1}, 'exactly schema, build, flags'),
    (_with_flags({}), 'non-empty'),
    (_with_flags({'-c': {'aliases': [], 'value': True}}), 'long name'),
    (_with_flags({'--ctx-size': {'aliases': 'c', 'value': True}}), 'aliases a list'),
    (_with_flags({'--ctx-size': {'aliases': [], 'value': 1}}), 'value true/false'),
    (_with_flags({'--ctx-size': {'aliases': ['-c'], 'value': True}, '--other': {'aliases': ['-c'], 'value': True}}),
     'in both'),  # duplicate alias
    (_with_flags({'--ctx-size': {'aliases': ['bad name'], 'value': True}}), 'bad name'),
    (_with_flags({'--models-dir': {'aliases': [], 'value': True}}), 'refused'),  # a path flag
    (_with_flags({'--ctx-size': {'aliases': ['-hf'], 'value': True}}), 'refused'),  # a download alias
], ids=['schema', 'build', 'top-level', 'empty', 'short-key', 'aliases-type', 'value-type', 'duplicate-alias',
        'bad-name', 'path-flag', 'download-alias'])
def test_flags_checker_rejects_bad_files(data: object, mentions: str) -> None:
    assert any(mentions in problem for problem in _problems(data))
