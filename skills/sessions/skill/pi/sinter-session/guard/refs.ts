// G4 plumbing (j296 spec D3): `update-ref`, `symbolic-ref`, `read-tree` move the shared branch or replace the shared
// index under other sessions' work; j761: `branch -m/-M` renames it. Pure: each rule returns why it refuses (rules.ts
// writes the G4 text) or null. Refs are shared by every worktree of a repository: the ref rules compare against the
// shared tree's HEAD (`SharedHead`, read by command.ts), whichever worktree runs the command. The index rule follows
// the caller's worktree (rules.ts). Python port: harness/antigravity/guard_git_refs.py (same texts).

import type { Command } from './shell.ts'

// The shared tree's HEAD: a ref (`refs/heads/main`), a commit id when detached; null = a shared tree whose HEAD cannot
// be read (refuse); undefined = no shared tree set up for /sessions here (rules off).
export type SharedHead = string | null | undefined

export const REF_SUBS: readonly string[] = ['update-ref', 'symbolic-ref', 'branch']

const unknownWord = (word: string) => /[$`]/.test(word) // an expansion: may name anything, the current branch too
const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase() // Windows loose refs ignore case

// Whether `ref` may name HEAD or the branch the shared HEAD names. HEAD unknown: any branch might be it.
const namesCurrent = (ref: string, head: string | null): boolean => {
  if (unknownWord(ref) || same(ref, 'HEAD')) return true
  if (head === null) return /^refs\/heads\//i.test(ref) || !ref.includes('/')
  return head.startsWith('refs/') && (same(ref, head) || same(`refs/heads/${ref}`, head))
}

// The words that are not options. A short cluster is read letter by letter (`-dm x` = `-d -m x`); `m` takes the rest
// of its cluster, or the next word, as its value.
const positionals = (args: string[], flags: Set<string>): string[] => {
  const words: string[] = []
  for (let i = 0; i < args.length; i++) {
    const x = args[i]
    if (x.startsWith('--')) flags.add(x)
    else if (x.startsWith('-') && x.length > 1) {
      for (let j = 1; j < x.length; j++) {
        if (x[j] === 'm') {
          if (j === x.length - 1) i++
          break
        }
        flags.add(`-${x[j]}`)
      }
    } else words.push(x)
  }
  return words
}

// A long option as git's parse-options reads it: the exact name, `no-<name>` of a negatable one, or a unique prefix of
// either. undefined: unknown or ambiguous (git refuses the call). joined: its value is `=`-joined.
type LongOption = { name: string; negated: boolean; joined: boolean }
const longOption = (word: string, names: readonly string[], negatable: readonly string[]): LongOption | undefined => {
  const given = word.slice(2).split('=')[0]
  const all = [
    ...names.map(name => ({ name, negated: false, spelled: name })),
    ...negatable.map(name => ({ name, negated: true, spelled: `no-${name}` })),
  ]
  const exact = all.filter(option => option.spelled === given)
  const found = exact.length > 0 ? exact : all.filter(option => option.spelled.startsWith(given))
  if (given === '' || found.length !== 1) return undefined
  return { name: found[0].name, negated: found[0].negated, joined: word.includes('=') }
}

// D3: no old value to check = the branch can move from under every session; `-d` and `--stdin` (target unreadable) too.
// `update-ref <ref> NEW OLD` is compare-and-swap: the shared-file commit block, D2's re-root. callerShared: the caller
// runs in the shared tree itself (its current branch is the shared one), for `branch -m <new>`.
export const refRule = (sub: string, args: string[], head: SharedHead, callerShared = false): string | null => {
  if (head === undefined) return null
  if (sub === 'branch') return branchRule(args, head, callerShared)
  const flags = new Set<string>()
  const words = positionals(args, flags)
  if (sub === 'update-ref') {
    if (flags.has('--stdin')) return 'reads its refs from stdin, so which branch it moves cannot be checked'
    const [ref] = words
    if (ref === undefined || !namesCurrent(ref, head)) return null
    if (flags.has('-d')) return 'deletes HEAD or the shared branch'
    if (words.length >= 3) return null
    return 'moves HEAD or the shared branch with no old value to check. Give it: `git update-ref <ref> <new> <old>`'
  }
  const [name] = words
  if (name === undefined || !(unknownWord(name) || same(name, 'HEAD'))) return null
  if (flags.has('-d') || flags.has('--delete')) return 'deletes HEAD'
  return words.length >= 2 ? 'points the shared HEAD at another branch' : null
}

// j761: git itself refuses `branch -f/-d/-D` of a branch any worktree has checked out, and `-M/-C` onto one, but lets
// `-m/-M` rename it: the shared tree's HEAD follows to the new name (evidence: docs/evidence/
// j761-git-branch-shared-2026-12-19.md). Rename only; `-c/-C` copies leave the branch where it is. Two words: the
// first is renamed, judged against the shared HEAD from any worktree; one word renames the caller's current branch,
// the shared one when the caller is the shared tree. `--sort` and `--format` take a word and mix with a rename (git
// 2.51 `git branch -h`); the other value options switch git to list or upstream mode, which refuses a rename.
const BRANCH_LONG = [
  'verbose', 'quiet', 'track', 'set-upstream-to', 'unset-upstream', 'color', 'remotes', 'contains', 'no-contains',
  'abbrev', 'all', 'delete', 'move', 'omit-empty', 'copy', 'list', 'show-current', 'create-reflog', 'edit-description',
  'force', 'merged', 'no-merged', 'column', 'sort', 'points-at', 'ignore-case', 'recurse-submodules', 'format',
]
const BRANCH_NEGATABLE = [
  'verbose', 'quiet', 'track', 'set-upstream-to', 'unset-upstream', 'color', 'abbrev', 'delete', 'move', 'omit-empty',
  'copy', 'list', 'show-current', 'create-reflog', 'edit-description', 'force', 'column', 'sort', 'points-at',
  'ignore-case', 'recurse-submodules', 'format',
]
const RENAMES = 'renames the shared branch; git points the shared HEAD at the new name, under every session in the shared tree'
const branchRule = (args: string[], head: string | null, callerShared: boolean): string | null => {
  let rename = false
  const words: string[] = []
  for (let i = 0; i < args.length; i++) {
    const x = args[i]
    if (x === '--') {
      words.push(...args.slice(i + 1))
      break
    }
    if (x.startsWith('--')) {
      const option = longOption(x, BRANCH_LONG, BRANCH_NEGATABLE)
      if (option?.name === 'move' && !option.negated) rename = true
      if (option && !option.negated && !option.joined && ['sort', 'format'].includes(option.name)) i++ // its value
    } else if (x.startsWith('-') && x.length > 1) {
      for (const letter of x.slice(1)) {
        if (letter === 'u') break // `-u<upstream>`: the rest is its value
        if (letter === 'm' || letter === 'M') rename = true
      }
    } else words.push(x)
  }
  if (!rename) return null
  if (words.length >= 2) return namesCurrent(words[0], head) ? RENAMES : null
  const current = head === null || head.startsWith('refs/') // detached: git has no branch to rename
  return words.length === 1 && callerShared && current ? RENAMES : null
}

// GIT_INDEX_FILE as the call sets it: `export`/`declare`/`typeset`, `unset`, PowerShell `$env:X = v` last for the rest
// of the call (into `line`); a bash prefix (`X=v cmd`) reaches only its own command. Empty = unset.
const INDEX = /^GIT_INDEX_FILE=(.*)$/i
export type IndexLine = { set: boolean }
export const privateIndex = (cmd: Command, line: IndexLine): boolean => {
  const [first, ...rest] = cmd.argv
  const assigned = (words: readonly string[]) => {
    for (const word of words) {
      const value = INDEX.exec(word)
      if (value) line.set = value[1] !== ''
      else if (/^GIT_INDEX_FILE$/i.test(word)) line.set = true // `export X` after a bare `X=v` (which the parse drops)
    }
  }
  if (['export', 'declare', 'typeset'].includes(first)) assigned(rest.filter(word => !word.startsWith('-')))
  else if (first === 'unset' && rest.some(word => /^GIT_INDEX_FILE$/i.test(word))) line.set = false
  else if (/^\$env:/i.test(first)) assigned([first.slice(5)])
  if (cmd.shell === 'powershell') assigned(cmd.env ?? [])
  return line.set || (cmd.shell === 'bash' && (cmd.env ?? []).some(word => (INDEX.exec(word)?.[1] ?? '') !== ''))
}

// j761: read-tree's options in order, as git 2.51 `git read-tree -h` lists them: clusters read letter by letter, the
// value of `--index-output`, `--prefix`, `--exclude-per-directory` (or a unique prefix) skipped, `--no-dry-run` cancels
// `-n`, `--` ends them. A dry run only when that is the final state and no option was unknown.
// Codex: guard_git_refs.py.
const READ_TREE_LONG = [
  'index-output', 'empty', 'verbose', 'trivial', 'aggressive', 'reset', 'prefix', 'exclude-per-directory', 'dry-run',
  'sparse-checkout', 'no-sparse-checkout', 'debug-unpack', 'recurse-submodules', 'quiet',
]
const READ_TREE_NEGATABLE = [
  'empty', 'verbose', 'trivial', 'aggressive', 'reset', 'dry-run', 'debug-unpack', 'recurse-submodules', 'quiet',
]
const READ_TREE_VALUES = ['index-output', 'prefix', 'exclude-per-directory']
export type ReadTreeOptions = { dryRun: boolean; update: boolean; merge: boolean; reset: boolean; prefix: boolean }
export const readTreeOptions = (args: string[]): ReadTreeOptions => {
  const read = { dryRun: false, update: false, merge: false, reset: false, prefix: false }
  let unsure = false
  for (let i = 0; i < args.length; i++) {
    const x = args[i]
    if (x === '--') break
    if (x.startsWith('--')) {
      const option = longOption(x, READ_TREE_LONG, READ_TREE_NEGATABLE)
      if (option === undefined) {
        unsure = true
        continue
      }
      if (READ_TREE_VALUES.includes(option.name) && !option.joined) i++
      if (option.name === 'dry-run') read.dryRun = !option.negated
      else if (option.name === 'reset') read.reset = !option.negated
      else if (option.name === 'prefix') read.prefix = true
    } else if (x.startsWith('-') && x.length > 1) {
      for (const letter of x.slice(1)) {
        if (letter === 'n') read.dryRun = true
        else if (letter === 'u') read.update = true
        else if (letter === 'm') read.merge = true
        else if (!'viq'.includes(letter)) unsure = true
      }
    }
  }
  return { ...read, dryRun: read.dryRun && !unsure }
}

// D3: `read-tree` writes the shared index unless a private GIT_INDEX_FILE is set (the shared-file commit block),
// `--prefix` adds under a folder, or `-n` only tries. `-u` also writes the files: refused whatever the index.
export const readTreeRule = (args: string[], ownIndex: boolean): string | null => {
  const read = readTreeOptions(args)
  if (read.dryRun) return null
  if (read.update) return 'writes the files in the shared tree from another tree (`-u`)'
  if (ownIndex || read.prefix) return null
  return 'replaces the shared index, other sessions\' staged work included. Read a tree into a private index: ' +
    '`GIT_INDEX_FILE=<file> git read-tree <tree>`'
}
