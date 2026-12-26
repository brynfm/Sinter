// j631 D4: the user's answer, relayed, is recorded by the coordinator's own conversation alone (`sessions.py ask
// --for S --answer ID --text WORDS`), and so is its own choice for the user (`--decide ID`). A subagent carries its
// session's identity, so sessions.py cannot tell it apart: its call is refused here, before it runs. Pure; register.ts
// denies on it. A word match on the command: it stops a slip, not a determined caller (an argv built in `python -c`, a
// script file, or no mod at all get past); the rule itself is remote.md's and decide.md's "never from an agent".

import { SESSIONS_TOOL, isShellTool } from './sessionstool.ts'

export const AGENT_ANSWER_DENY = "Only the coordinator's own conversation records the user's answer or decides for the user: tell your caller."

// An option word: `--answer`, `--answer=a3`, or a prefix argparse takes (`--ans`).
const isOption = (word: string, option: string) => {
  const name = word.split('=')[0]
  return name.length > 2 && option.startsWith(name)
}

export const answersByAgent = (e: { tool: string; agentId?: string; command?: unknown; args?: unknown }): boolean => {
  if (e.agentId === undefined) return false
  let words: string[]
  if (isShellTool(e.tool) && typeof e.command === 'string')
    words = e.command.split(/\s+/).map(word => word.replace(/^["']|["']$/g, ''))
  else if (e.tool === SESSIONS_TOOL && Array.isArray(e.args))
    words = e.args.filter((word): word is string => typeof word === 'string')
  else return false
  const has = (option: string) => words.some(word => isOption(word, option))
  return words.includes('ask') && (has('--decide') || (has('--answer') && has('--text')))
}

// j377 I1: `spoke --typed` stamps the user's typed prompt; a relayed answer's board line then ages off once shown. The
// mod runs it on the prompt (person.ts runSpoke: a process, no tool call); a model running it, main loop or subagent,
// could stamp its own relayed line seen: refused here. The same word match: a slip stopped, not a determined caller.
export const SPOKE_DENY = "Only the coordinator mod runs sessions.py spoke, on the user's typed prompt: never from a tool call."

const isSessionsScript = (word: string) => /(^|[\\/])sessions\.py$/.test(word)

// The command after each `sessions.py` word (its first non-option word), or the sessions tool's first argument.
export const runsSpoke = (e: { tool: string; command?: unknown; args?: unknown }): boolean => {
  const commandAfter = (words: string[]) => words.find(word => !word.startsWith('-'))
  if (isShellTool(e.tool) && typeof e.command === 'string') {
    const words = e.command.split(/\s+/).map(word => word.replace(/^["'(]+|["';&|)]+$/g, ''))
    return words.some((word, at) => isSessionsScript(word) && commandAfter(words.slice(at + 1)) === 'spoke')
  }
  if (e.tool === SESSIONS_TOOL && Array.isArray(e.args))
    return commandAfter(e.args.filter((word): word is string => typeof word === 'string')) === 'spoke'
  return false
}
