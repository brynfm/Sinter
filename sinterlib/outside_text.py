"""Reading an upstream file as text: its lines, and what its imports are called there. An import not recognised is still flagged on its own line.
"""
from __future__ import annotations

import re
from typing import Iterator, NamedTuple

LONG_LINE = 5000  # characters; nobody reads such a line of code


def extension(path: str) -> str:
    """Lower case, without the dot; the whole name for a file without one (`dockerfile`)."""
    return path.rsplit('/', 1)[-1].lower().rsplit('.', 1)[-1]


def text_of(data: bytes) -> str:
    """Line ends as LF and no BOM; a byte that is not UTF-8 as its number, so that two different ones differ."""
    return data.decode('utf-8-sig', 'backslashreplace').replace('\r\n', '\n')


def lines_of(text: str) -> list[str]:
    """A lone CR ends a line too: what follows it is no longer comment to a script engine."""
    return text.replace('\r', '\n').split('\n')


class Import(NamedTuple):
    rule: str
    modules: str
    members: re.Pattern | None  # only these of the module are the rule's; None = all


PROCESS_MEMBERS = re.compile(r'(?:system|popen|exec|spawn|posix_spawn|startfile|fork|kill)\w*')
IMPORTS = (
    Import('process', r'child_process|subprocess|multiprocessing|execa|shelljs|cross-spawn|node-pty|zx', None),
    Import('process', r'os|posix|pty', PROCESS_MEMBERS),
    Import('network', r'https?|http2|net|tls|dgram|dns|requests|httpx|aiohttp|axios|undici|node-fetch|got|superagent|socket|'
                      r'urllib|urllib\.request|urllib3|http\.client', None),
    Import('eval', r'vm|vm2|pickle|marshal', None),
    Import('outside-write', r'fs|fs/promises|fs-extra|shutil', re.compile(r'(?:rm|rmdir|unlink|remove|emptyDir|rmtree)')),
)
IDENTIFIER = r'[A-Za-z_$][\w$]{0,80}'
USE = re.compile(r'''(?<![\w.$])([\w$]+)(?=\s{0,9}(?:(\(|/[/*])|(?:\?\.\[?|\.|\[)\s{0,9}['"`]?([\w$]{0,40})))''')
ENVIRONMENT_NAME = re.compile(rf'(?<![\w$])({IDENTIFIER})\s{{0,9}}=\s{{0,9}}(?:process\.env|os\.environ)\b(?!\s{{0,9}}[.\[])')
WRAPPED = re.compile(rf'(?<![\w$])({IDENTIFIER})\s{{0,9}}=\s{{0,9}}(?:[\w$.]{{1,40}}\(\s{{0,9}})?({IDENTIFIER})(?:\.({IDENTIFIER}))?\s{{0,9}}(?:[;)\n]|$)')
UNPACKED = re.compile(rf'\{{([^{{}}]{{0,2000}})\}}\s{{0,9}}=\s{{0,9}}({IDENTIFIER})\s{{0,9}}(?:[;\n]|$)')
SECRET_MEMBER = re.compile(r'(?i)\w*(?:KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL)')


def _patterns(modules: str) -> tuple[re.Pattern, ...]:
    """Four forms: a name for the module, a braced list from it, Python's `import x as y` and `from x import y`."""
    quoted = rf'''['"`](?:node:)?(?:{modules})(?:/\w{{1,20}})?['"`]'''
    return (
        re.compile(rf'(?<![\w$])({IDENTIFIER})\s{{0,9}}=\s{{0,9}}(?:await\s{{1,9}})?(?:[\w$.]{{1,40}}\()?(?:require|import)\s{{0,9}}\(\s{{0,9}}{quoted}'
                   rf'|\bimport\s{{1,9}}(?:\*\s{{0,9}}as\s{{1,9}})?({IDENTIFIER})\s{{0,9}}'
                   rf'(?:,\s{{0,9}}(?:\{{[^{{}}]{{0,2000}}\}}|\*\s{{0,9}}as\s{{1,9}}{IDENTIFIER})\s{{0,9}})?from\s{{0,9}}{quoted}'),
        re.compile(rf'\{{([^{{}}]{{0,2000}})\}}\s{{0,9}}(?:=\s{{0,9}}(?:await\s{{1,9}})?(?:require|import)\s{{0,9}}\(|from)\s{{0,9}}{quoted}'),
        re.compile(rf'^[ \t]{{0,99}}import\s[^\n]{{0,200}}?\b(?:{modules})[ \t]{{1,9}}as[ \t]{{1,9}}({IDENTIFIER})', re.MULTILINE),
        re.compile(rf'^[ \t]{{0,99}}from[ \t]{{1,9}}(?:{modules})[ \t]{{1,9}}import[ \t]{{0,9}}(\([^)]{{0,2000}}|[^\n;]{{0,2000}})', re.MULTILINE))


IMPORT_PATTERNS = tuple((entry, _patterns(entry.modules)) for entry in IMPORTS)


class Names(NamedTuple):
    modules: dict[str, Import]
    functions: dict[str, str]  # name -> rule
    environments: set[str]

    def beside(self, other: Names) -> Names:
        return Names({**other.modules, **self.modules}, {**other.functions, **self.functions}, self.environments | other.environments)


def _listed(text: str) -> Iterator[tuple[str, str]]:
    """(upstream's name, name here) of `a, b as c, d: e`."""
    for item in re.sub(r'#[^\n]*|[()]', ' ', text).split(','):
        words = re.findall(r'[\w$]+', item)
        if words and words[0] == 'type' and len(words) > 1:
            words = words[1:]
        if words:
            yield words[0], words[-1]


def imported_names(text: str) -> Names:
    names = Names({}, {}, {match.group(1) for match in ENVIRONMENT_NAME.finditer(text)})
    for entry, (named, braced, python_as, python_from) in IMPORT_PATTERNS:
        for match in [*named.finditer(text), *python_as.finditer(text)]:
            names.modules[next(filter(None, match.groups()))] = entry
        for match in [*braced.finditer(text), *python_from.finditer(text)]:
            for member, name in _listed(match.group(1)):
                if entry.members is None or entry.members.fullmatch(member):
                    names.functions[name] = entry.rule
    for match in UNPACKED.finditer(text):
        entry = names.modules.get(match.group(2))
        for member, name in _listed(match.group(1)) if entry else ():
            if entry.members is None or entry.members.fullmatch(member):
                names.functions[name] = entry.rule
    for match in WRAPPED.finditer(text):  # `run = promisify(exec)`, `run = cp.exec`
        name, source, member = match.groups()
        entry = names.modules.get(source)
        if entry and member and (entry.members is None or entry.members.fullmatch(member)):
            names.functions[name] = entry.rule
        elif not member and source in names.functions:
            names.functions[name] = names.functions[source]
    return names


def uses(text: str, names: Names) -> Iterator[tuple[str, int, int]]:
    """(rule, start, end) wherever an imported name is called or reached into."""
    if not any(names):
        return
    for match in USE.finditer(text):
        name, called, member = match.groups()
        entry = names.modules.get(name)
        if name in names.functions and called:
            yield names.functions[name], match.start(), match.end()
        elif entry and (entry.members is None or called and called != '(' or member and entry.members.fullmatch(member)):
            yield entry.rule, match.start(), match.end()
        elif name in names.environments and (text[match.end():match.end() + 9].lstrip()[:1] == '['
                                             or member and SECRET_MEMBER.match(member)):
            yield 'environment', match.start(), match.end()
