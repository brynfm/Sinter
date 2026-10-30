"""Split the corpus module into chunks under the test kit's 1 MiB module limit, and write the corpus test that
imports them all. Args: corpus.ts, output folder (inside the guard's tests)."""
import json
import os
import sys

src, out = sys.argv[1], sys.argv[2]
text = open(src, encoding='utf-8').read()
rows = json.loads(text[text.index('=') + 1:])
os.makedirs(out, exist_ok=True)
chunks, cur, size = [], [], 0
for row in rows:
    n = len(json.dumps(row, ensure_ascii=True))
    if n > 200_000:
        continue
    if size + n > 900_000 and cur:
        chunks.append(cur)
        cur, size = [], 0
    cur.append(row)
    size += n + 1
if cur:
    chunks.append(cur)
for i, chunk in enumerate(chunks):
    with open(os.path.join(out, f'c{i:02d}.ts'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('export const C: [string, "bash" | "powershell"][] = ')
        json.dump(chunk, f, ensure_ascii=True)
        f.write('\n')
imports = '\n'.join(f"import {{ C as C{i:02d} }} from './c{i:02d}.ts'" for i in range(len(chunks)))
names = ', '.join(f'...C{i:02d}' for i in range(len(chunks)))
home = os.path.expanduser('~').replace(os.sep, '/')  # the guard judges paths under the corpus owner's home
test = f"""import {{ test }} from 'claude-code/testing'
import {{ parse }} from '../../hooks/shell.ts'
import {{ judge }} from '../../hooks/rules.ts'
{imports}

const CORPUS: [string, 'bash' | 'powershell'][] = [{names}]

test('corpus', {{ timeoutMs: 600000 }}, () => {{
  const byRule = new Map<string, string[]>()
  const errors: string[] = []
  let uncertain = 0
  for (const [command, shell] of CORPUS) {{
    try {{
      const parsed = parse(command, shell, {{ cwd: 'C:/Dev/Project', home: '{home}' }})
      if (parsed.uncertain) uncertain++
      const d = judge(parsed, dir => /^C:\\/Dev\\/Project(\\/|$)/i.test(dir))
      if (d) {{
        const rule = d.slice(0, 8)
        byRule.set(rule, [...(byRule.get(rule) ?? []), `[${{shell}}] ${{command.replace(/\\s+/g, ' ').slice(0, 220)}}`])
      }}
    }} catch (e) {{
      errors.push(`${{String(e).slice(0, 100)}} :: ${{command.slice(0, 120)}}`)
    }}
  }}
  const lines = [`total ${{CORPUS.length}}, uncertain ${{uncertain}}, errors ${{errors.length}}`]
  for (const [rule, list] of byRule) {{
    lines.push(`== ${{rule}} ${{list.length}}`)
    lines.push(...list)
  }}
  lines.push('== errors', ...errors.slice(0, 30))
  throw new Error(lines.join('\\n'))
}})
"""
with open(os.path.join(out, 'corpus.test.ts'), 'w', encoding='utf-8', newline='\n') as f:
    f.write(test)
print(f'{len(rows)} rows, {len(chunks)} chunks')
