// j296 D1: the git commands the owner typed in this window, as keys G4 compares a call's git commands with (rules.ts
// typedGitKeys). Pure. Only a line that is commands alone counts: each line read on its own (a pasted refusal's or a
// quote's apostrophes cannot reach the next), read for certain, no substitution (`$(`, backticks, `<(`), and every
// command on it git or a folder change. Prose with a command in it, a command in quotes or under `bash -c`: no key.

import { CD } from './folders.ts'
import { cmdName, parse, type Shell, type Where } from './shell.ts'
import { typedGitKeys } from './rules.ts'

const SUBSTITUTION = /`|\$\(|[<>]\(/

export const typedKeys = (text: string, shell: Shell, where: Where): string[] => {
  const keys: string[] = []
  for (const line of text.split(/\r?\n/)) {
    if (line.trim() === '' || SUBSTITUTION.test(line)) continue
    const parsed = parse(line, shell, where)
    if (parsed.uncertain || parsed.commands.length === 0) continue
    const names = parsed.commands.map(cmd => cmdName(cmd.argv[0]))
    if (!names.every(name => name === 'git' || CD[shell].has(name))) continue
    for (const key of typedGitKeys(parsed)) if (!keys.includes(key)) keys.push(key)
  }
  return keys
}
