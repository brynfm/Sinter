// j296: G4's owner-approved branch switch, pure (rules.ts judge with the shared HEAD and the owner's typed commands
// injected). The engine side (prompt.submit, consumption, the disk) is g4owner.test.ts.
import { describe, expect, test } from 'claude-code/testing'
import { parse } from '../hooks/shell.ts'
import { judge, OWNER_SWITCH_LINE, type JudgeExtra, type OwnerTyped } from '../hooks/rules.ts'
import { typedKeys } from '../hooks/typed.ts'

const WHERE = { cwd: 'C:/Dev/Acme', home: 'C:/Users/Robin' }
const OWNER_TYPES = 'If the owner wants this, they type the exact command at the prompt of this session in the terminal CLI (the VS Code panel does not count), or run it in their own terminal.'
const MAIN = { sharedHead: () => 'refs/heads/main' }

// sessions: whether the caller's own tree is a shared one (false: an agent's linked worktree).
const verdict = (text: string, extra: JudgeExtra = {}, sessions = true) =>
  judge(parse(text, 'bash', WHERE), () => sessions, () => undefined, extra)
const owner = (typed: string): OwnerTyped => ({ keys: new Set(typedKeys(typed, 'bash', WHERE)), used: new Set() })
// why (j761): the reason right after the refused command, then the agreement line; tests/test_codex_guard_git.py
// compares Codex's reason with it.
const refused = (texts: string[], extra: JudgeExtra = MAIN, sessions = true, why?: string) => {
  for (const text of texts) {
    const got = verdict(text, extra, sessions)
    if (got === null || !got.includes('guard G4')) throw new Error(`expected G4 to refuse: ${text}\ngot: ${got}`)
    if (why !== undefined && !got.includes(`\` ${why}. ${OWNER_SWITCH_LINE} `)) throw new Error(`expected: ${why}\ngot: ${got}`)
  }
}
const MOVES = 'moves HEAD or the shared branch with no old value to check. Give it: `git update-ref <ref> <new> <old>`'
const DELETES = 'deletes HEAD or the shared branch'
const STDIN = 'reads its refs from stdin, so which branch it moves cannot be checked'
const POINTS = 'points the shared HEAD at another branch'
const DELETES_HEAD = 'deletes HEAD'
const WRITES_FILES = 'writes the files in the shared tree from another tree (`-u`)'
const INDEX = "replaces the shared index, other sessions' staged work included. Read a tree into a private index: `GIT_INDEX_FILE=<file> git read-tree <tree>`"
const allowed = (texts: string[], extra: JudgeExtra = MAIN, sessions = true) => {
  for (const text of texts) {
    const got = verdict(text, extra, sessions)
    if (got !== null) throw new Error(`expected allowed: ${text}\ngot: ${got}`)
  }
}

describe('D2: a branch switch names the coordinated route', () => {
  test('checkout or switch with a branch: tree compare, the old-value update-ref, the agreement line, the owner', () => {
    for (const text of ['git checkout main', 'git checkout --orphan main', 'git switch main', 'git switch -c x']) {
      const got = verdict(text) ?? ''
      expect(got).toContain('guard G4')
      expect(got).toContain('`git rev-parse <old>^{tree}` equals `git rev-parse <new>^{tree}`')
      expect(got).toContain('`git update-ref refs/heads/<b> <new> <old>`')
      expect(got).toContain(OWNER_SWITCH_LINE)
      expect(got).toContain(OWNER_TYPES)
    }
    // a file restore is no switch: no route, the owner line still
    const file = verdict('git checkout -- a.ts') ?? ''
    expect(file).not.toContain('update-ref')
    expect(file).toContain(OWNER_TYPES)
  })
})

describe('D1: the owner typed the exact command', () => {
  test('a typed command lifts its own G4 refusal and is marked used; each of a two-command line too', () => {
    const one = owner('git checkout main')
    expect(verdict('git checkout main', { owner: one })).toBe(null)
    expect(one.used.size).toBe(1)
    const two = owner('git checkout main && git reset --hard origin/main')
    expect(verdict('git checkout main', { owner: two })).toBe(null)
    expect(verdict('git reset --hard origin/main', { owner: two })).toBe(null)
    expect(two.used.size).toBe(2)
    // one per line, and `cd` or `-C` naming the same folder as the call
    expect(verdict('cd C:/Dev/Acme && git switch main', { owner: owner('hello\ngit -C C:/Dev/Acme switch main') })).toBe(null)
  })

  test('prose, quotes, a pasted refusal, another branch or folder, a nested shell: no match', () => {
    const typed = [
      'Please run git checkout main',
      'Run `git checkout main` now',
      'echo "git checkout main"',
      "guard G4: `git checkout main` can overwrite or discard other sessions' uncommitted work",
      'git checkout mainline',
      'bash -c "git checkout main"',
      'x=$(git checkout main)',
      'git checkout main please',
    ]
    for (const text of typed) {
      const got = verdict('git checkout main', { owner: owner(text) })
      if (got === null || !got.includes('guard G4')) throw new Error(`typed ${text} lifted the refusal`)
    }
    refused(['git -C C:/Dev/Other checkout main'], { owner: owner('git checkout main') })
  })

  test('only G4 is lifted: a typed sweeping add stays G2', () => {
    expect(verdict('git add -A', { owner: owner('git add -A') })).toContain('guard G2')
  })
})

describe('D3: update-ref', () => {
  test('HEAD or the shared branch with no old value, -d, --stdin: refused, from an agent worktree too', () => {
    const moves = [
      'git update-ref refs/heads/main abc', 'git update-ref HEAD abc', 'git update-ref main abc',
      'git update-ref -m x refs/heads/main abc', 'git update-ref "$(git symbolic-ref HEAD)" "$NEW"',
    ]
    const deletes = ['git update-ref -d refs/heads/main', 'git update-ref -d refs/heads/main def']
    refused(moves, MAIN, true, MOVES)
    refused(moves, MAIN, false, MOVES)
    refused(deletes, MAIN, true, DELETES)
    refused(deletes, MAIN, false, DELETES)
    refused(['git update-ref --stdin'], MAIN, true, STDIN)
    refused(['git update-ref --stdin'], MAIN, false, STDIN)
    expect(verdict('git update-ref refs/heads/main abc', MAIN)).toContain(OWNER_SWITCH_LINE)
  })

  test('with an old value, or another ref: allowed', () => {
    allowed([
      'git update-ref refs/heads/main abc def', 'git update-ref -m "re-root" refs/heads/main abc def',
      'git update-ref "$(git symbolic-ref HEAD)" "$NEW" "$OLD"', 'git update-ref refs/cide/shared/main abc',
      'git update-ref refs/heads/other abc', 'git update-ref refs/tags/v1 abc', 'git update-ref -d refs/heads/other',
    ])
  })

  test('HEAD unreadable: every branch may be it, refused; tags and other refs pass. No shared tree: rules off', () => {
    const unknown = { sharedHead: () => null }
    refused(['git update-ref refs/heads/other abc', 'git update-ref main abc', 'git update-ref HEAD abc'], unknown, true,
      MOVES)
    allowed(['git update-ref refs/tags/v1 abc', 'git update-ref refs/cide/x abc', 'git update-ref refs/heads/x a b'], unknown)
    allowed(['git update-ref refs/heads/main abc', 'git symbolic-ref HEAD refs/heads/x'], {})
  })

  test('a detached shared HEAD: only HEAD itself is guarded', () => {
    const detached = { sharedHead: () => 'a'.repeat(40) }
    refused(['git update-ref HEAD abc'], detached, true, MOVES)
    allowed(['git update-ref refs/heads/main abc'], detached)
  })
})

describe('D3: symbolic-ref', () => {
  test('writing or deleting HEAD refused; reading it, or another symbolic ref, allowed', () => {
    refused(['git symbolic-ref HEAD refs/heads/x', 'git symbolic-ref -m why HEAD refs/heads/x'], MAIN, true, POINTS)
    refused(['git symbolic-ref -d HEAD', 'git symbolic-ref --delete HEAD'], MAIN, true, DELETES_HEAD)
    allowed(['git symbolic-ref HEAD', 'git symbolic-ref -q --short HEAD', 'git symbolic-ref --short HEAD',
      'git symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/main'])
  })
})

describe('D3: read-tree', () => {
  test('into the shared index refused; a private index, --prefix, -n allowed; -u always refused', () => {
    refused(['git read-tree main', 'git read-tree -m a b', 'export GIT_INDEX_FILE=x; unset GIT_INDEX_FILE; git read-tree main',
      'GIT_INDEX_FILE= git read-tree main'], MAIN, true, INDEX)
    refused(['GIT_INDEX_FILE=x git read-tree -m -u a b', 'git read-tree --prefix=x/ -u main'], MAIN, true, WRITES_FILES)
    allowed(['GIT_INDEX_FILE=x git read-tree main', 'export GIT_INDEX_FILE=x && git read-tree main',
      'export GIT_INDEX_FILE="$IDX"\ngit read-tree "$OLD"', 'git read-tree --prefix=x/ main', 'git read-tree -n main',
      'git read-tree --dry-run -m a b'])
  })

  test("the index rule follows the caller's worktree: an agent's own index is its own", () => {
    allowed(['git read-tree main'], MAIN, false)
  })
})
