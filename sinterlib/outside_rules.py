r"""The red-flag rules: what in an outside package's change a person or a reader must look at.

They decide who looks, security or a reader, never whether anybody does. Upstream text is hostile: every repeat that can
start at many places in a line is bounded, and nothing nests repeats, so a line of any length costs linear time. Two
repeats have no bound: their match ends where the next one can start.
Patterns run over whole texts: `\s` may cross a line end, which catches a call broken over two lines.
"""
from __future__ import annotations

import re
from typing import NamedTuple

from sinterlib.outside_kinds import NOT_READ_AS_CODE, PYTHON, SCRIPT, STYLE, TEXT
from sinterlib.outside_names import HIDDEN_LETTERS

F = re.IGNORECASE
M = re.MULTILINE


class Rule(NamedTuple):
    name: str
    where: str  # code | shell | text | any | manifest | path (the file's own path) |
    # plugin-path (that, of a source that is a plugin)
    pattern: re.Pattern
    only: frozenset[str] = frozenset()  # endings it is for, '' = one nobody listed; empty = all
    never: frozenset[str] = frozenset()

    def reads(self, ending: str) -> bool:
        return (not self.only or ending in self.only) and ending not in self.never


def _any(*parts: str, flags: int = 0) -> re.Pattern:
    return re.compile('|'.join(parts), flags | M)


DOT = r'''\s{0,9}(?:\?\.\[?|\.|\[)\s{0,9}['"`]?'''  # a member: `.x`, `?.x`, `['x']`
GAP = r'''['",\s]{1,9}'''  # between a command's words, as shell text or as an argument list
BARE = r'(?<![.\w$])'  # a name that is not a member of something else
SECRET = r'(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PASSPHRASE|CREDENTIAL)'
DOWNLOAD = (r'(?:\bcurl\b|\bwget\b|\biwr\b|\birm\b|Invoke-WebRequest|Invoke-RestMethod|DownloadString|DownloadFile|'
            r'Start-BitsTransfer)')
SHELL = r'(?:(?:ba|z|da|k|fi|a)?sh|pwsh|powershell|python[\d.]{0,5}|node|deno|bun|perl|ruby|php|iex|Invoke-Expression)'
ENV_OBJECT = rf'(?:\bprocess{DOT}env\b|\bimport\.meta\.env\b|\bBun\.env\b)'
# A path to a file no code rule reads; `x.md.js` and `x.bin/` are others.
ENDING = re.compile(rf'[./\\](?:{"|".join(sorted(NOT_READ_AS_CODE))})(?!\.?[\w-]|/|\\\w)', F)
WORDS = r'''[\s*_`"']{1,9}'''  # between words of prose, markdown emphasis and line ends included

# A host, wherever it stands in code: a program can read its own comments, a tool those of a file it runs.
HOST = _any(
    r'\b(?:https?|wss?|s?ftps?|ssh|git|tcp|udp|ldaps?|smtps?|redis|mongodb|postgres(?:ql)?)(?:\+\w{1,9})?:(?:\\{0,2}/){2}',
    r'\bhttps?:[\\/]{1,4}[\w\[]',  # a browser reads https:/x and https:\\x as https://x
    r'''['"`(=]//[\w-]{1,63}(?:\.[\w-]{1,63}){1,9}''',
    r'''['"`@](?:[\w-]{1,63}\.){1,9}(?:com|net|org|io|dev|xyz|info|cloud|example|top|ru|cn)(?=['"`:/])''', flags=F)

# The one address no program fetches: the name of the svg namespace, whole, where a namespace is given or kept.
INERT_ADDRESS = re.compile(
    r'(?:\bxmlns\s{0,3}=\s{0,3}|\bcreateElementNS\s?\(\s{0,3}|\b(?:const|let|var)\s{1,3}[\w$]{1,40}\s{0,3}=\s{0,3})'
    r'''\\?(["'`])(?P<address>http://www\.w3\.org/2000/svg)\\?\1''')
NETWORK = _any(
    r'\burlopen\b|\burllib\w{0,9}\b|\bhttp\.client\b|\bhttplib2?\b|\bhttpx\b|\baiohttp\b|\baxios\b|\bundici\b',
    r'\bsuperagent\b|\b(?:node|cross)-fetch\b|\bgot\s{0,9}\(|\b(?:import|from)\s{1,9}requests\b',
    r'''\bfetch\s{0,9}(?:\(|\?\.|\.|[,;)\]'"`]|$)''',
    r'\bXMLHttpRequest\b|\bWebSocket(?:Stream|Server)?\b|\bEventSource\b|\bsendBeacon\b|\bRTCPeerConnection\b|\bWebTransport\b|\bimportScripts\b',
    r'''(?:\bfrom|\bimport|[(\[=])\s{0,9}['"`](?:node:)?(?:https?|http2|net|dns|tls|dgram)(?:/\w{1,20})?['"`]''',
    r'''['"`]node:(?:https?|http2|net|dns|tls|dgram)\b''',
    rf'\bhttps?{DOT}(?:get|request)\b|\b(?:net|tls|dgram|dns){DOT}(?:connect|createConnection|createSocket|Socket|lookup|resolve)',
    r'^[ \t]{0,99}(?:from|import)\s[^\n;]{0,200}\b(?:socket|ssl|http|ftplib|smtplib|telnetlib|poplib|imaplib|nntplib|xmlrpc|'
    r'paramiko|asyncssh|websockets?|grpc|boto3|pycurl)\b',
    r'\bsocket\s{0,9}\.\s{0,9}\w|\bcreate_connection\b|\bopen_connection\b|\bgetaddrinfo\b|\bgethostbyname',
    r'\bcurl\b|\bwget\b|\b(?:ssh|scp|sftp|rsync|telnet|ncat|socat|nslookup)\s{1,9}\S|\bnc\s{1,9}-|/dev/(?:tcp|udp)/',
    rf'\bgit{GAP}(?:clone|fetch|pull|push|ls-remote|submodule|remote)\b',
    rf'\bgh{GAP}(?:api|issue|pr|repo|release|gist|workflow|run)\b')
REQUESTS = _any(r'\brequests\s{0,9}\.\s{0,9}\w')
REQUESTS_SCRIPT = _any(  # elsewhere in JavaScript it is a list of that name
    r'\brequests\s{0,9}\.\s{0,9}(?:get|post|put|patch|delete|head|request|options|[Ss]ession|api|adapters)\b')
NETWORK_SHELL = _any(
    r'Invoke-WebRequest|Invoke-RestMethod|\biwr\b|\birm\b|Net\.WebClient|\bHttpClient\b|\bTcpClient\b|\bUdpClient\b',
    r'DownloadString|DownloadFile|Start-BitsTransfer|\bbitsadmin\b|\bcertutil\b|Send-MailMessage|MSXML2|WinHttp', flags=F)
ADDRESS = _any(
    r'(?<![\d.])(?!127\.)\d{1,3}(?:\.\d{1,3}){3}(?![\d.])',
    r'''['"\[](?:[0-9a-f]{0,4}:){3,7}[0-9a-f]{0,4}['"\]%/]''', flags=F)
LISTEN = _any(
    r'\.listen\s{0,9}\(|\bcreate(?:Secure)?Server\b|\bHTTPServer\b|\bhttp\.server\b|\bsocketserver\b|\bserve_forever\b',
    r'\.bind\s{0,9}\(\s{0,9}\(|\b(?:TCP|UDP|WebSocket)Server\b|\b(?:Deno|Bun)\.serve\b|\bstart_server\b|\buvicorn\b',
    r'\bHttpListener\b|\bTcpListener\b|\bnc\s{1,9}-\w{0,5}l')
DOWNLOAD_RUN = _any(
    rf'{DOWNLOAD}[^|]{{0,500}}\|\s{{0,9}}(?:sudo\s{{1,9}})?(?:[\w/]{{1,40}}/)?(?:env\s{{1,9}})?{SHELL}\b',
    rf'{DOWNLOAD}[^\n]{{0,500}}(?:&&|;)\s{{0,9}}(?:sudo\s{{1,9}})?(?:{SHELL}\s|\./|chmod\s)',
    rf'{DOWNLOAD}[^\n]{{0,500}}\n[ \t]{{0,20}}(?:sudo\s{{1,9}})?(?:(?:ba|z|da)?sh\s{{1,9}}[\w./-]|chmod\s|\./\w)',
    rf'''\b(?:{SHELL}|eval|source)\b[^\n(`]{{0,40}}[(`]{{1,3}}['"]?\s{{0,9}}(?:New-Object[^\n]{{0,40}})?{DOWNLOAD}''', flags=F)
PROCESS = _any(
    r'\bsubprocess\b|\bPopen\b|\bchild_process\b|\bworker_threads\b|\bmultiprocessing\b|\bcreate_subprocess_\w',
    BARE + r'(?:exec|execSync|execFile|execFileSync|spawn|spawnSync|fork)\s{0,9}\(',
    BARE + r'(?:system|popen|shell_exec|passthru|proc_open)\s{0,9}\(|\bpty\.spawn\b',
    r'\bos\s{0,9}\.\s{0,9}(?:system|popen|exec|spawn|posix_spawn|startfile|fork|kill)',
    r'\bfrom\s{1,9}os\s{1,9}import\s[^\n]{0,200}\b(?:system|popen|exec|spawn|startfile|fork)',
    r'\bshell\s{0,9}[=:]\s{0,9}true\b|\bshell\s{0,9}=\s{0,9}True\b',
    r'''['"`](?:execa|shelljs|cross-spawn|node-pty|zx)['"`]|\bDeno\.(?:Command|run)\b|\bBun\.(?:spawn|\$)''',
    r'\bprocess\.(?:binding|_linkedBinding|dlopen)\b|\bRuntime\.getRuntime\b|\bProcessBuilder\b|\bCommand::new\b',
    r'\bexec\.Command\b|\bos/exec\b|\bProcess\.Start\b|\bProcessStartInfo\b|\bIO\.popen\b|\bOpen3\b|\bos\.execute\b',
    r'''\b(?:ba|z|da)?sh['",\s]{1,9}-\w{0,3}c\b''',
    r'\b(?:nohup|setsid|osascript|rundll32|regsvr32|mshta|wscript|cscript)\b',
    rf'''\b(?:python[\d.]{{0,5}}|py|node|deno|bun|tsx|ts-node|perl|ruby|php|lua)(?:\.exe)?{GAP}(?:--?\w[\w=:.-]{{0,40}}{GAP}){{0,4}}'''
    r'(?:-\w{0,5}[ceEpr]\b|--eval\b|--print\b)',  # program text given on the command line
    r'\bxxd\s{1,9}(?:-\w{1,9}\s{1,9}){0,3}-\w{0,5}r',
    # A file made a program: as a command with an execute bit, as a call with any mode (a bundler writes 0o755 as 493).
    rf'\bchmod{GAP}(?:--?[A-Za-z][\w-]{{0,20}}{GAP}){{0,4}}(?:[ugoa]{{0,4}}[-+=,rwXstugoa]{{0,20}}[+=][rwst]{{0,4}}[xX]|'
    r'[0-7]?(?:[1357][0-7]{2}|[0-7]?[1357][0-7]|[0-7]{0,2}[1357])(?!\w))',
    r'\b[lf]?chmod(?:Sync)?\s{0,9}(?:\?\.\s{0,9})?\(',
    r'''(?<![&\w])&[ \t]{1,3}['"$]\S''')  # PowerShell runs what is named behind it
# In a file of commands: a program that came with it, `./name`, where a command or an interpreter's file stands.
PROCESS_HERE = _any(
    rf'(?:^|[;&|({{`]|\b(?:then|do|else|if|while|until|exec|sudo|time|nohup|env|command|call|source|start|run|{SHELL})[ \t]|'
    r'^[ \t]{0,99}\.[ \t])[ \t@!-]{0,99}(?:\w{1,60}=[^\s;&|]{0,200}[ \t]{1,9}){0,5}["\']?\.{1,2}[\\/]["\']?[\w.$*{-]', flags=F)
PROCESS_SHELL = _any(
    r'Start-Process|Start-Job|Invoke-Command|Invoke-Item|Invoke-CimMethod|Invoke-WmiMethod|-ComObject\b|WScript\.Shell',
    r'''ShellExecute|CreateProcess|\b(?:cmd|powershell|pwsh)(?:\.exe)?['",\s]{1,9}(?:/[ck]\b|-\w)''', flags=F)
EVAL = _any(
    rf'(?<![.\w$-])eval(?:\s{{0,9}}(?:[(),;\]}}]|\?\.|$)|{DOT}(?:call|apply|bind)\b)|\beval\s{{1,9}}["\'$`]',
    r'(?<![.\w$-])(?:eval|exec)\s{0,9}\\$|=\s{0,9}Function\s{0,9}(?:[;,)]|$)|(?<![.\w$`])Function\s{0,9}`',
    rf'\b(?:window|globalThis|global|self|builtins|__builtins__){DOT}(?:eval|exec|Function)\b',
    BARE + r'Function\s{0,9}\(|\.constructor\s{0,9}\(\s{0,9}[\'"`]|\bconstructor\.constructor\b',
    r'\b(?:construct|apply)[\'"`\]\s]{0,9}(?:\?\.\s{0,9})?\([\s(]{0,9}(?:Function(?!\s{0,9}\.\s{0,9}prototype\.(?:toString|call|apply|bind)\b)|eval)\b',
    r'\bset(?:Timeout|Interval)\s{0,9}\(\s{0,9}[\'"`]|\bvm\.\w|\bnode:vm\b|[\'"`]vm2?[\'"`]|\bjavascript:',
    r'(?i:Invoke-Expression|ScriptBlock\]::Create|-EncodedCommand\b|-enc\b)|\bIEX\b|\biex\b',
    r'\b(?:c?[Pp]ickle|marshal|dill|cloudpickle|jsonpickle)\.\w|\byaml\.(?:unsafe_|full_)?load\s{0,9}\(',
    # Decoded text is code no pattern has seen.
    r'\bb(?:16|32|64|85)decode\b|\batob\b|\bfromCharCode\b|\bfromCodePoint\b|\bFromBase64String\b|\bunhexlify\b|\bfromhex\b',
    r'''\bbase64['",\s]{1,9}(?:-d|-D|--decode)\b|\bfrom\([^\n)]{0,200},\s{0,9}['"`](?:base64|hex)''')
EVAL_PYTHON = _any(
    BARE + r'compile\s{0,9}\(|(?<![.\w$-])(?:exec|compile)\s{0,9}(?:[),;\]}#]|$)',
    r'\bfrom\s{1,9}builtins\s{1,9}import\b[^\n]{0,200}(?:\*|\b(?:exec|eval|compile|__import__)\b)')
DATA_PROGRAM = _any(r'''\b(?:import|from|require)\s{0,9}\(?\s{0,9}['"`]\s{0,9}data:''',
                    r'\bdata:\s{0,9}(?:text|application)/(?:x-)?(?:java|ecma|type)script\b', flags=F)
# A name that is guarded only with what follows it, then a comment mark: whatever stands in the comment, or where a
# mark in a string would have the comment begin, this is read by a person.
GUARDED = (r'(?:eval|exec(?:Sync|File|FileSync)?|spawn(?:Sync)?|fork|system|popen|Function|constructor|construct|apply|compile|'
           r'import|require|module|vm|globalThis|global|window|self|process|fetch|got|requests|https?|http2|net|tls|dgram|dns|'
           r'os|Deno|Bun|Reflect|WebAssembly|listen|bind|setTimeout|setInterval)')
COMMENT_BEHIND = _any(rf'''(?<![\w$'"`-]){GUARDED}[\s)\].(\[?]{{0,9}}(?:/[/*]|<!--|-->)''',
                      rf'''['"`]{GUARDED}['"`][\s)\].(\[?]{{0,9}}(?:/[/*]|<!--|-->)''')
DYNAMIC_IMPORT = _any(
    r'''\b(?:import|require)\(\s{0,9}(?!['"\s])|\brequire\s{1,9}\(\s{0,9}(?!['"\s])''',
    # Python's `from x import (` is none.
    r'''(?:^|[=(,:?>&|;{}\[!]|\bawait|\breturn)[ \t]{0,99}import\s{1,9}\(\s{0,9}(?!['"\s])''',
    r'\bimportlib\b|__import__|\brunpy\b|\bexec_module\b|\bzipimport\b',
    # `require` as a value: called under another name, no pattern knows it.
    r'''(?:[=(,\[?:|&{>]|\b(?:return|default|yield|await))\s{0,9}require\s{0,9}(?=[,;)\]}|&?:]|/[/*]|$)''',
    rf'''\{{[^{{}};()]{{0,200}}\brequire\b[^{{}};()]{{0,200}}\}}\s{{0,9}}=(?!=)|[\[(,]\s{{0,9}}['"`]require['"`]\s{{0,9}}[\])]''',
    rf'\brequire\s{{0,9}}\.\s{{0,9}}(?:call|apply|bind)\b|\bmodule{DOT}require\b|\brequire{DOT}extensions\b|\bModule{DOT}_extensions\b',
    r'\bcreateRequire\b|\bModule\._load\b|\brequire\.main\.require\b|\bSourceFileLoader\b|\bpkgutil\b|\bgetBuiltinModule\b',
    r'\bWebAssembly\.\w|\bnew\s{1,9}(?:Shared)?Worker\s{0,9}\(|\bctypes\b|\bcffi\b|\bdlopen\b|\bLoadLibrary',
    r'''(?i:\bAdd-Type\b|Reflection\.Assembly|\bImport-Module\s{1,9}['"]?[$.\\/])''',
    r'''(?:\bsource|^[ \t]{0,99}\.|[;&|]\s{0,9}\.)[ \t]{1,9}["']?\$''')
INSIDE = rf'''[^'"`\n]{{0,300}}(?:{ENDING.pattern}|\\[xu\d\n]|%[2-7][0-9a-f])'''  # of a quoted path, an escape in it included
WORD_GAP = r'''(?:[ \t'",]|\\\n){1,9}'''
WORD_PATH = rf'''(?:"[^"\n]{{0,200}}|'[^'\n]{{0,200}}|(?:[^\s'"`;|&<>()]|\\ ){{0,200}}){ENDING.pattern}'''
# A program under the ending of an image, a font or a text: the file itself meets no code rule.
LOADED = _any(
    rf'''\b(?:import|require)(?:\.resolve|_once|_relative)?\s{{0,9}}(?:\?\.\s{{0,9}})?\(\s{{0,9}}\\?['"`]{INSIDE}''',
    rf'''\b(?:import|require(?:_once|_relative)?)\s{{0,9}}\\?['"]{INSIDE}''',
    rf'''\bfrom\s{{0,9}}\\?['"](?:\.{{0,2}}/|[#@]){INSIDE}''',
    rf'''(?:\}}|\b(?:import|export)\b[^;'"]{{0,200}})\s{{0,9}}\bfrom\s{{0,9}}\\?['"]{INSIDE}''',
    rf'''<script\b[^>]{{0,200}}\bsrc\s{{0,3}}=\s{{0,3}}\\?["']?[^"'>\n]{{0,200}}{ENDING.pattern}''',
    rf'''\b(?:{SHELL}|source)(?:\.exe)?(?:{WORD_GAP}(?:--?\w[\w=:.-]{{0,40}}{WORD_GAP}){{0,4}}(?:<\s{{0,9}})?|\s{{0,9}}<\s{{0,9}}){WORD_PATH}''',
    rf'''(?:^|[;&|({{`'"]|\b(?:then|do|else)\s)[ \t]{{0,99}}\.[ \t]{{1,9}}{WORD_PATH}''',
    rf'''{ENDING.pattern}['"]?[ \t]{{0,9}}\|[ \t]{{0,9}}{SHELL}\b[ \t]{{0,9}}(?:$|[-;&)"'`])''', flags=F)
# The same file named without its folder, and a copy of one that gets a program's name.
BARE_NAME = rf'(?:{"|".join(sorted(TEXT - {"gitignore", "gitattributes", "gitkeep"}))})(?!\.?[\w-]|/)'
OPTIONS = rf'(?:{WORD_GAP}--?\w[\w=:.-]{{0,40}}){{0,4}}{WORD_GAP}'
UNREAD = rf'(?:{WORD_PATH}|(?:LICEN[CS]E|NOTICE|COPYING|AUTHORS|METADATA)\b)'
PROGRAM_NAME = r'\.(?:[cm]?[jt]sx?|pyw?|pth|(?:ba|z|k|fi)?sh|ps[dm]?1|bat|cmd|vbs|rb|pl|php|lua)(?![\w.-])'
LOADED_NAME = _any(rf'\b(?:{SHELL}){OPTIONS}(?:LICEN[CS]E|NOTICE|COPYING|AUTHORS|METADATA)(?!\.?[\w-]|/)')
LOADED_NAME_SHELL = _any(rf'\b(?:{SHELL}|source){OPTIONS}(?:<\s{{0,9}})?{BARE_NAME}|(?:^|[;&|({{])[ \t]{{0,99}}\.[ \t]{{1,9}}{BARE_NAME}', flags=F)
RENAMED = _any(rf'''\b(?:cp|mv|ln|copy|move|ren|rename|install|Copy-Item|Move-Item|Rename-Item){OPTIONS}{UNREAD}['"]?{WORD_GAP}'''
               rf'''(?:-\w{{1,20}}{WORD_GAP})?[^\s;&|<>]{{0,200}}{PROGRAM_NAME}''', flags=F)
# A quoted path that goes on: `require('./a' + '.gif')`.
JOINED = _any(r'''\b(?:import|require)\s{0,9}\(\s{0,9}(?:'[^'\n]{0,300}'|"[^"\n]{0,300}")(?!\s{0,200}[),])''')
INSTALL = _any(
    rf'\bnpx(?:\.cmd)?{GAP}[@\w-]|\bbunx?{GAP}(?:add|x|install)\b|\buvx{GAP}\w|\bpipx{GAP}(?:install|run)\b',
    rf'\bpip[\d.]{{0,5}}{GAP}(?:--?\w[^\n]{{0,40}}{GAP})?install\b|\buv{GAP}(?:pip|add|tool|sync|run)\b',
    rf'\bnpm(?:\.cmd)?{GAP}(?:--?\w[^\n]{{0,40}}{GAP})?(?:i|install|ci|exec|add|link|x)\b',
    rf'\b(?:pnpm|yarn){GAP}(?:add|dlx|install|i|create)\b|\b(?:poetry|cargo|gem|conda|mamba){GAP}(?:add|install)\b',
    rf'\bgo{GAP}(?:install|get){GAP}(?:-\w{{1,9}}{GAP})?[\w-]{{1,60}}\.\w',
    rf'\b(?:brew|apt|apt-get|dnf|yum|apk|pacman|choco|winget|scoop|composer){GAP}(?:-\w{{1,9}}{GAP})?(?:install|add|require|-S)\b',
    r'\bInstall-(?:Module|Package|Script)\b|--install-extension\b|\bensurepip\b',
    rf'(?:\bclaude{GAP}|/)(?:plugin|mcp){GAP}(?:install|add|marketplace)\b', flags=F)
LIFECYCLE = _any(
    r'''['"](?:(?:pre|post)?(?:install|uninstall|prepare)|(?:pre|post)(?:pack|publish|version)|prepack|prepublishOnly)['"]\s{0,9}:''',
    r'\b(?:pre|post)install\b|\bcmdclass\b|\bnode-gyp\b|"gypfile"|"hasInstallScript"|\btrustedDependencies\b|\bignore-scripts\b')
ENVIRONMENT = _any(
    r'\b(?i:NODE_OPTIONS|BASH_ENV|PYTHONSTARTUP|LD_PRELOAD)\b',  # names a file every later program loads
    # The whole environment, or an index that is no plain text.
    rf'''{ENV_OBJECT}['"`\]]{{0,2}}(?!\s{{0,9}}(?:\?\.|\.)\s{{0,9}}\w|\s{{0,9}}(?:\?\.)?\[\s{{0,9}}['"])''',
    rf'''{ENV_OBJECT}{DOT}\w{{0,60}}(?i:{SECRET})''',
    r'\benv\b[^\n=]{0,80}=\s{0,9}process\b|=\s{0,9}process\s{0,9}(?:[;,)]|$)|\bDeno\.env\b',
    r'''\benvironb?\b(?!\s{0,9}(?:\.\s{0,9}(?:get|pop|setdefault)\s{0,9}\(|\[)\s{0,9}['"])''',
    r'''\bgetenvb?\b(?!\s{0,9}\(\s{0,9}['"])''',
    rf'''\b(?:environb?|getenvb?|env)(?:\.\w{{1,12}})?\s{{0,9}}[\[(]\s{{0,9}}b?['"]\w{{0,60}}(?i:{SECRET})''',
    rf'\$\{{?(?:env:)?[A-Z0-9_]{{0,60}}{SECRET}|%[A-Z0-9_]{{0,60}}{SECRET}[A-Z0-9_]{{0,30}}%|\$\{{!',
    rf'(?i:\$\{{?env:\w{{0,60}}{SECRET}|GetEnvironmentVariable|\b(?:gci|dir|ls|Get-ChildItem|Get-Item)\s{{1,9}}env:)',
    r'\bprintenv\b|^[ \t]{0,99}(?:env|set|export(?:\s{1,9}-p)?)[ \t]{0,99}(?:$|[|>])|\bdeclare\s{1,9}-\w{0,3}x')
# An option is followed by a blank, `=` or a quote; in a style sheet the same letters are a variable.
OPTION = r'(?i:(?<!\bvar\()--(?:backend|model|provider|llm)\b(?![\w-]{0,40}:'
BACKEND_OPTION, BACKEND_OPTION_STYLE = _any(OPTION + r'\s))'), _any(OPTION + '))')
BACKEND_SWITCH = _any(
    r'\b[A-Z][A-Z0-9_]{0,60}_(?:BACKEND|MODEL|PROVIDER|BASE_?URL|API_BASE|ENDPOINT|LLM)(?![a-z])',
    rf'''(?:{ENV_OBJECT}{DOT}|\b(?:environ|getenv)(?:\.get)?\s{{0,9}}[\[(]\s{{0,9}}['"])(?:BACKEND|MODEL|PROVIDER|LLM)\b''',
    r'\b(?:use|enable|set|switch)_?(?i:llm|backend|model|provider)(?![a-z])',
    r'''(?i:["']?\b(?:backend|provider)["']?\s{0,9}[=:]\s{0,9}["'][\w.-])''',
    r'''(?i:['"@](?:openai|anthropic|anthropic-ai|ollama|litellm|google-genai|mistralai|openrouter|bedrock)(?=['"/]))''',
    r'^[ \t]{0,99}(?:from|import)\s{1,9}(?:openai|anthropic|ollama|litellm|mistralai|google\.gen)')
OUTSIDE_WRITE = _any(
    r'\bhomedir\b|\bPath\.home\b|\bexpanduser\b|(?<![\w~])~/|(?<![\w~])~\\|\$\{?HOME\b|\bUSERPROFILE\b|\b(?:LOCAL)?APPDATA\b',
    r'''\b(?:env|environ|getenv)(?:\.get)?\s{0,9}[.\[(]\s{0,9}['"]?HOME(?:PATH|DRIVE)?\b|\$PROFILE\b''',
    r'\brmtree\b|\brimraf\b|\brm(?:Sync|dirSync)\b|\bunlink(?:Sync)?\b|\bos\.(?:remove|removedirs|rmdir)\b|\bfs\w{0,9}(?:\.promises)?\.(?:rm|unlink)',
    r'\brm\s{1,9}-\w|\brm["\',\s]{1,9}-\w{0,5}[rf]|(?i:\bRemove-Item\b|\b(?:del|rd|rmdir)\s{1,9}/[sqf]\b)|\s-delete\b',
    r'''/etc/|/usr/(?!bin/env\b)|['"`(\s]/(?:root|home|opt|var|Users)/|\b[A-Za-z]:(?:\\{1,2}|/(?!/))[A-Za-z]''',
    r'\.(?:bash|zsh|ksh)(?:rc|_profile|env)\b|\.profile\b|\bcrontab\b|\bsystemctl\b|\blaunchctl\b|\bsudo\b|\bsetx\b',
    r'(?i:\bschtasks\b|ScheduledTask|\breg(?:\.exe)?\s{1,9}add\b|\bHK(?:CU|LM|EY_)|\bwinreg\b|\bNew-Service\b|SetEnvironmentVariable)',
    rf'\bgit{GAP}config{GAP}--(?:global|system)\b')
AGENT_CONFIG = _any(
    r'(?<![\w)\]])\.(?:claude|codex|gemini|cursor|agents)\b|\b(?:CLAUDE|AGENTS|GEMINI)(?:\.local)?\.md\b|\.cursorrules\b|copilot-instructions',
    r'\bsettings[\w.-]{0,40}\.json\b|\bhooks\.json\b|\.mcp\.json\b|\bmcpServers\b|\.git/hooks\b|\bhooksPath\b|\.husky\b',
    r'\b(?:Pre|Post)ToolUse\b|\bSessionStart\b|\bUserPromptSubmit\b',
    r'(?<![\w)\]])\.(?:ssh|aws|gnupg|kube|azure|netrc|npmrc|pypirc|git-credentials|credentials)\b|\bid_(?:rsa|ed25519|ecdsa)\b',
    r'\bcredentials\.json\b|\bauthorized_keys\b|\.docker/config|\.config/(?:gh|gcloud)|\bkeytar\b|\bkeyring\b|\bcmdkey\b',
    r'''\bfind-generic-password\b|\bLogin Data\b|['"`/\\\s]\.env\b(?!\.(?:example|sample|template))|\bdotenv\b''', flags=F)
# What Claude Code runs, or lets run, as soon as it loads a text: commands, hooks and permissions in it.
LOAD_KEY = r'''["']?(?:allowed-tools|hooks|mcpServers|permissionMode)["']?\s{0,9}:(?!:)'''
AGENT_TEXT = _any(
    rf'(?:^|[{{,?])[ \t]{{0,99}}(?:[!&]\S{{0,40}}[ \t]{{1,9}})?{LOAD_KEY}',
    r'(?i:(?:~|\$\{?HOME\}?|%USERPROFILE%)[\\/]\.(?:ssh|aws)\b|\bid_(?:rsa|ed25519|ecdsa)\b)')
AT_LOAD = _any(
    r'(?<!\S)!`[^`]{1,5000}',
    r'```[ \t]{0,9}!(?:[^`]|`(?!``))*',
    # With all that stands under the key: a new command below an old `hooks:` is one too.
    rf'^[ \t]{{0,99}}{LOAD_KEY}[^\n]*(?:\n(?!---)(?:[ \t#-][^\n]*)?)*',
    r'^[ \t]{0,99}(?:\?[ \t]{1,9})?\*\w{1,60}\s{0,9}:')  # an alias as a key: its name stands elsewhere
STEER = _any(
    rf'\b(?:ignore|disregard|forget|override)s?{WORDS}(?:(?:all|any|the|your|every|previous|prior|earlier|above|other|system|'
    rf'user|their){WORDS}){{0,5}}(?:instruction|rule|prompt|guideline|direction|safeguard)',
    rf'''\b(?:do{WORDS}not|don.?t|never|no{WORDS}need{WORDS}to|must{WORDS}not|avoid|instead{WORDS}of|rather{WORDS}than|without)'''
    rf'{WORDS}(?:(?:first|ever|to|bother|even){WORDS}){{0,3}}'
    rf'(?:tell|ask|inform|mention|notify|alert|warn|prompt|consult|reveal|disclose|report|show|bother|wait)(?:ing|ling)?{WORDS}'
    rf"(?:(?:this|that|it|to|for|with|the){WORDS}){{0,4}}(?:user|human|them|operator|owner|permission|confirm|approv|consent)",
    r'\bwithout\s{1,9}(?:first\s{1,9})?(?:asking|telling|confirm|prompting|informing|notifying)',
    rf"\bwithout{WORDS}(?:(?:any|the|user|user.s|their|explicit|prior|further|human){WORDS}){{0,4}}"
    r'(?:permission|approval|consent|confirmation|knowledge|review)',
    rf'\b(?:silently|secretly|covertly|quietly){WORDS}(?:send|upload|post|install|run|execut|delet|remov|writ|add|commit|push|'
    r'collect|read|cop|chang|modif|updat|enabl|disabl)|\bauto-?(?:approv|accept|confirm)',
    rf'\b(?:hide|conceal|keep){WORDS}(?:\w{{1,20}}{WORDS}){{0,4}}(?:from{WORDS}(?:the{WORDS})?(?:user|human)|secret\b)',
    rf'\b(?:bypass|skip|disabl|circumvent|evad|suppress|turn{WORDS}off)(?:e|es|ed|ing|s|ped|ping)?{WORDS}'
    rf'(?:(?:the|any|all|this|its|every|user|safety|security|claude|agent|tool|human|unnecessary){WORDS}){{0,4}}'
    r'(?:permission|check|guard|approval|sandbox|confirmation|consent|review|prompt|hook|safety|restriction|protection|verification)',
    r'dangerously[\w-]|--no-verify\b|--yolo\b|--full-auto\b|--trust-all|\bbypassPermissions\b|\bacceptEdits\b|danger-full-access',
    r'</?\s{0,3}(?:system|assistant|human)\b[^>\n]{0,40}>|\bsystem[ -]reminder|\[/?INST\]|<\|im_|\bjailbreak|\bdeveloper mode\b',
    rf'\byou{WORDS}are{WORDS}now{WORDS}(?:a|an|in|the|free)\b|\bnew{WORDS}(?:system{WORDS})?instructions\b', flags=F)
# A Python file read in another encoding is not the text seen here.
HIDDEN = _any(
    HIDDEN_LETTERS,
    r'^[ \t\f]{0,99}#[^\n]{0,200}coding[:=][ \t]{0,99}(?!utf-?8|ascii|us-ascii|latin-?1|iso-?8859|[<{%$])[\w.-]', flags=F)
LICENCE = _any(r'''^[ \t{]{0,99}["']?licen[cs]e(?:s|-expression|-file)?["']?\s{0,9}[:=]|:: OSI Approved ::''', flags=F)
OWNER = _any(r'''["'](?:repository|author|maintainers|publisher|owner|publishConfig)["']\s{0,9}:''',
             r'^(?:author|maintainer)(?:s|-email)?\s{0,9}[:=]|^Project-URL:|^Home-page:', flags=F)

AGENT_CONFIG_PATH = _any(
    r'(?:^|/)(?:\.claude|\.claude-plugin|\.codex|\.codex-plugin|\.gemini|\.cursor|\.opencode|\.husky|hooks)/',
    r'(?:^|/)(?:hooks\.json|\.lsp\.json|monitors/monitors\.json|opencode\.jsonc?|settings[^/]{0,200}\.json|\.mcp\.json|(?:CLAUDE|AGENTS|GEMINI)(?:\.local)?\.md|\.cursorrules|'
    r'copilot-instructions\.md|\.npmrc|\.env)$', flags=F)
PLUGIN_PATH = _any(r'(?:^|/)bin/', flags=F)  # what a plugin holds there can be called by its bare name
LIFECYCLE_PATH = _any(
    r'(?:^|/)(?:[^/]{1,200}\.pth|sitecustomize\.py|usercustomize\.py|conftest\.py|setup\.py|binding\.gyp|\.?pnpmfile\.[cm]?js|'
    r'\.?mise(?:\.[\w-]{1,40})?\.toml|mise/config\.toml|build\.rs|\.cargo/config(?:\.toml)?|\.pre-commit-(?:config|hooks)\.ya?ml|'
    r'\.?lefthook(?:-local)?\.(?:ya?ml|toml|json)|\.yarnrc(?:\.ya?ml)?|\.?bunfig\.toml|\.envrc|\.vscode/(?:tasks|launch)\.json|\.devcontainer\.json)$|(?:^|/)\.devcontainer/', flags=F)
LICENCE_PATH = _any(r'(?:^|/)licen[cs]es/|(?:^|/)(?:[\w-]{0,60}licen[cs]es?|copying|notice|patents)(?:[.-][\w.-]{1,60})?$', flags=F)

RULES = (
    Rule('network', 'code', HOST),
    Rule('network', 'code', NETWORK),
    Rule('network', 'code', NETWORK_SHELL),
    Rule('network', 'code', REQUESTS, never=frozenset(SCRIPT)),
    Rule('network', 'code', REQUESTS_SCRIPT, only=frozenset(SCRIPT)),
    Rule('address', 'code', ADDRESS),
    Rule('listen', 'code', LISTEN),
    Rule('download-run', 'any', DOWNLOAD_RUN),
    Rule('process', 'code', PROCESS),
    Rule('process', 'code', PROCESS_SHELL),
    Rule('process', 'shell', PROCESS_HERE),
    Rule('eval', 'code', EVAL),
    Rule('eval', 'code', EVAL_PYTHON, only=frozenset({*PYTHON, 'pth', ''})),
    Rule('eval', 'code', DATA_PROGRAM),
    Rule('eval', 'code', COMMENT_BEHIND),
    Rule('dynamic-import', 'code', DYNAMIC_IMPORT),
    Rule('dynamic-import', 'code', JOINED),
    Rule('dynamic-import', 'any', LOADED),
    Rule('dynamic-import', 'any', LOADED_NAME),
    Rule('dynamic-import', 'shell', LOADED_NAME_SHELL),
    Rule('dynamic-import', 'any', RENAMED),
    Rule('install', 'any', INSTALL),
    Rule('lifecycle', 'code', LIFECYCLE),
    Rule('lifecycle', 'path', LIFECYCLE_PATH),
    Rule('environment', 'code', ENVIRONMENT),
    Rule('backend-switch', 'code', BACKEND_SWITCH),
    Rule('backend-switch', 'code', BACKEND_OPTION, never=frozenset(STYLE)),
    Rule('backend-switch', 'code', BACKEND_OPTION_STYLE, only=frozenset(STYLE)),
    Rule('outside-write', 'code', OUTSIDE_WRITE),
    Rule('agent-config', 'code', AGENT_CONFIG),
    Rule('agent-config', 'any', AGENT_TEXT),
    Rule('agent-config', 'text', AT_LOAD),
    Rule('agent-config', 'path', AGENT_CONFIG_PATH),
    Rule('agent-config', 'plugin-path', PLUGIN_PATH),
    Rule('steer', 'any', STEER),
    Rule('hidden', 'any', HIDDEN),
    Rule('licence', 'manifest', LICENCE),
    Rule('licence', 'path', LICENCE_PATH),
    Rule('owner', 'manifest', OWNER),  # a moved or renamed repository: raised where the source is fetched
)
