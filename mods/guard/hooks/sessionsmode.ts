// G6: `sessions.py mode` is the user's switch (j68, autonomous project mode): a session never runs it, with or without
// the environment sessions.py checks (`CLAUDE_CODE_SESSION_ID`; a stripped env would pass that check). Acts in every
// project. Reads the call's raw text, not the parsed commands: a wrapper, an alias or a quoted `bash -c` still shows
// the words. Showing the mode needs no Bash call (the board shows it), so `mode` alone is refused too.
// `sessions.py --help` and every other verb stay allowed. The handover path stays open: `sessions.py ask --run "<command>"`
// stores the command for the user, so a quoted `--run` value is not read, unless it can run (`$` or a backtick inside
// double quotes). A value this cannot cut out whole stays in the text and is refused.

const SESSIONS_MODE = /sessions\.py\s+mode(\s|$)/
const RUN_VALUE = /--run(?:\s+|=)(?:'[^']*'|"[^"$`]*")/g

export const TERMINAL_ONLY = 'Run it in your own terminal; a session hands it over with sessions.py ask --run "<command>".'

export const sessionsMode = (text: string): string | null =>
  SESSIONS_MODE.test(text.replace(RUN_VALUE, '--run ~')) ? `guard G6: ${TERMINAL_ONLY}` : null
