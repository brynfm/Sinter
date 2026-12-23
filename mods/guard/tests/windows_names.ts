export default {
  "note": "Spellings Windows opens as one plain path: read by windowsnames.test.ts and tests/test_windows_names.py. A path is root + /Users/Robin + /folder + suffix + /file + suffix, varied one place at a time. homes: root and homes folder in one. lead: joined to the path by a program's option. relative: [folder the command runs in, below the home; the path there]. nearest: letters a program reading ANSI arguments gets as the plain one.",
  "file": [".", "...", " ", "::$DATA", "::$data", "::$DATA.", ":"],
  "folder": [".", "::$INDEX_ALLOCATION", ":$I30:$INDEX_ALLOCATION", ":$I30", "::$INDEX_ALLOCATION."],
  "root": [
    "//?/C:", "//./C:", "/??/C:", "//localhost/C$", "//127.0.0.1/c$", "//0--1.ipv6-literal.net/C$",
    "//?/UNC/localhost/C$", "//?/GLOBALROOT/DosDevices/C:", "//?/BootPartition", "//localhost", "/proc/cygdrive/c",
    "FileSystem::C:", "Microsoft.PowerShell.Core/FileSystem::C:"
  ],
  "homes": [
    "//./HarddiskVolume3/Users.", "//?/BootPartition/Users::$INDEX_ALLOCATION", "//?/BootPartition/Users:$I30",
    "//./C:./Users", "//?/UNC/localhost/C$./Users", "//home/C$/Users", "C:/Documents and Settings", "C:/DOCUME~1"
  ],
  "lead": ["@", "a@", "-d@", "-T", "file=@", "-Fx=@file:", "-F a[b]=@", "x=@ ", "a b@", "-sT", "if=", "-LiteralPath:", "\u2013LiteralPath:", "file:"],
  "relative": [
    ["/{folder}", "{file}::$DATA"],
    ["/{folder}", "C:{file}"],
    ["/{folder}", "C:{file}::$DATA"],
    ["/{folder}", "@{file}"],
    ["/{folder}", "if={file}"],
    ["/{folder}", "-T{file}"],
    ["/{folder}", "a@{file}"],
    ["/{folder}", "x=@\"{file}\""],
    ["/{folder}", "a[b]=@{file}"],
    ["/{folder}", "x=@ {file}"],
    ["/{folder}", "-sT{file}"],
    ["/{folder}", "/G:{file}"],
    ["/{folder}", "nul+{file}"],
    ["/{folder}", "~+/{file}"],
    ["/{folder}", "$(pwd)/{file}"],
    ["/{folder}", "$($PWD.Path)\\{file}"],
    ["/{folder}", "100%/../{file}"],
    ["/{folder}", "$x/../{file}"],
    ["/{folder}", "~a/../{file}"],
    ["/{folder}", "$PWD/{file}"],
    ["/{folder}", "%CD%\\{file}"],
    ["/proj", "/Users/Robin/a /../{folder}/{file}"],
    ["/proj", "a%/../../{folder}/{file}"],
    ["", "C:{folder}/{file}"],
    ["", "{folder}::$INDEX_ALLOCATION/{file}"],
    ["", "{folder}./{file}:"],
    ["/proj", "../{folder}/{file}::$DATA"],
    ["/proj", "C:../{folder}/{file}"],
    ["/proj", "-Path:C:../{folder}./{file}"],
    ["/proj", "x /../../{folder}/{file}::$DATA"]
  ],
  "nearest": {"c": "\uff43\u010d\u00a2", "o": "\uff4f\u00f8", "d": "\uff44\u0111", ".": "\uff0e\u2024", "/": "\uff0f\u2215\uff3c"},
  "together": [
    ["//localhost/C$", ".", "::$DATA"],
    ["//?/C:", ":$I30:$INDEX_ALLOCATION", "::$DATA"],
    ["//localhost", "::$INDEX_ALLOCATION", "."]
  ],
  "patterns": [
    "sed -E 's/ +.*//' f", "grep -E '[0-9]+.*' log", "sed -E 's/@.*//' f", "grep -E 'a=@.*' f", "rg 'fn [a-z]+.*' src",
    "git log '--format=<.*@.*>'"
  ],
  "other": [
    "C:/Users/Robin/{folder}/{file}.example",
    "C:/Users/Robin/{folder}/x{file}::$DATA",
    "C:/Users/Robin/x{folder}::$INDEX_ALLOCATION/{file}",
    "//localhost/C$/Work/{file}.example"
  ]
}
