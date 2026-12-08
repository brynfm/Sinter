// What joins a shell line's top-level commands (&&, ||, ;, |, &), for index.ts's woken-turn cd check: the guard
// parser (guard/shell.ts) lists a line's commands but not what joins them. Reads a plain line only: words, quotes,
// escapes, redirections, and in bash `$( )`, `${ }`, `<( )` and backticks inside a word. Anything else (a heredoc, a
// subshell or group, a compound keyword, `!`, bash `$'...'` or `$"..."`, a PowerShell block, subexpression or
// here-string, an unclosed quote) -> null: the joiners are unknown. Runs nothing, reads no `$`.

export type Shell = "bash" | "powershell";
// words: the command's words as written (quotes kept; a redirection kept as written, as one word or two); after: what
// joins it to the next command, "" for the last. A line break joins as ";"; a trailing ; or & joins nothing.
export type Joined = { words: string[]; after: string };

const BACKSLASH = String.fromCharCode(92); // built, never typed
const BACKTICK = String.fromCharCode(96);
const NEWLINE = String.fromCharCode(10);
const BLANKS = new Set([" ", String.fromCharCode(9), String.fromCharCode(13)]);
// bash words that open, close or negate a compound command: which of its commands run is not read here
const BASH_COMPOUND = new Set([
  "if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for", "case", "esac", "select", "function",
  "coproc", "{", "}", "!",
]);
const POWERSHELL_UNREAD = new Set(["(", ")", "{", "}"]); // the guard parser reads these as `;`: blocks and groupings
const REDIRECT_TAIL = new Set([">", "<", "&", "|"]); // >>, >&, >|, <&, <>, <<<, 2>&1
const QUOTES = new Set(["'", '"']);

const escapeOf = (shell: Shell): string => (shell === "bash" ? BACKSLASH : BACKTICK);

const endOfBacktick = (text: string, at: number): number => {
  for (let index = at + 1; index < text.length; index += 1) {
    if (text[index] === BACKSLASH) index += 1;
    else if (text[index] === BACKTICK) return index;
  }
  return -1;
};

// The index after the bracket that closes the one at `at` (`(` or `{`), quotes and escapes skipped; -1: none, or a
// heredoc, `$'...'` or `$"..."` inside (not read here).
const closeOf = (text: string, at: number, shell: Shell): number => {
  const open = text[at];
  const close = open === "(" ? ")" : "}";
  let depth = 0;
  for (let index = at; index < text.length; index += 1) {
    const character = text[index];
    if (character === escapeOf(shell)) index += 1;
    else if (shell === "bash" && character === "$" && QUOTES.has(text[index + 1] ?? "")) return -1;
    else if (character === "'" || character === '"') {
      const end = character === "'" ? text.indexOf("'", index + 1) : endOfDouble(text, index, shell);
      if (end < 0) return -1;
      index = end;
    } else if (shell === "bash" && character === "<" && text[index + 1] === "<") {
      if (text[index + 2] !== "<") return -1;
      index += 2;
    } else if (character === open) depth += 1;
    else if (character === close) {
      depth -= 1;
      if (depth === 0) return index + 1;
    }
  }
  return -1;
};

// The index of the quote that closes the double quote at `at`, or -1.
const endOfDouble = (text: string, at: number, shell: Shell): number => {
  for (let index = at + 1; index < text.length; index += 1) {
    const character = text[index];
    if (character === escapeOf(shell)) index += 1;
    else if (character === '"') {
      if (shell === "powershell" && text[index + 1] === '"') index += 1;
      else return index;
    } else if (character === "$" && text[index + 1] === "(") {
      const end = closeOf(text, index + 1, shell);
      if (end < 0) return -1;
      index = end - 1;
    } else if (shell === "bash" && character === BACKTICK) {
      const end = endOfBacktick(text, index);
      if (end < 0) return -1;
      index = end;
    }
  }
  return -1;
};

// The end of a quoted or nested piece of a word starting at `at`; `at` when none starts there; -1 when not read here.
const piece = (text: string, at: number, shell: Shell): number => {
  const character = text[at];
  const next = text[at + 1] ?? "";
  if (character === "'") {
    const end = text.indexOf("'", at + 1);
    return end < 0 ? -1 : end + 1;
  }
  if (character === '"') {
    const end = endOfDouble(text, at, shell);
    return end < 0 ? -1 : end + 1;
  }
  if (shell === "powershell") {
    const opens = (character === "@" && ["'", '"', "(", "{"].includes(next)) || (character === "$" && next === "(");
    return opens || POWERSHELL_UNREAD.has(character) || (character === "<" && next === "#") ? -1 : at;
  }
  if (character === BACKTICK) {
    const end = endOfBacktick(text, at);
    return end < 0 ? -1 : end + 1;
  }
  if (character === "$" && QUOTES.has(next)) return -1; // $'...' takes backslash escapes, $"..." is translated
  if (["$", "<", ">"].includes(character) && next === "(") return closeOf(text, at + 1, shell);
  if (character === "$" && next === "{") return closeOf(text, at + 1, shell);
  if (character === "(" || character === ")") return -1;
  if (character === "<" && next === "<" && text[at + 2] !== "<") return -1; // a heredoc
  if (character === ";" && (next === ";" || next === "&")) return -1; // a case branch
  return at;
};

export const joins = (text: string, shell: Shell): Joined[] | null => {
  const out: Joined[] = [];
  let words: string[] = [];
  let word = "";
  const endWord = (): boolean => {
    if (word === "") return true;
    const compound = words.length === 0 && shell === "bash" && BASH_COMPOUND.has(word);
    words.push(word);
    word = "";
    return !compound;
  };
  // false: a form not read here, or a joiner with no command before it
  const join = (joiner: string): boolean => {
    if (!endWord()) return false;
    if (words.length === 0) return joiner === NEWLINE; // a blank line, or a line break after &&, || or |
    out.push({ words, after: joiner === NEWLINE ? ";" : joiner });
    words = [];
    return true;
  };
  let index = 0;
  while (index < text.length) {
    const character = text[index];
    const next = text[index + 1] ?? "";
    const end = piece(text, index, shell);
    let joiner = "";
    let size = 1;
    if (end < 0) return null;
    if (end > index) size = end - index;
    else if (BLANKS.has(character)) {
      if (!endWord()) return null;
      index += 1;
      continue;
    } else if (character === "#" && word === "") {
      const lineEnd = text.indexOf(NEWLINE, index);
      index = lineEnd < 0 ? text.length : lineEnd;
      continue;
    } else if (character === escapeOf(shell)) {
      if (next === NEWLINE) {
        index += 2; // a continued line
        continue;
      }
      size = 2;
    } else if (character === ">" || character === "<" || (shell === "bash" && character === "&" && next === ">")) {
      while (REDIRECT_TAIL.has(text[index + size] ?? "")) size += 1;
    } else if (character === NEWLINE || character === ";") joiner = character;
    else if (character === "|") joiner = next === "|" ? "||" : "|";
    else if (character === "&" && next === "&") joiner = "&&";
    else if (character === "&" && !(shell === "powershell" && word === "" && words.length === 0)) {
      joiner = "&"; // a PowerShell & before any word is a call, not a joiner
    }
    if (joiner !== "") {
      if (!join(joiner)) return null;
      index += joiner.length + (shell === "bash" && joiner === "|" && next === "&" ? 1 : 0); // bash |& pipes too
      continue;
    }
    word += text.slice(index, index + size);
    index += size;
  }
  if (!endWord()) return null;
  if (words.length > 0) out.push({ words, after: "" });
  else if (out.length > 0) {
    const last = out[out.length - 1];
    if (last.after !== ";" && last.after !== "&") return null; // a line that ends in &&, || or |
    last.after = "";
  }
  return out;
};
