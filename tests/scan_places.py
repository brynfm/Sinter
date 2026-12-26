"""Where a test file's scans look: the repository globs behind each glob, walk or listing call, `git ls-files` and
`git grep`. Reads the source, runs nothing. Follows constants, `/`, parent, f-strings, loops, the functions and fixtures
of one file (arguments, defaults, returns), and constants imported from a file beside it.

Not seen: a path handed to another module (`pack._shipped(ROOT, ...)`) or to a helper or fixture of another file; class
attributes; the working folder (`Path.cwd()`, `Path('skills')`); os.path.join; a git command line held in a variable or
one string; `glob(root_dir=)`; other listing programs (rg, `git ls-tree`)."""
import ast
import functools
import re
from pathlib import Path, PurePosixPath

LISTINGS = {'glob', 'iglob', 'rglob', 'iterdir', 'walk', 'listdir', 'scandir'}
HAS_SCAN = re.compile(r'\b(?:[ir]?glob|iterdir|walk|listdir|scandir)\(|[\'"](?:ls-files|grep)[\'"]')
SAME_PATH = {'Path', 'str', 'sorted', 'list', 'tuple', 'set', 'reversed', 'resolve', 'absolute', 'as_posix', 'abspath',
             'realpath', 'fspath'}
COPIES = {'copytree', 'copy', 'copy2', 'move'}  # their result is where they wrote: the second argument
LEAVES = (ast.Constant, ast.Name, ast.expr_context, ast.operator, ast.cmpop, ast.boolop, ast.unaryop)
COMPREHENSIONS = (ast.GeneratorExp, ast.ListComp, ast.SetComp, ast.DictComp)


class RepoPath(str):
    """A path or glob from the repository root; '' is the root."""

    def join(self, other: str) -> 'RepoPath':
        parts = [part for part in self.split('/') if part]
        for part in other.replace('\\', '/').split('/'):
            if part == '..':
                parts = parts[:-1]
            elif part not in ('', '.'):
                parts.append(part)
        return RepoPath('/'.join(parts))


class Table(dict):
    """A dict literal: key -> its values."""


UNPLACED = object()  # built from a repository path by a call this cannot follow


def _paths(values) -> list[RepoPath]:
    return [value for value in values if isinstance(value, RepoPath)]


class Source:
    """One test file. A value is the list of what an expression can be: RepoPath, str, int, tuple (a sequence), Table,
    UNPLACED; [] = unknown, and not from the repository as far as this reads."""

    def __init__(self, root: Path, relative: str, modules: dict[str, list[str]]):
        self.root, self.relative, self.modules = root, relative, modules
        self.tree = ast.parse((root / relative).read_text(encoding='utf-8-sig'))
        self.handed: dict[tuple[str, str], list] = {}  # (function, parameter): what its callers here pass
        self.returned: dict[str, list] = {}  # function -> what it returns or yields
        self.inside = ''
        self.children: dict[ast.AST, list[ast.AST]] = {}  # kept between passes: most of the time goes into walking
        self.imported: dict[str, str] = {}
        self.functions: dict[str, ast.FunctionDef] = {}
        todo = [self.tree]
        while todo:
            node = todo.pop()
            self.children[node] = [one for one in ast.iter_child_nodes(node) if not isinstance(one, LEAVES)]
            todo += self.children[node]
            if isinstance(node, ast.Import):
                self.imported |= {alias.asname or alias.name: alias.name.split('.')[-1] for alias in node.names}
            elif isinstance(node, ast.FunctionDef):
                self.functions[node.name] = node
        self.names: dict[str, list] = {}
        self.scans: list[tuple[int, list]] = []

    def read(self) -> list[tuple[int, list]]:
        """(line, the globs or UNPLACED) of each scan that reaches the repository."""
        for _ in range(5):  # again while a call hands a helper something new; a text built up by recursion never ends
            known = self._learned()
            self.names, self.scans = {}, []
            for node in self.tree.body:
                self._visit(node, self.names)
            if self._learned() == known:
                break
        return [(line, found) for line, found in self.scans if found]

    def _learned(self) -> int:
        return sum(map(len, [*self.handed.values(), *self.returned.values()]))

    # --- statements

    def _visit(self, node: ast.AST, names: dict) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return self._function(node, dict(names))
        if isinstance(node, COMPREHENSIONS):
            names = dict(names)
            for part in node.generators:
                self._visit(part.iter, names)
                self._loop(part.target, part.iter, names)
                for condition in part.ifs:
                    self._visit(condition, names)
            for part in (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,):
                self._visit(part, names)
            return None
        if isinstance(node, (ast.For, ast.AsyncFor)):
            self._loop(node.target, node.iter, names)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                self._bind(target, self.value(node.value, names), names)
        elif isinstance(node, ast.AnnAssign) and node.value:
            self._bind(node.target, self.value(node.value, names), names)
        elif isinstance(node, ast.ImportFrom):
            self._import(node, names)
        elif isinstance(node, ast.Call):
            self._call(node, names)
        elif isinstance(node, (ast.Return, ast.Yield)) and node.value:
            _add(self.returned.setdefault(self.inside, []), self.value(node.value, names))
        for child in self.children.get(node, ()):  # a leaf handed in by _function or a loop has none
            self._visit(child, names)
        return None

    def _function(self, node, names: dict) -> None:
        plain = [*node.args.posonlyargs, *node.args.args]
        for argument in [*plain, *node.args.kwonlyargs]:
            fixture = self.returned.get(argument.arg, ()) if argument.arg in self.functions else ()
            names[argument.arg] = [*self.handed.get((node.name, argument.arg), ()), *fixture]
        defaults = [*zip(plain[::-1], node.args.defaults[::-1]), *zip(node.args.kwonlyargs, node.args.kw_defaults)]
        for argument, default in defaults:
            names[argument.arg] += self.value(default, names) if default else []
        for mark in node.decorator_list:
            self._visit(mark, names)
            if isinstance(mark, ast.Call) and getattr(mark.func, 'attr', '') == 'parametrize' and len(mark.args) > 1:
                asked = [name.strip() for value in self.value(mark.args[0], names) if isinstance(value, str)
                         for name in value.split(',')]
                target = ast.Tuple([ast.Name(name) for name in asked]) if len(asked) > 1 else ast.Name(''.join(asked))
                self._loop(target, mark.args[1], names)
        outer, self.inside = self.inside, node.name
        for child in node.body:
            self._visit(child, names)
        self.inside = outer

    def _bind(self, target: ast.expr, values: list, names: dict) -> None:
        if isinstance(target, ast.Name):
            names[target.id] = values
        elif isinstance(target, (ast.Tuple, ast.List)):
            for index, part in enumerate(target.elts):
                self._bind(part, [one for value in values if isinstance(value, tuple) and len(value) > index
                                  for one in value[index]], names)

    def _loop(self, target: ast.expr, sequence: ast.expr, names: dict) -> None:
        values = self.value(sequence, names)
        self._bind(target, [one for value in values for part in (value if isinstance(value, tuple) else [[value]])
                            for one in part], names)

    def _import(self, node: ast.ImportFrom, names: dict) -> None:
        beside = PurePosixPath(self.relative).parent / f'{node.module}.py'
        if node.module and (self.root / beside).is_file():
            constants = _constants(self.root, beside.as_posix())
            names.update({alias.asname or alias.name: constants[alias.name] for alias in node.names
                          if alias.name in constants})

    def _call(self, node: ast.Call, names: dict) -> None:
        name = _called(node)
        if name in LISTINGS and not (name == 'walk' and _owner(node) == 'ast'):
            self.scans.append((node.lineno, self._listing(node, names)))
        else:
            self._git(node, names)
        if isinstance(node.func, ast.Name) and (function := self.functions.get(name)):
            asked = [argument.arg for argument in [*function.args.posonlyargs, *function.args.args]]
            for argument, part in [*zip(asked, node.args), *((word.arg, word.value) for word in node.keywords)]:
                _add(self.handed.setdefault((name, argument), []), self.value(part, names))

    def _git(self, node: ast.Call, names: dict) -> None:
        """`run(['git', 'ls-files'], cwd=ROOT)`, `run(['git', '-C', ROOT, ...])`, or a helper: `git(ROOT, 'grep')`."""
        words = next((part.elts for part in node.args if isinstance(part, (ast.List, ast.Tuple))), node.args)
        literal = [part.value if isinstance(part, ast.Constant) else None for part in words]
        if 'ls-files' not in literal and 'grep' not in literal:
            return
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'parametrize':  # a list of words, no call of git
            return
        places = [part.value for part in node.keywords if part.arg == 'cwd']
        places += [words[index + 1] for index, word in enumerate(literal[:-1]) if word == '-C']
        here = [RepoPath()] if words is not node.args and not places else []  # no folder named: tests run at the root
        found = [*here, *(one for part in places or node.args for one in _paths(self.value(part, names)))]
        self.scans.append((node.lineno, [place.join('**') for place in found]))

    # --- expressions

    def value(self, node: ast.expr, names: dict) -> list:
        def of(part: ast.expr) -> list:
            return self.value(part, names)
        if isinstance(node, ast.Constant):
            return [node.value] if isinstance(node.value, (str, int)) else []
        if isinstance(node, ast.Name):
            return [RepoPath(self.relative)] if node.id == '__file__' else names.get(node.id, [])
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            return [tuple(of(part.value) if isinstance(part, ast.Starred) else of(part) for part in node.elts)]
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            return self._joined(of(node.left), of(node.right), isinstance(node.op, ast.Div))
        if isinstance(node, ast.JoinedStr):
            parts = [of(part.value if isinstance(part, ast.FormattedValue) else part) for part in node.values]
            texts = ['']
            for pieces in parts:
                texts = [text + str(piece) for text in texts for piece in pieces or ['*']]
            return [RepoPath().join(text) for text in texts] if parts and _paths(parts[0]) else texts
        if isinstance(node, ast.Attribute):
            if node.attr == '__file__' and isinstance(node.value, ast.Name):
                name = self.imported.get(node.value.id, node.value.id)
                return [RepoPath(path) for path in self.modules.get(name, ())]
            return [path.join('..') for path in _paths(of(node.value))] if node.attr == 'parent' else []
        if isinstance(node, ast.Subscript) and getattr(node.value, 'attr', '') == 'parents':
            return [path.join('/'.join(['..'] * (up + 1))) for path in _paths(of(node.value.value))
                    for up in of(node.slice) if isinstance(up, int)]
        if isinstance(node, ast.Dict):
            return [Table({key.value: of(part) for key, part in zip(node.keys, node.values)
                           if isinstance(key, ast.Constant)})]
        if isinstance(node, ast.Subscript):
            return self._item(of(node.value), of(node.slice))
        if isinstance(node, ast.IfExp):
            return of(node.body) + of(node.orelse)
        if isinstance(node, (ast.GeneratorExp, ast.ListComp, ast.SetComp)):
            inner = dict(names)
            for part in node.generators:
                self._loop(part.target, part.iter, inner)
            return self.value(node.elt, inner)
        return self._result(node, names) if isinstance(node, ast.Call) else []

    @staticmethod
    def _item(held: list, keys: list) -> list:
        """What `held[key]` can be; every item when the key is unknown."""
        found = []
        for one in held:
            table = one if isinstance(one, Table) else dict(enumerate(one)) if isinstance(one, tuple) else {}
            known = [key + len(one) if isinstance(key, int) and key < 0 else key for key in keys]
            found += [value for key, values in table.items() if key in known or not known for value in values]
        return found

    @staticmethod
    def _joined(left: list, right: list, slash: bool) -> list:
        if slash:
            tails = [part for part in right if isinstance(part, str)] or ['**']
            return [path.join(tail) for path in _paths(left) for tail in tails] + [UNPLACED] * (UNPLACED in left)
        if any(isinstance(part, tuple) for part in left + right):
            return left + right
        return [type(one)(str(one) + str(two)) for one in left for two in right if isinstance(one, str)]

    def _result(self, node: ast.Call, names: dict) -> list:
        name = _called(node)
        if name in LISTINGS:
            return self._listing(node, names)
        owner = self.value(node.func.value, names) if isinstance(node.func, ast.Attribute) else []
        given = [one for part in node.args for one in self.value(part, names)]
        if name in SAME_PATH:
            return owner or given
        if name == 'joinpath':
            return functools.reduce(lambda left, part: self._joined(left, self.value(part, names), True),
                                    node.args, owner)
        if name == 'dirname':
            return [path.join('..') for path in _paths(given)]
        if name in COPIES and len(node.args) > 1:
            return self.value(node.args[1], names)
        if isinstance(node.func, ast.Name) and self.returned.get(name):
            return self.returned[name]
        return [UNPLACED] if not _paths(owner) and (_paths(given) or UNPLACED in given) else []

    def _listing(self, node: ast.Call, names: dict) -> list:
        name = _called(node)
        plain = isinstance(node.func, ast.Name) or _owner(node) in ('os', 'glob')  # os.walk(path), not path.walk()
        bases = self.value(node.args[0], names) if plain and node.args else (
            self.value(node.func.value, names) if isinstance(node.func, ast.Attribute) else [])
        if plain and name in ('glob', 'iglob'):
            return _paths(bases)
        asked = [] if plain or not node.args else self.value(node.args[0], names)
        asked = [part for part in asked if isinstance(part, str)]
        tails = {'walk': ['**'], 'glob': asked or ['**'], 'rglob': [f'**/{part}' for part in asked or ['*']]}
        placed = [base.join(tail) for base in _paths(bases) for tail in tails.get(name, ['*'])]
        return placed + [UNPLACED] * (UNPLACED in bases)


def _add(known: list, values: list) -> None:
    known += [one for one in values if one not in known]


def _called(node: ast.Call) -> str:
    return node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, 'id', '')


def _owner(node: ast.Call) -> str:
    return getattr(getattr(node.func, 'value', None), 'id', '')


def _constants(root: Path, relative: str, known: dict[tuple[Path, str], dict[str, list]] = {}) -> dict[str, list]:
    """The file's top-level names. `known`: kept between calls, filled first, so two files importing each other end."""
    if (root, relative) not in known:
        names = known[root, relative] = {}
        source = Source(root, relative, {})
        for node in source.tree.body:
            if isinstance(node, (ast.Assign, ast.AnnAssign, ast.ImportFrom)):
                source._visit(node, names)
    return known[root, relative]


def scans(root: Path, relative: str, modules: dict[str, list[str]]) -> list[tuple[int, list]]:
    """`modules`: module name -> the repository files of that name."""
    if not HAS_SCAN.search((root / relative).read_text(encoding='utf-8-sig')):
        return []
    return Source(root, relative, modules).read()
