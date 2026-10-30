// j631 D4: the user's answer from the phone is recorded by the coordinator's own conversation alone (`sessions.py ask
// --for S --answer ID --text WORDS`). A subagent carries its session's identity, so sessions.py cannot tell it apart:
// its call is refused here, before it runs. Pure; register.ts denies on it. A word match on the command: it stops a
// slip, not a determined caller (an argv built in `python -c`, a script file, or no mod at all get past); the rule
// itself is remote.md's "never from an agent".

import { SESSIONS_TOOL } from './sessionstool.ts'

export const AGENT_ANSWER_DENY = "Only the coordinator's own conversation records the user's answer: tell your caller."

// An option word: `--answer`, `--answer=a3`, or a prefix argparse takes (`--ans`).
const isOption = (word: string, option: string) => {
  const name = word.split('=')[0]
  return name.length > 2 && option.startsWith(name)
}

export const answersByAgent = (e: { tool: string; agentId?: string; command?: unknown; args?: unknown }): boolean => {
  if (e.agentId === undefined) return false
  let words: string[]
  if ((e.tool === 'Bash' || e.tool === 'PowerShell') && typeof e.command === 'string')
    words = e.command.split(/\s+/).map(word => word.replace(/^["']|["']$/g, ''))
  else if (e.tool === SESSIONS_TOOL && Array.isArray(e.args))
    words = e.args.filter((word): word is string => typeof word === 'string')
  else return false
  return words.includes('ask') && words.some(w => isOption(w, '--answer')) && words.some(w => isOption(w, '--text'))
}
