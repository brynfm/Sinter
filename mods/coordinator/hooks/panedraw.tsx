// The session pane's tree (j116): pane.ts's lines as elements. A job row is a plain Button that opens or closes it.
// `terminal`, in VS Code: Open terminal under the session's heading, where rows coming and going never move it
// (user, 2026-10-16), above why the last one opened none.

import type { ElementTable } from 'claude-code'
import type { PaneLine } from './pane.ts'

type Table = Pick<ElementTable, 'Box' | 'Text' | 'Button'>

export type PaneTerminal = { note: string | null; ask: () => void }

// Headings bold, warnings in the theme's warning colour.
export const drawPane = (table: Table, lines: PaneLine[], toggle: (job: number) => void, terminal: PaneTerminal | null = null) => {
  const { Box, Text, Button } = table
  const text = (line: PaneLine) => (
    <Text bold={line.tone === 'heading'} dimColor={line.tone === 'dim'} color={line.tone === 'warning' ? 'warning' : undefined}
      wrap={line.wrap ? 'wrap' : 'truncate-end'}>{line.text || ' '}</Text>
  )
  // A job row: its short head is the Button, the rest wraps on the rows under it, so a narrow pane cuts nothing (j271).
  const jobRow = (line: PaneLine, job: number) => {
    const head = line.head ?? line.text
    const rest = line.text.slice(head.length).replace(/^ · /, '')
    return (
      <Box key={`job-row-${job}`} flexDirection="column">
        <Button key={`job-${job}`} plain onPress={() => toggle(job)}>{text({ ...line, text: head, wrap: false })}</Button>
        {rest && <Box key={`job-rest-${job}`} paddingLeft={2}>{text({ ...line, text: rest, wrap: true })}</Box>}
      </Box>
    )
  }
  const rows = lines.map((line, index) => line.job === undefined ? <Box key={`line-${index}`}>{text(line)}</Box> : jobRow(line, line.job))
  const at = lines.findIndex(line => line.tone === 'heading') + 1 // the first heading is the session's
  const actions = terminal && (
    <Box key="terminal-row" flexDirection="column" marginY={1}>
      <Button key="terminal" label="Open terminal" hotkey="t" onPress={terminal.ask} />
      {terminal.note && text({ text: terminal.note, tone: 'warning', wrap: true })}
    </Box>
  )
  return <Box flexDirection="column">{rows.slice(0, at)}{actions}{rows.slice(at)}</Box>
}
