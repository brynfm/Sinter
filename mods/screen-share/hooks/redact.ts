// Screen-share redaction (design D4): pure. Order matters: control characters, secrets, emails, home user and words,
// path rules, cards, IP addresses, money, phone. Each kind becomes a label saying what was hidden, so a demo stays
// readable. Every rule is linear on a long unbroken run (M11): bounded repeats, a lookbehind on each run's start.

// Text refuses control characters, and a refused tree draws the engine's own row, unredacted (C1): drop escape
// sequences (OSC/DCS strings, CSI, two-byte), then every C0/C1 control but tab and newline (a lone CR: newline).
const ESCAPES = new RegExp('\\u001b[\\]PX^_][^\\u0007\\u001b\\n]*(?:\\u0007|\\u001b\\\\)?' +
  '|\\u001b\\[[0-?]*[ -/]*[@-~]|\\u009b[0-?]*[ -/]*[@-~]|\\u001b[!-/]*[0-~]', 'g')
const CONTROLS = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f]/g
const printable = (text: string) => text.replace(ESCAPES, '').replace(/\r\n?/g, '\n').replace(CONTROLS, '')

const KEY_BLOCK =
  /-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|$)/g
const TOKEN = new RegExp(`(?<![A-Za-z0-9])(?:${[
  '(?:sk-ant-|sk-|gh[a-z]_|github_pat_|glpat-|xox[abeprs]-|xapp-|ya29\\.|pypi-Ag|dop_v1_|whsec_)[A-Za-z0-9_-]{16,}',
  'SG\\.[A-Za-z0-9_-]{16,}\\.[A-Za-z0-9_-]{16,}',
  '[rs]k_(?:live|test)_[A-Za-z0-9]{16,}', 'npm_[A-Za-z0-9]{36}', 'hf_[A-Za-z0-9]{34}',
  '(?:AKIA|ASIA)[0-9A-Z]{16}', 'AIza[0-9A-Za-z_-]{35}',
  // D-F13: age key, Shopify, Twilio API key, Telegram bot token.
  'AGE-SECRET-KEY-1[0-9A-Z]{58}', 'shp(?:at|ss)_[0-9a-fA-F]{32}', 'SK[0-9a-fA-F]{32}', '[0-9]{8,10}:[A-Za-z0-9_-]{35}',
].join('|')})(?![A-Za-z0-9])`, 'g')
const JWT = /(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*/g
const BEARER = /(\b[Bb]earer\s+)[A-Za-z0-9._~+/=-]{16,}/g
// Final M3: `Authorization: token <hex>` (GitHub classic), `Token <key>` (Django REST). A credential has a digit, a
// symbol or a capital past its first letter; a prose word after `token` has none.
const TOKEN_AUTH = /(\b[Tt]oken\s+)([A-Za-z0-9._~+/=-]{16,})/g
const CREDENTIAL = /[0-9+/=._~-]|.[A-Z]/
const BASIC = /(\b[Bb]asic\s+)([A-Za-z0-9+/]{8,}={0,2})(?![A-Za-z0-9+/=])/g
// Final M5: a Basic credential decodes to `user:password` (RFC 7617); a word after `Basic` almost never holds a colon.
const BASE64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
const decodesToPair = (value: string) => {
  let bits = 0
  let count = 0
  for (const char of value.replace(/=+$/, '')) {
    bits = ((bits << 6) | BASE64.indexOf(char)) & 0x3fff
    count += 6
    if (count >= 8) {
      count -= 8
      if (((bits >> count) & 0xff) === 0x3a) return true
    }
  }
  return false
}
// Final I-3: the user may be empty (`redis://:password@host`, Redis' documented form).
const URL_PASSWORD = /(?<![A-Za-z0-9+.-])([A-Za-z][A-Za-z0-9+.-]*:\/\/[^\s:/@]*:)[^\s@/]+@/g
// T2-F1: `curl -u user:pass`, `--user user:pass`: the user kept.
const CURL_USER = /((?<!\S)(?:-u\s+|--user(?:=|\s+))[^\s:]+:)\S+/g
// Unit 9 F1: `Authorization: <scheme> <rest>`: scheme kept, rest to the line's end (Digest, AWS4 hold quotes and commas);
// after a credential an earlier rule hid, only a closing quote's text stays. A Cookie header: to the line's end, or to
// the closing quote when the value itself opens with one (M3's 8+). `mysql -pSecret`: the client's own flag only
// (`psql -p` is a port).
const AUTH_HEADER = /(\bAuthorization\\*["']?[ \t]*[:=][ \t]*\\*["']?[A-Za-z0-9._-]+[ \t]+)([^\n]+)/gi
const COOKIE_HEADER = /(\bCookie\\*["']?[ \t]*[:=][ \t]*)([^\n]{8,})/gi
const AFTER_COOKIE = /\s*(?:[,}\])]|$)/y
const hideCookie = (hit: string, lead: string, value: string) => {
  const open = /^\\*["']/.exec(value)?.[0]
  if (!open) return `${lead}[secret]`
  for (let close = value.indexOf(open, open.length); close >= 0; close = value.indexOf(open, close + 1)) {
    AFTER_COOKIE.lastIndex = close + open.length
    if (AFTER_COOKIE.test(value)) {
      return close - open.length < MINIMUM_VALUE ? hit : `${lead}${open}[secret]${value.slice(close)}`
    }
  }
  return `${lead}${open}[secret]`
}
const AFTER_HIDDEN_AUTH = /^\[secret\](?:\\*["'].*)?$/
const DATABASE_FLAG =
  /(\b(?:mysql|mysqldump|mysqladmin|mysqlimport|mysqlshow|mariadb|mariadb-dump)\b[^\n|;&]{0,200}?\s-p)(?:'[^'\n]*'|"[^"\n]*"|[^\s"']+)/g

// Key kept, value hidden (M3: 8+ characters, so prose such as `secret: none` stays). The name is any identifier
// holding a key word as one of its parts (`aws_secret_access_key`, `apiKey`; not `tokenizer`), or a `--flag`.
// Final I-2: a part's trailing digits dropped (`TOKEN2`); a part ending in a strong key word counts (`PGPASSWORD`,
// `authtoken`; not `tokens`). Final M4: cookies and sessions. Unit 9 F2: a final `key` part of a longer name
// (`APP_KEY`, `AccountKey`), unless the part before it names a database or public key.
const KEY_WORDS = new Set(['password', 'passwd', 'pwd', 'pass', 'passphrase', 'secret', 'token', 'apikey', 'secretkey',
  'privatekey', 'accesskey', 'clientsecret', 'authorization', 'auth', 'session', 'sessionid', 'cookie',
  'credential', 'credentials', 'cred', 'creds', 'sig'])
const KEY_ENDING = /(?:password|passwd|secret|token)$/
// D-F13: a name holding one of these takes a value of any length in a setting shape (quoted, `=` with no space, a
// `--flag`); other key names and prose shapes keep MINIMUM_VALUE.
const STRONG_WORDS = new Set(['password', 'passwd', 'pwd', 'passphrase', 'secret', 'token'])
const HARMLESS_KEY = new Set(['foreign', 'sort', 'partition', 'public', 'cache', 'unique', 'composite'])
const nameParts = (name: string) =>
  name.split(/[_.-]+|(?<=[a-z0-9])(?=[A-Z])/).map(part => part.toLowerCase().replace(/\d+$/, '')).filter(part => part)
const isStrongName = (name: string) => nameParts(name).some(part => STRONG_WORDS.has(part) || KEY_ENDING.test(part))
const isKeyName = (name: string) => {
  const parts = nameParts(name)
  const beforeLast = parts.at(-2)
  if (parts.at(-1) === 'key' && beforeLast && !HARMLESS_KEY.has(beforeLast)) return true
  return parts.some((part, i) => KEY_WORDS.has(part) || KEY_ENDING.test(part)
    || KEY_WORDS.has(part + (parts[i + 1] ?? '')))
}
// Name and separator only; the value is read after, so a name that is no key costs nothing past it. M2: an `=`
// starting `==`, `===` or `=>` is code (a comparison, an arrow), no separator.
const KEY_NAME = new RegExp('(?<![A-Za-z0-9_.-])(?:--([A-Za-z][A-Za-z0-9-]*)(?:\\s+|=)(?![-\\s])' +
  '|([A-Za-z][A-Za-z0-9_.-]*)\\\\*["\']?\\s*(?::|=(?![=>]))\\s*)', 'g')
const MINIMUM_VALUE = 8
// Final M5: code reading a secret (`os.environ["SECRET"]`, `getenv('TOKEN')`): a bracket opened just before a quote.
const CODE_VALUE = /^[^\s"']*[([{]["']/
// Unit 9 F1: a quote ends a value only before a delimiter, so a quote early in a password does not; quoted, also only
// with as many backslashes as the opening quote had (`\"pw\"` in JSON inside JSON; `"pa\"ss"`).
const endsValue = (char: string | undefined) => char === undefined || /[\s,;:.)}\]>/"'\\]/.test(char)
const backslashesBefore = (text: string, at: number, floor: number) => {
  let count = 0
  while (at - count - 1 >= floor && text[at - count - 1] === '\\') count += 1
  return count
}
// Where the value at `at` lies: [start, end] past any opening quote and before any closing one; null when shorter
// than the minimum: 1 for a strong name quoted, or unquoted in a tight shape (`--flag`, `=` with no space); else 8.
const findValue = (text: string, at: number, strong: boolean, tight: boolean) => {
  let start = at
  while (text[start] === '\\') start += 1
  const quote = text[start]
  if (quote === '"' || quote === "'") {
    const minimum = strong ? 1 : MINIMUM_VALUE
    const opening = start - at
    start += 1
    let scan = start
    for (;;) {
      if (scan >= text.length || text[scan] === '\n') {
        return scan - start < minimum ? null : { start, end: scan, resume: scan }
      }
      if (text[scan] === quote && endsValue(text[scan + 1])
        && backslashesBefore(text, scan, start) === opening) {
        const end = scan - opening
        return end - start < minimum ? null : { start, end, resume: scan + 1 }
      }
      scan += 1
    }
  }
  const minimum = strong && tight ? 1 : MINIMUM_VALUE
  start = at
  let scan = start
  while (scan < text.length && !/\s/.test(text[scan])) {
    if ((text[scan] === '"' || text[scan] === "'") && endsValue(text[scan + 1])) break
    scan += 1
  }
  const end = scan - backslashesBefore(text, scan, start)
  return end - start < minimum ? null : { start, end, resume: end }
}
const hideKeyValues = (text: string): string => {
  let out = ''
  let last = 0
  KEY_NAME.lastIndex = 0
  for (let name = KEY_NAME.exec(text); name; name = KEY_NAME.exec(text)) {
    const keyName = name[1] ?? name[2]
    if (!isKeyName(keyName)) continue
    const tight = name[1] !== undefined || name[0].endsWith('=')
    const value = findValue(text, KEY_NAME.lastIndex, isStrongName(keyName), tight)
    if (!value || CODE_VALUE.test(text.slice(value.start, value.end + 1))) continue
    out += `${text.slice(last, value.start)}[secret]${text.slice(value.end, value.resume)}`
    last = value.resume
    KEY_NAME.lastIndex = last
  }
  return out + text.slice(last)
}

// T2-F3: a line-start `KEY=value` (dotenv; a diff's `+`/`-`, a compose `- ` before it) whose key holds a key word:
// the value to the line's end, spaces and all (`PASSWORD=Pa ss word`); a value quoted whole keeps its quotes.
const LINE_KEY = /^([+-]?[ \t]*(?:- )?(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_.-]*)=)([^\n]+)$/gm
const hideLineKeys = (text: string) => text.replace(LINE_KEY, (hit, lead: string, name: string, value: string) => {
  if (!isKeyName(name)) return hit
  const quote = /^(["']).*\1\s*$/.exec(value)?.[1] ?? ''
  return `${lead}${quote}[secret]${quote}`
})

// `%40`: a URL-encoded email (M7). Not `git@host:path` nor `ssh://git@host/` (remotes), nor `logo@2x.png` (M8).
// Final M6: never inside a longer run, so a local part over 64 (no address, RFC 5321) stays whole.
// Unit 9 F4: any language's letters.
const EMAIL =
  /(?<![\p{L}\p{M}\p{N}._%+-])[\p{L}\p{M}\p{N}._%+-]{1,64}(?:@|%40)(?!\d+x\.)[\p{L}\p{M}\p{N}-]+(?:\.[\p{L}\p{M}\p{N}-]+)*\.[\p{L}\p{M}]{2,}/gu
const email = (hit: string, at: number, text: string) =>
  (/^git@/i.test(hit) && (text[at + hit.length] === ':' || text.slice(Math.max(0, at - 3), at) === '://')
    ? hit : '[email]')

// One or more separators (JSON-escaped `\\`, URL-encoded `%5C`/`%2F`, M7); a name with spaces only when a separator
// follows it (I4). The name never ends in a full stop or bracket (M10: `C:\Users\samq.` keeps the sentence's).
const SEP = '(?:[\\\\/]|%5[Cc]|%2[Ff])'
const NAME = `[^\\\\/\\s"'<>|:%,;\\[\\]]*[^\\\\/\\s"'<>|:%,;\\[\\].)]`
const HOME = new RegExp(`(?<!${SEP})(${SEP}+(?:Users|home)${SEP}+)(?:${NAME}(?:(?: |%20)${NAME})*(?=${SEP})|${NAME})`,
  'gi')
const SLUG = /((?:^|(?<=[^A-Za-z0-9]))(?:[A-Za-z]-|)-(?:Users|home)-)[^-\s\\/]+/g

// The mod's own labels (I1's numbered forms too): kept, lower case only. Any other bracketed word is matched (I2).
const LABEL = '\\[(?:secret|email|user|name|ip|amount|phone|card|hidden)(?: \\d+)?\\]'
const ANY_CASE_LABEL = new RegExp(`^${LABEL}$`, 'i')
const EXACT_LABEL = new RegExp(`^${LABEL}$`)

const escape = (word: string) => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

// Words longest first, so a name holding another wins; parts of a name match across any whitespace. Under 2
// characters: never.
const compiled = new Map<string, RegExp | null>()
const literalPattern = (words: readonly string[]): RegExp | null => {
  const key = words.join('\u0000')
  if (compiled.has(key)) return compiled.get(key) ?? null
  const parts = [...new Set(words.map(word => word.trim()).filter(word => word.length >= 2))]
    .sort((a, b) => b.length - a.length)
    .map(word => word.split(/\s+/).map(escape).join('\\s+'))
  const pattern = parts.length === 0 ? null
    : new RegExp(`${LABEL}|(?<![\\p{L}\\p{N}])(?:${parts.join('|')})(?![\\p{L}\\p{N}])`, 'giu')
  compiled.set(key, pattern)
  return pattern
}

// The home folder's user as a word anywhere (I5: `ls -l`, a spaced profile), and as Claude's project slug spells
// it (`sam.q` -> `sam-q`). Under 3 characters: never.
const userForms = (user: string | undefined): string[] => {
  const name = user?.trim() ?? ''
  return name.length < 3 ? [] : [name, name.replace(/[^A-Za-z0-9]/g, '-')]
}

// Final I-1: one pass over the user's forms and the words, longest first (a full git name holds a first-name
// profile); each hit labelled by its list: a user form `[user]`, else `[name]`. Before the path rules, so a word
// `home` or `Users` between separators stays: the path rule then hides the folder after it.
const fold = (text: string) => text.replace(/\s+/g, ' ').toLowerCase()
const PATH_PARENT = /^(?:users|home)$/i
const isSeparator = (char: string | undefined) => char === '\\' || char === '/' || char === '-'
const hideLiterals = (text: string, user: string | undefined, words: readonly string[]): string => {
  const forms = userForms(user)
  const pattern = literalPattern([...forms, ...words])
  if (!pattern) return text
  const own = new Set(forms.map(fold))
  const hide = (hit: string, at: number, whole: string): string => {
    if (ANY_CASE_LABEL.test(hit)) return EXACT_LABEL.test(hit) ? hit : `[${hit.slice(1, -1).replace(pattern, hide)}]`
    if (own.has(fold(hit))) return '[user]'
    return PATH_PARENT.test(hit) && isSeparator(whole[at - 1]) && isSeparator(whole[at + hit.length]) ? hit : '[name]'
  }
  return text.replace(pattern, hide)
}

// M9: 13-19 digits in groups of 4, a card network's first digits, Luhn-valid (years and counts are not). A number
// after the card is not its group: the shorter run is tried too.
const CARD = /(?<![\d.:-])\d{4}([ -])\d{4}\1\d{4}(?:\1\d{1,4}){1,2}(?![\w.:]|-\d)/g
// Unit 9 F5: Amex 4-6-5, Diners 4-6-4.
const CARD_SHORT = /(?<![\d.:-])(3\d{3})([ -])(\d{6})\2(\d{4,5})(?![\w.:]|-\d)/g
// T2-F2: unbroken, 15-16 digits from 3-6 (Amex, Visa, Mastercard, Discover); epoch milliseconds start with 1.
const CARD_RUN = /(?<![\w.])[3-6]\d{14,15}(?!\w|\.\d)/g
const luhn = (digits: string) => {
  let sum = 0
  for (let i = 0; i < digits.length; i += 1) {
    let digit = Number(digits[digits.length - 1 - i])
    if (i % 2 === 1) digit = digit * 2 > 9 ? digit * 2 - 9 : digit * 2
    sum += digit
  }
  return sum % 10 === 0
}
const card = (run: string, separator: string) => {
  const groups = run.split(separator)
  for (let count = groups.length; count >= 4; count -= 1) {
    const digits = groups.slice(0, count).join('')
    if (digits.length >= 13 && digits.length <= 19 && /^(?:[3-6]|2[2-7])/.test(digits) && luhn(digits)) {
      return ['[card]', ...groups.slice(count)].join(separator)
    }
  }
  return run
}

// M9: one `::` and at least 3 groups, or 8 groups; a digit somewhere (not `a::b`, `std::vector`, `08:34:00`).
const IPV6 = /(?<![\w:.])(?=[0-9A-Fa-f]*:[0-9A-Fa-f]*:)[0-9A-Fa-f:]{3,39}(?![\w:])/g
const ipv6 = (run: string) => {
  const trail = /[^:]:$/.test(run) ? ':' : ''
  const address = run.slice(0, run.length - trail.length)
  const halves = address.split('::')
  const groups = halves.flatMap(half => (half === '' ? [] : half.split(':')))
  if (halves.length > 2 || groups.some(group => !/^[0-9A-Fa-f]{1,4}$/.test(group)) || !/\d/.test(address)) return run
  const fits = halves.length === 2 ? groups.length >= 3 && groups.length <= 7 : groups.length === 8
  return fits ? `[ip]${trail}` : run
}
const OCTET = '(?:25[0-5]|2[0-4]\\d|1\\d\\d|[1-9]?\\d)'
// Not after `v` or `version` (M8: `v1.2.3.4`, `Version=4.0.0.0`).
const IPV4 = new RegExp(`(?<!\\d)(?<!\\d\\.)(?<!\\b[vV](?:ersion|ERSION)?[\\s=:]{0,2})(?:${OCTET}\\.){3}${OCTET}` +
  '(?!\\.?\\d)', 'g')

const AMOUNT = [
  '\\d{1,3}(?:,\\d{3})+(?:\\.\\d+)?', // 1,200.50
  '\\d{1,3}(?:\\.\\d{3})+(?:,\\d+)?', // 1.200,50 (M9)
  '\\d+\\.\\d+', // 4.50
  '\\d+,\\d{2}(?!\\d)', // 30,50 (M9)
  '\\d{2,}', // 30
  '\\d+(?=(?:bn|[kKmM])(?![A-Za-z]))', // 5k (M9)
].join('|')
const MONEY = new RegExp(`[£$€¥]\\s?(?:${AMOUNT})(?:(?:bn|[kKmM])(?![A-Za-z]))?(?![\\d,.]?\\d)` +
  `|(?<![\\w.,])(?:\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.\\d+)?\\s?(?:GBP|USD|EUR)\\b` +
  `|\\b(?:GBP|USD|EUR)\\s?(?:\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.\\d+)?(?![\\d.])`, 'g')
// M8: `$10` inside `{…}` is a field (`awk '{print $10}'`), not money.
const inBraces = (text: string, at: number) => {
  for (let i = at - 1; i >= Math.max(0, at - 200) && text[i] !== '\n'; i -= 1) {
    if (text[i] === '}') return false
    if (text[i] === '{') return true
  }
  return false
}
const money = (hit: string, at: number, text: string) => (/^\$\d+$/.test(hit) && inBraces(text, at) ? hit : '[amount]')

// A run starting `0` with no separator stays a phone even when it is an id (`0012345678`): UK mobiles
// (`07700900123`) carry none, and privacy wins (final M2).
const PHONE = /(?<![0-9A-Za-z_.+])(?:\+\d{1,4}(?:[ -]?\(\d{1,5}\))?|\(\d{1,5}\)|0)(?:[ .-]?\d)+(?![0-9A-Za-z_])/g
// M9: 555-123-4567. Unit 9 F6: one separator throughout, a leading 1; dotted or spaced, the area code starts 2-9 and no
// digit comes just before, so a row of counts stays.
const US_PHONE = /(?<![\w.+-])(?:(?:1[-. ])?\d{3}-\d{3}-\d{4}|(?<!\d[ .])(?:1[-. ])?[2-9]\d{2}([. ])\d{3}\1\d{4})(?![\w-]|\.\d)/g
const FRENCH_PHONE = /^(?:\+33 ?|0)\d(?:\.\d{2}){4}$/ // M9: 01.23.45.67.89
// A date: year first (`2026-10-30`), or day or month first (final M1: `01-10-2026 08:34`).
const DATE = /\d{4}-\d{1,2}-\d{1,2}|(?<!\d)(?:0[1-9]|[12]\d|3[01])([-.])(?:0[1-9]|[12]\d|3[01])\1(?:19|20)\d{2}(?!\d)/

// M2: 9-15 digits; at most one `.`, and none without a `+` or `(` (French pairs aside); never a date inside; not a
// row of single digits (M8: `[0 0 0 0 0 0 0 0 0]`).
const isPhone = (run: string) => {
  const digits = run.replace(/\D/g, '').length
  if (digits < 9 || digits > 15) return false
  if (FRENCH_PHONE.test(run)) return true
  const dots = run.split('.').length - 1
  if (dots > 1 || (dots === 1 && !/[+(]/.test(run))) return false
  if ((run.match(/(?<!\d)\d(?!\d)/g) ?? []).length > 2) return false
  return !DATE.test(run)
}

export const redact = (text: string, words: readonly string[], user?: string): string => {
  let out = printable(text).replace(KEY_BLOCK, '[secret]').replace(TOKEN, '[secret]').replace(JWT, '[secret]')
    .replace(BEARER, '$1[secret]')
    .replace(TOKEN_AUTH, (hit, lead: string, value: string) => (CREDENTIAL.test(value) ? `${lead}[secret]` : hit))
    .replace(BASIC, (hit, lead: string, value: string) => (decodesToPair(value) ? `${lead}[secret]` : hit))
    .replace(URL_PASSWORD, '$1[secret]@').replace(CURL_USER, '$1[secret]')
  out = out.replace(AUTH_HEADER, (hit, lead: string, value: string) => (AFTER_HIDDEN_AUTH.test(value) ? hit : `${lead}[secret]`))
    .replace(COOKIE_HEADER, hideCookie)
    .replace(DATABASE_FLAG, '$1[secret]')
  out = hideLineKeys(hideKeyValues(out)).replace(EMAIL, email)
  out = hideLiterals(out, user, words)
  out = out.replace(HOME, '$1[user]').replace(SLUG, '$1[user]')
  out = out.replace(CARD, card)
    .replace(CARD_SHORT, (hit, first: string, _separator: string, middle: string, last: string) =>
      (luhn(first + middle + last) ? '[card]' : hit))
    .replace(CARD_RUN, run => (luhn(run) ? '[card]' : run))
    .replace(IPV6, ipv6).replace(IPV4, '[ip]').replace(MONEY, money)
  return out.replace(PHONE, run => (isPhone(run) ? '[phone]' : run)).replace(US_PHONE, '[phone]')
}
