"""How a file of an outside package is read, by its ending."""
from __future__ import annotations

CODE = {'js', 'mjs', 'cjs', 'jsx', 'ts', 'tsx', 'mts', 'cts', 'py', 'pyi', 'pyw', 'pth', 'sh', 'bash', 'zsh', 'ksh', 'fish',
        'ps1', 'psm1', 'psd1', 'bat', 'cmd', 'vbs', 'rb', 'lua', 'pl', 'php', 'go', 'rs', 'c', 'h', 'cc', 'cpp', 'hpp', 'cs',
        'java', 'kt', 'swift', 'scala', 'dart', 'html', 'htm', 'xhtml', 'css', 'scss', 'less', 'json', 'jsonc', 'json5',
        'toml', 'yaml', 'yml', 'cfg', 'conf', 'ini', 'xml', 'xsd', 'vue', 'svelte', 'lock', 'gyp', 'gypi', 'mk', 'cmake',
        'makefile', 'dockerfile', 'map', 'sql'}
PYTHON = {'py', 'pyi', 'pyw'}
SCRIPT = {'js', 'mjs', 'cjs', 'jsx', 'ts', 'tsx', 'mts', 'cts'}
STYLE = {'css', 'scss', 'less'}
SHELL = {'sh', 'bash', 'zsh', 'ksh', 'fish', 'ps1', 'psm1', 'bat', 'cmd', 'mk', 'makefile', 'dockerfile'}
TEXT = {'md', 'markdown', 'txt', 'rst', 'adoc', 'csv', 'tsv', 'license', 'licence', 'notice', 'copying', 'authors',
        'metadata', 'gitignore', 'gitattributes', 'gitkeep'}
SETTINGS = {'yaml', 'yml', 'toml', 'jsonc', 'json5', 'cfg', 'conf', 'ini'}  # code that an agent is sent to read as well
ASSETS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'ico', 'woff', 'woff2', 'ttf', 'otf'}  # every new one is security's
NOT_READ_AS_CODE = {*ASSETS, *TEXT, 'dat', 'bin'}  # a program under such an ending meets no code rule
