import { describe, expect, test } from 'claude-code/testing'
import { dataScript, readBoard, type DashboardData } from '../hooks/board.ts'

describe('readBoard', () => {
  test('takes the board from exit 0 and JSON', () => {
    const got = readBoard(0, '{"sessions": [], "day": null}')
    expect('board' in got && got.board.sessions).toEqual([])
  })

  test('a refusal comes back as its error, whatever the exit code', () => {
    expect(readBoard(2, '{"error": "This project is not set up for /sessions."}')).toEqual({
      error: 'This project is not set up for /sessions.',
    })
  })

  test('output that is not a board says so, with the start of what was printed', () => {
    const got = readBoard(1, 'Traceback (most recent call last):')
    expect('error' in got && got.error).toContain('Traceback')
    expect(readBoard(0, '[1, 2]')).toEqual({ error: 'board --json printed something that is not a board' })
  })
})

describe('dataScript', () => {
  const data: DashboardData = {
    board: null,
    error: 'a </script> in the text',
    usage: { fiveHour: null, sevenDay: null },
    mod: { writtenAt: 'w', nextTickAt: 'n', lastWake: null, holdUntil: null, log: [] },
  }

  test('assigns the data to window.__BOARD__ for a file:// page to load', () => {
    const script = dataScript(data)
    expect(script.startsWith('window.__BOARD__ = {')).toBe(true)
    expect(script.endsWith(';\n')).toBe(true)
  })

  test('no text in the data can close the script tag early', () => {
    const script = dataScript(data)
    expect(script.includes('</script>')).toBe(false)
    expect(JSON.parse(script.slice('window.__BOARD__ = '.length, -2)).error).toBe('a </script> in the text')
  })
})
