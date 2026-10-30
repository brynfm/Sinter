"""Collect every Bash and PowerShell command from this project's transcripts into a TS module for the guard's
corpus check (design §8). Writes the module outside the repo; prints counts."""
import glob
import json
import os
import sys

if len(sys.argv) != 3:
    sys.exit('usage: extract_corpus.py <out.ts> <transcripts folder>')
out = sys.argv[1]
root = sys.argv[2]
seen = {}
files = glob.glob(os.path.join(root, '**', '*.jsonl'), recursive=True)
for path in files:
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                if '"tool_use"' not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                content = (row.get('message') or {}).get('content')
                if not isinstance(content, list):
                    continue
                for block in content:
                    if not isinstance(block, dict) or block.get('type') != 'tool_use':
                        continue
                    name = block.get('name')
                    if name not in ('Bash', 'PowerShell'):
                        continue
                    command = (block.get('input') or {}).get('command')
                    if isinstance(command, str) and command.strip():
                        seen.setdefault((command, 'bash' if name == 'Bash' else 'powershell'), True)
    except OSError:
        continue
rows = [[c, s] for (c, s) in seen]
with open(out, 'w', encoding='utf-8', newline='\n') as f:
    f.write('export const CORPUS: [string, "bash" | "powershell"][] = ')
    json.dump(rows, f, ensure_ascii=True)
    f.write('\n')
print(f'{len(files)} transcripts, {len(rows)} distinct commands, {os.path.getsize(out) // 1024} KiB')
