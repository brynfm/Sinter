"""sessions_pi_local_template (j359): the GGUF chat template reader and the later-system-turn fix. Tiny synthetic
GGUF files in tmp_path; never a real model file."""
import struct

import sessions_pi_local_template as template
from sessions_pi_local_template import LATER_SYSTEM_RAISE, gguf_chat_template, later_system_fixed

QWEN_LIKE = ("{%- for message in messages %}{%- set content = message.content %}{%- if message.role == 'system' %}"
             "{%- if not loop.first %}" + LATER_SYSTEM_RAISE + "{%- endif %}{%- endif %}"
             "{{- '<|im_start|>' + message.role }}{%- endfor %}")
FIXED_TURN = r"{{- '<|im_start|>system\n' + content + '<|im_end|>\n' }}"


def gguf_string(text):
    data = text.encode('utf-8')
    return struct.pack('<Q', len(data)) + data


def gguf_bytes(kvs, version=3):
    """GGUF header: magic, version, tensor count 0, kv count, then each (key, packed type + value)."""
    body = b''.join(gguf_string(key) + value for key, value in kvs)
    return b'GGUF' + struct.pack('<IQQ', version, 0, len(kvs)) + body


def string_kv(key, text):
    return key, struct.pack('<I', 8) + gguf_string(text)


def string_array_kv(key, items):
    return key, struct.pack('<IIQ', 9, 8, len(items)) + b''.join(gguf_string(item) for item in items)


def write_model(tmp_path, data):
    path = tmp_path / 'model.gguf'
    path.write_bytes(data)
    return path


def model_with_template(tmp_path, text=QWEN_LIKE):
    kvs = [('general.architecture', struct.pack('<I', 8) + gguf_string('qwen3')),
           ('general.file_type', struct.pack('<II', 4, 15)),
           string_array_kv('tokenizer.ggml.tokens', ['<|im_start|>', 'a', 'bc']),
           ('tokenizer.ggml.scores', struct.pack('<IIQ', 9, 6, 3) + struct.pack('<3f', 0.0, 1.0, 2.0)),
           string_kv('tokenizer.chat_template', text)]
    return write_model(tmp_path, gguf_bytes(kvs))


# -- reader -----------------------------------------------------------------------------------------------------------


def test_reader_finds_the_template(tmp_path):
    assert gguf_chat_template(model_with_template(tmp_path)) == QWEN_LIKE


def test_reader_without_the_key_is_none(tmp_path):
    path = write_model(tmp_path, gguf_bytes([string_kv('general.name', 'x'),
                                             string_array_kv('tokenizer.ggml.tokens', ['a'])]))
    assert gguf_chat_template(path) is None


def test_reader_of_a_file_that_is_not_gguf_is_none(tmp_path):
    assert gguf_chat_template(write_model(tmp_path, b'MZ' + b'\0' * 64)) is None
    assert gguf_chat_template(tmp_path / 'absent.gguf') is None


def test_reader_of_a_truncated_file_is_none(tmp_path):
    whole = model_with_template(tmp_path).read_bytes()
    assert gguf_chat_template(write_model(tmp_path, whole[:-10])) is None


def test_reader_skips_a_string_array_before_the_template(tmp_path):
    kvs = [string_array_kv('tokenizer.ggml.merges', ['a b', 'tokenizer.chat_template', 'c d']),
           string_kv('tokenizer.chat_template', 'the template')]
    assert gguf_chat_template(write_model(tmp_path, gguf_bytes(kvs))) == 'the template'


def test_reader_refuses_an_absurd_string_length(tmp_path):
    kvs = [('general.name', struct.pack('<IQ', 8, template.STRING_CAP + 1))]
    assert gguf_chat_template(write_model(tmp_path, gguf_bytes(kvs))) is None


def test_reader_refuses_an_unknown_version(tmp_path):
    assert gguf_chat_template(write_model(tmp_path, gguf_bytes([string_kv('tokenizer.chat_template', 't')],
                                                               version=1))) is None


def u32_array_kv(key, values):
    return key, struct.pack('<IIQ', 9, 4, len(values)) + struct.pack(f'<{len(values)}I', *values)


def test_reader_skips_an_array_of_arrays(tmp_path):
    inner = struct.pack('<IQ', 4, 2) + struct.pack('<2I', 1, 2)  # element: array of u32, packed as its type + data
    kvs = [('general.nested', struct.pack('<IIQ', 9, 9, 2) + inner + inner), string_kv(template.TEMPLATE_KEY, 'tt')]
    assert gguf_chat_template(write_model(tmp_path, gguf_bytes(kvs))) == 'tt'


def test_reader_refuses_arrays_nested_past_the_depth_cap(tmp_path):
    innermost = struct.pack('<IQ', 4, 1) + struct.pack('<I', 7)
    middle = struct.pack('<IQ', 9, 1) + innermost
    kvs = [('general.deep', struct.pack('<IIQ', 9, 9, 1) + middle), string_kv(template.TEMPLATE_KEY, 'tt')]
    assert gguf_chat_template(write_model(tmp_path, gguf_bytes(kvs))) is None


def test_reader_of_a_big_endian_header_is_none(tmp_path):
    data = b'GGUF' + struct.pack('>IQQ', 3, 0, 1) + struct.pack('>Q', 23) + template.TEMPLATE_KEY.encode() \
        + struct.pack('>IQ', 8, 2) + b'tt'
    assert gguf_chat_template(write_model(tmp_path, data)) is None


def test_reader_of_a_template_key_that_is_no_string_is_none(tmp_path):
    """A u64 of 2 then more header: read as a string it would take two bytes; its type says it is none."""
    kvs = [(template.TEMPLATE_KEY, struct.pack('<IQ', 10, 2)), string_kv('general.name', 'ab')]
    assert gguf_chat_template(write_model(tmp_path, gguf_bytes(kvs))) is None


def test_reader_refuses_an_array_past_the_count_cap(tmp_path, monkeypatch):
    """M2: a crafted count past ARRAY_COUNT_CAP is refused even while the file has the bytes for it."""
    path = write_model(tmp_path, gguf_bytes([string_array_kv('tokenizer.ggml.tokens', ['a', 'b', 'c']),
                                             string_kv(template.TEMPLATE_KEY, 'tt')]))
    monkeypatch.setattr(template, 'ARRAY_COUNT_CAP', 3)
    assert gguf_chat_template(path) == 'tt'
    monkeypatch.setattr(template, 'ARRAY_COUNT_CAP', 2)
    assert gguf_chat_template(path) is None


def test_reader_stops_past_the_header_bytes_cap(tmp_path, monkeypatch):
    """M2: the header read before the template key is bounded: past HEADER_BYTES_CAP -> None."""
    path = write_model(tmp_path, gguf_bytes([u32_array_kv('general.big', list(range(64))),
                                             string_kv(template.TEMPLATE_KEY, 'tt')]))
    monkeypatch.setattr(template, 'HEADER_BYTES_CAP', path.stat().st_size)
    assert gguf_chat_template(path) == 'tt'
    monkeypatch.setattr(template, 'HEADER_BYTES_CAP', 200)
    assert gguf_chat_template(path) is None


# -- fixer ------------------------------------------------------------------------------------------------------------


def test_fixer_replaces_the_one_raise():
    fixed = later_system_fixed(QWEN_LIKE)
    assert fixed == QWEN_LIKE.replace(LATER_SYSTEM_RAISE, FIXED_TURN)
    assert 'raise_exception' not in fixed


def test_fixer_without_the_raise_is_none():
    assert later_system_fixed("{{- '<|im_start|>' + message.role }}") is None


def test_fixer_with_two_raises_is_none():
    assert later_system_fixed(QWEN_LIKE + LATER_SYSTEM_RAISE) is None


def test_fixer_needs_content_set_before_the_raise():
    """M1: `content` is the turn's text only where the template sets it before the raise."""
    raise_first = "{%- if x %}" + LATER_SYSTEM_RAISE + "{%- endif %}{%- set content = m %}{{- '<|im_start|>' }}"
    assert later_system_fixed(raise_first) is None
    assert later_system_fixed(QWEN_LIKE.replace('{%- set content = message.content %}', '')) is None


def test_fixer_needs_the_im_start_family():
    assert later_system_fixed('{%- if x %}' + LATER_SYSTEM_RAISE + '{%- endif %}') is None


def test_template_path_is_under_local_root(tmp_path):
    env = {'SINTER_PI_STATE': str(tmp_path / 'pi')}
    from sessions_pi_local import local_root
    assert template.template_path(env, 'qwen-local') == local_root(env) / 'templates' / 'qwen-local.jinja'
