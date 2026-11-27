import { expect, test } from 'claude-code/testing'
import { redact } from '../hooks/redact.ts'

// Invented people and places: samq (a home folder), Robin Vale (a name), Northwind (a company), a host.
const WORDS = ['Robin Vale', 'Northwind', 'build7.northwind.lan']

const table = (rows: readonly (readonly [string, string])[], words: readonly string[] = WORDS, user?: string) => {
  for (const [given, wanted] of rows) expect(redact(given, words, user), given).toBe(wanted)
}

test('secrets: key blocks, known token prefixes', () => {
  table([
    ['-----BEGIN OPENSSH ' + 'PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n-----END OPENSSH PRIVATE KEY-----\nnext',
      '[secret]\nnext'],
    ['key:\n-----BEGIN RSA ' + 'PRIVATE KEY-----\nMIIEowIBAAKCAQEA\nAAAB', 'key:\n[secret]'],
    ['use sk-' + 'ant-api03-AbCdEfGhIjKlMnOpQrSt now', 'use [secret] now'],
    ['sk-' + 'proj-0123456789abcdefABCD', '[secret]'],
    ['ghp' + '_0123456789abcdefABCDEF0123456789abcd', '[secret]'],
    ['gho' + '_0123456789abcdefABCDEF0123456789abcd', '[secret]'],
    ['ghs' + '_0123456789abcdefABCDEF0123456789abcd', '[secret]'],
    ['github' + '_pat_11ABCDEFG0123456789_abcdefghijk', '[secret]'],
    ['glpat' + '-AbCdEfGhIjKlMnOpQrSt', '[secret]'],
    ['xoxb' + '-1234567890-abcdefghijkl', '[secret]'],
    ['id AKIA' + 'IOSFODNN7EXAMPLE end', 'id [secret] end'],
    ['AIza' + 'SyA0123456789abcdefghijklmnopqrstuv', '[secret]'],
  ])
})

test('secrets: PGP blocks, npm, Hugging Face, AWS temporary, Slack refresh, Stripe (M5, I3)', () => {
  table([
    ['-----BEGIN PGP ' + 'PRIVATE KEY BLOCK-----\nlQOYBF0123\n-----END PGP PRIVATE KEY BLOCK-----\nnext', '[secret]\nnext'],
    ['npm' + '_abcdefghijklmnopqrstuvwxyz0123456789', '[secret]'],
    ['hf_abcdefghijklmnopqrstuvwxyzABCDEFGH', '[secret]'],
    ['id ASIAIOSFODNN7EXAMPLE end', 'id [secret] end'],
    ['xoxe-1-abcdefghijklmnopqrst', '[secret]'],
    ['use sk' + '_live_51HxYzAbCdEfGhIjKlMnOpQr here', 'use [secret] here'],
    ['rk_test_51HxYzAbCdEfGhIjKlMnOpQr', '[secret]'],
  ])
})

test('secrets: Slack app, Stripe webhook, age, Shopify, Twilio, Telegram tokens; an Azure SAS sig (D-F13)', () => {
  table([
    ['use xapp-1-A0123456789-0123456789012-abcdef now', 'use [secret] now'],
    ['whsec_abcdefghijklmnopqrstuvwxyz012345', '[secret]'],
    [`key ${'AGE-SECRET-KEY-1'}${'QPZRY9X8'.repeat(7)}GF end`, 'key [secret] end'],
    ['shpat_0123456789abcdef0123456789abcdef', '[secret]'],
    ['shpss_0123456789abcdef0123456789abcdef', '[secret]'],
    ['id SK0123456789abcdef0123456789abcdef end', 'id [secret] end'],
    [`bot 123456789:AA${'Bc1dEf2gHi3'.repeat(3)} end`, 'bot [secret] end'],
    ['blob?sv=1&sig=AbCdEf0123456789xyz', 'blob?sv=1&sig=[secret]'],
  ], [])
})

test('secrets: a key then : or = then 8+ characters keeps the key and hides the value', () => {
  table([
    ['export GITHUB_TOKEN=abc123def456', 'export GITHUB_TOKEN=[secret]'],
    ['"api_key": "q1w2e3r4t5y6"', '"api_key": "[secret]"'],
    ['password: hunter2hunter2', 'password: [secret]'],
    ['client-secret=Zx9!Zx9!Zx9!', 'client-secret=[secret]'],
    ['PASSWD=longenough', 'PASSWD=[secret]'],
    ['apiKey = 0123456789', 'apiKey = [secret]'],
  ])
})

test('secrets: the key word inside a longer name, CLI flags, a quoted value with spaces (I3, M6)', () => {
  table([
    ['aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY', 'aws_secret_access_key = [secret]'],
    ['AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY', 'AWS_SECRET_ACCESS_KEY=[secret]'],
    ['SECRET_KEY=django-insecure-abcdefghijklmnop', 'SECRET_KEY=[secret]'],
    ['STRIPE_SECRET_KEY=sk' + '_live_51HxYzAbCdEfGhIjKlMnOpQr', 'STRIPE_SECRET_KEY=[secret]'],
    ['PRIVATE_KEY=0xabcdef0123456789abcdef', 'PRIVATE_KEY=[secret]'],
    ['access_key: AKIDEXAMPLE12345678', 'access_key: [secret]'],
    ['awsSecretAccessKey: "wJalrXUtnFEMI"', 'awsSecretAccessKey: "[secret]"'],
    ['mysql --password hunter2hunter2 -h db', 'mysql --password [secret] -h db'],
    ['mysql --password=hunter2hunter2', 'mysql --password=[secret]'],
    ['gh auth --token abcdefgh12345678 x', 'gh auth --token [secret] x'],
    ['tool --api-key 0123456789abcdef', 'tool --api-key [secret]'],
    ['password: "correct horse battery staple"', 'password: "[secret]"'],
    ["secret='two words here'", "secret='[secret]'"],
  ])
})

test('secrets: short values, prose and look-alike names stay', () => {
  table([
    ['secret: none', 'secret: none'],
    ['token: 1702', 'token: 1702'],
    ['the token is short', 'the token is short'],
    ['tokenizer: whitespace-split', 'tokenizer: whitespace-split'],
    ['max_tokens: 1000', 'max_tokens: 1000'],
    ['tokenizer_config: whitespace-split', 'tokenizer_config: whitespace-split'],
    ['max_tokens_per_request: 100000000', 'max_tokens_per_request: 100000000'],
    ['the password reset instructions', 'the password reset instructions'],
    ['--token --verbose', '--token --verbose'],
    ['a token = short one', 'a token = short one'],
    ['password: none', 'password: none'],
    // M2: a comparison or an arrow is code, no setting: `==`, `===`, `=>` start no value.
    ['if (token === null) return', 'if (token === null) return'],
    ['tokens.map(token => x)', 'tokens.map(token => x)'],
    ['if (password == "") fail()', 'if (password == "") fail()'],
    ['ok = token==expected', 'ok = token==expected'],
  ])
})

// D-F13: password, passwd, pwd, passphrase, secret, token keys in a setting shape (quoted, `=` with no space, a
// `--flag`): any length hides. A quoted value is a setting, so `"none"` hides too; prose above stays.
test('secrets: a short value after a strong key word in a setting, JSON or flag shape hides (D-F13)', () => {
  table([
    ['Server=db;User Id=sa;Password=abc123;', 'Server=db;User Id=sa;Password=[secret]'],
    ['{"password": "hunter2"}', '{"password": "[secret]"}'],
    ['"passphrase":"open"', '"passphrase":"[secret]"'],
    ['password: "none"', 'password: "[secret]"'],
    ["db.secret='s3'", "db.secret='[secret]'"],
    ['mysql --password hunter2 -h db', 'mysql --password [secret] -h db'],
    ['login --pwd=abc1 x', 'login --pwd=[secret] x'],
    ['get?a=1&token=ab12 next', 'get?a=1&token=[secret] next'],
    ['set passwd=x', 'set passwd=[secret]'],
    ['"password": ""', '"password": ""'],
  ], [])
})

test('secrets: bearer and basic credentials, JWTs, a password in a URL (I4)', () => {
  const jwt = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.' +
    'dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U'
  table([
    [`curl -H "Authorization: Bearer ${jwt}" x`, 'curl -H "Authorization: Bearer [secret]" x'],
    ['Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456', 'Authorization: Bearer [secret]'],
    [`token ${jwt}`, 'token [secret]'],
    ['Authorization: Basic dXNlcjpwYXNz', 'Authorization: Basic [secret]'],
    ['postgres://admin:S3cr3t!x@db.example.com:5432/app', 'postgres://admin:[secret]@db.example.com:5432/app'],
    ['https://robin:pa55word@x.example/', 'https://robin:[secret]@x.example/'],
    ['Basic Authentication is simple', 'Basic Authentication is simple'],
    ['Bearer tokens expire', 'Bearer tokens expire'],
    ['http://localhost:8080/path', 'http://localhost:8080/path'],
  ], [])
})

test('emails', () => {
  table([
    ['mail robin.vale@northwind.example now', 'mail [email] now'],
    ['<a.b+c@mail.example.co.uk>', '<[email]>'],
    ['email=robin%40northwind.example&x=1', 'email=[email]&x=1'],
  ], [])
})

test('the home folder user: four spellings, escaped, spaced, lower case, and the projects slug', () => {
  table([
    ['C:\\Users\\samq\\proj\\a.ts', 'C:\\Users\\[user]\\proj\\a.ts'],
    ['C:/Users/samq/proj', 'C:/Users/[user]/proj'],
    ['/mnt/c/Users/samq/proj', '/mnt/c/Users/[user]/proj'],
    ['/home/samq/proj', '/home/[user]/proj'],
    ['/Users/samq/proj', '/Users/[user]/proj'],
    ['"C:\\\\Users\\\\samq\\\\proj"', '"C:\\\\Users\\\\[user]\\\\proj"'],
    ['C:\\Users\\Robin Q\\Documents\\x', 'C:\\Users\\[user]\\Documents\\x'],
    ['c:\\users\\samq', 'c:\\users\\[user]'],
    ['C:\\Users\\samq is mine', 'C:\\Users\\[user] is mine'],
    ['projects\\c--Users-samq-Dev-proj\\x.jsonl', 'projects\\c--Users-[user]-Dev-proj\\x.jsonl'],
    ['projects/D--Users-samq-x', 'projects/D--Users-[user]-x'],
    ['projects/-home-samq-proj', 'projects/-home-[user]-proj'],
  ], [])
})

test('the home folder user: a full stop or bracket after it stays; URL-encoded paths (M10, M7)', () => {
  table([
    ['see C:\\Users\\samq.', 'see C:\\Users\\[user].'],
    ['(C:\\Users\\samq)', '(C:\\Users\\[user])'],
    ['C:\\Users\\sam.q\\x', 'C:\\Users\\[user]\\x'],
    ['C%3A%5CUsers%5Csamq%5Cx', 'C%3A%5CUsers%5C[user]%5Cx'],
    ['%2Fhome%2Fsamq%2Fproj', '%2Fhome%2F[user]%2Fproj'],
    ['C%3A%5CUsers%5CRobin%20Q%5Cx', 'C%3A%5CUsers%5C[user]%5Cx'],
  ], [])
})

test('the home folder user as a word: ls -l, a spaced profile, its slug; under 3 characters ignored (I5)', () => {
  table([
    ['-rw-r--r-- 1 samq staff 1234 Oct 30 a.txt', '-rw-r--r-- 1 [user] staff 1234 Oct 30 a.txt'],
    ['whoami: SAMQ', 'whoami: [user]'],
    ['samqs and xsamq', 'samqs and xsamq'],
  ], [], 'samq')
  table([
    ['    Directory: C:\\Users\\Robin Q', '    Directory: C:\\Users\\[user]'],
    ['projects\\c--Users-Robin-Q-Dev-proj', 'projects\\c--Users-[user]-Dev-proj'],
    ['Robin Q wrote it', '[user] wrote it'],
  ], [], 'Robin Q')
  table([['c--Users-sam-q-Dev-proj and sam.q', 'c--Users-[user]-Dev-proj and [user]']], [], 'sam.q')
  table([['al is here', 'al is here']], [], 'al')
})

test('words: whole, any case; a name of several words whole', () => {
  table([
    ['Robin Vale wrote this', '[name] wrote this'],
    ['robin vale and ROBIN  VALE', '[name] and [name]'],
    ['Robin alone', 'Robin alone'],
    ["Northwind's plan", "[name]'s plan"],
    ['northwindish and unnorthwind', 'northwindish and unnorthwind'],
    ['ssh build7.northwind.lan', 'ssh [name]'],
    ['mcp__northwind__search', 'mcp__[name]__search'],
    ['a', 'a'],
  ])
  table([['a b c', 'a b c']], ['a', ' ', ''])
})

test('words in square brackets are hidden; only the labels themselves are kept (I2)', () => {
  table([
    ['see [Northwind](https://github.com/x/northwind)', 'see [[name]](https://github.com/x/[name])'],
    ['[northwind]\nregion = eu-west-2', '[[name]]\nregion = eu-west-2'],
    ['[[Northwind]]', '[[[name]]]'],
  ])
  table([
    ['[user] and user', '[user] and [name]'],
    ['[hidden 2] [email] 2 [hidden]', '[hidden 2] [email] 2 [hidden]'],
    ['[users] [hiddenx] [Name]', '[[name]] [hiddenx] [[name]]'],
  ], ['user', 'users', 'hidden 2', 'email', 'name'])
})

test('IPv4', () => {
  table([
    ['connect 192.168.1.20 now', 'connect [ip] now'],
    ['at 10.0.0.1.', 'at [ip].'],
    ['127.0.0.1:8080', '[ip]:8080'],
    ['1.2.3.4.5', '1.2.3.4.5'],
    ['999.1.1.1', '999.1.1.1'],
  ], [])
})

test('IPv6 (M9)', () => {
  table([
    ['from 2a02:c7f:1234:5600::1 now', 'from [ip] now'],
    ['2001:0db8:85a3:0000:0000:8a2e:0370:7334', '[ip]'],
    ['[fe80::1ff:fe23:4567:890a]:8080', '[[ip]]:8080'],
  ], [])
})

test('money', () => {
  table([
    ['£1,200 a month', '[amount] a month'],
    ['$4.50', '[amount]'],
    ['€30', '[amount]'],
    ['¥1500', '[amount]'],
    ['$2.5m and $40k and $30bn', '[amount] and [amount] and [amount]'],
    ['300 GBP', '[amount]'],
    ['USD 1,000', '[amount]'],
    ['12.50 EUR', '[amount]'],
  ], [])
})

test('money: one digit with k or m, European decimals (M9)', () => {
  table([
    ['$5k and $3m', '[amount] and [amount]'],
    ['€1.200,50 paid', '[amount] paid'],
    ['€30,50', '[amount]'],
    ['{"price": "$4.50"}', '{"price": "[amount]"}'],
  ], [])
})

test('phone numbers', () => {
  table([
    ['call +44 20 7946 0958 today', 'call [phone] today'],
    ['+44 (0)20 7946 0958', '[phone]'],
    ['020 7946 0958', '[phone]'],
    ['(555) 123-4567', '[phone]'],
    ['+1-555-123-4567', '[phone]'],
    ['07946095800', '[phone]'],
    ['+44.2079460958', '[phone]'],
  ], [])
})

test('phone numbers: US with no lead, French dotted (M9)', () => {
  table([
    ['call 555-123-4567 now', 'call [phone] now'],
    ['01.23.45.67.89', '[phone]'],
    ['+33 1.23.45.67.89', '[phone]'],
  ], [])
})

test('card numbers: 13-19 digits in groups of 4, Luhn-valid (M9)', () => {
  table([
    ['card 4111 1111 1111 1111 ok', 'card [card] ok'],
    ['4111-1111-1111-1111', '[card]'],
    ['5555 5555 5555 4444', '[card]'],
    ['4111 1111 1111 1111 2026', '[card] 2026'],
    ['4111 1111 1111 1111 2a02', '[card] 2a02'],
  ], [])
})

test('control characters: escape sequences and C0/C1 controls dropped, tab and newline kept (C1)', () => {
  table([
    ['\u001b[31mC:\\Users\\samq\\proj\u001b[0m', 'C:\\Users\\[user]\\proj'],
    ['\u001b[1;32m✓\u001b[0m 3 passed', '✓ 3 passed'],
    ['a\u0000b\u0007c\u007fd', 'abcd'],
    ['\u001b]0;title\u0007after', 'after'],
    ['\u001b]8;;https://x.example\u001b\\link\u001b]8;;\u001b\\ end', 'link end'],
    ['\u009b31mred', 'red'],
    ['\u001b(Bplain', 'plain'],
    ['lone \u001b esc', 'lone  esc'],
    ['end \u001b', 'end '],
    ['tab\there\nnext', 'tab\there\nnext'],
    ['a\r\nb\rc', 'a\nb\nc'],
  ], [])
})

test('what must not change', () => {
  const same = [
    '874ae8c', '7b2245a4', '0123456789abcdef0123456789abcdef01234567', '0123456789abcdef',
    '2.1.312', '10.0.26300', 'v1.2.3', '2026-10-30', '(1) 2026-10-30', '08:34', '00:01:23',
    'file.ts:1234', 'localhost:8080', 'port 3000', '1702 passed', '1,234,567 tokens', 'took 1h 23m 4s', '250ms',
    '0.000123456', '0.5s', '$1', 'echo $1 $2 $9', '£5', '+12 -3', 'PID 27664', 'Robin', '[name] [user] [email]',
    '0.0123456789',
  ]
  table(same.map(text => [text, text] as const))
})

test('what must not change: look-alikes of the newer shapes (M8, M9)', () => {
  const same = [
    'assembly version 4.0.0.0', 'v1.2.3.4', 'Version=4.0.0.0', "awk '{print $10}'", '${10}',
    '[0 0 0 0 0 0 0 0 0]', 'git@github.com:octo/repo.git', 'logo@2x.png',
    '08:34:00', '2026-10-30T08:34:00Z', '12:34:56.789', 'std::vector', 'a::b', 'fe80::1', '::1',
    '2023 2024 2025 2026', '1111 2222 3333 4444', '4111 1111 1111 1112', '1234-5678', '555-1234', '123-45-6789',
    '12345678-1234-1234-1234-123456789012', 'Python 3.12.1', `sha256:${'ab'.repeat(32)}`, '$5km', '$1.2.3',
  ]
  table(same.map(text => [text, text] as const))
})

test('redacting twice changes nothing more', () => {
  for (const text of ['C:\\Users\\samq\\x robin.vale@northwind.example Robin Vale +44 20 7946 0958 $4.50',
    'password=hunter2hunter2 10.0.0.1', '4111 1111 1111 1111 2a02:c7f:1234:5600::1 $5k 555-123-4567',
    'Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456 postgres://a:b1234567@h.example/x',
    'PASSWORD=Pa ss word\nredis://:mypassword@localhost:6379 curl -u admin:hunter2hunter2 4111111111111111',
    'Authorization: token 0123456789abcdef0123456789abcdef01234567 Basic YWRtaW46aHVudGVyMg==']) {
    const once = redact(text, WORDS, 'samq')
    expect(redact(once, WORDS, 'samq')).toBe(once)
  }
})

test('long unbroken runs redact in linear time (M11)', () => {
  const started = Date.now()
  for (const run of ['a'.repeat(150_000), '/'.repeat(40_000), 'a:'.repeat(50_000), '0'.repeat(100_000)]) {
    redact(run, WORDS, 'samq')
  }
  expect(Date.now() - started).toBeLessThan(1_000)
})

test('one literal pass: home user and words, longest first, each hit labelled by its list (final I-1)', () => {
  table([
    ['ask Sam Quinn in C:\\Users\\Sam\\x', 'ask [name] in C:\\Users\\[user]\\x'],
    ['Author: Sam Quinn <aq@mail.example>', 'Author: [name] <[email]>'],
    ['SAM  QUINN, then sam alone', '[name], then [user] alone'],
  ], ['Sam Quinn'], 'Sam')
  table([['Robin Vale wrote it', '[name] wrote it']], ['Robin Vale'], 'Robin')
  table([['samq and samq', '[user] and [user]']], ['samq'], 'samq')
  // A word that is a home path's parent stays for the path rule, which then hides the folder after it.
  table([
    ['/home/robin/proj', '/home/[user]/proj'],
    ['C:\\Users\\robin\\x', 'C:\\Users\\[user]\\x'],
    ['projects/c--Users-robin-x', 'projects/c--Users-[user]-x'],
    ['home and users', '[name] and [name]'],
  ], ['home', 'Users'])
})

test('secrets: a key word with digits after it, ending a part, or PASS (final I-2)', () => {
  table([
    ['run PGPASSWORD=hunter2hunter2 psql', 'run PGPASSWORD=[secret] psql'],
    ['run DB_PASS=hunter2hunter2 x', 'run DB_PASS=[secret] x'],
    ['export TOKEN2=abcdefghij', 'export TOKEN2=[secret]'],
    ['AUTHTOKEN: abcdefghij12', 'AUTHTOKEN: [secret]'],
    ['api_key2 = q1w2e3r4t5y6', 'api_key2 = [secret]'],
  ], [])
  table([
    ['max_tokens=4096', 'max_tokens=4096'],
    ['run max_tokens=100000000', 'run max_tokens=100000000'],
    ['run tokens=12345678 tokenizer=whitespace-split', 'run tokens=12345678 tokenizer=whitespace-split'],
    ['run bypass=12345678 compass: northnorth', 'run bypass=12345678 compass: northnorth'],
  ], [])
})

test('secrets: a URL password with an empty user (final I-3)', () => {
  table([
    ['redis://:mypassword@localhost:6379', 'redis://:[secret]@localhost:6379'],
    ['REDIS_URL is redis://:mypassword@redis.example.com:6379/0', 'REDIS_URL is redis://:[secret]@redis.example.com:6379/0'],
    ['http://localhost:8080/path', 'http://localhost:8080/path'],
  ], [])
})

test('secrets: `Authorization: token` credentials, GitHub classic and DRF (final M3)', () => {
  table([
    ['Authorization: token 0123456789abcdef0123456789abcdef01234567', 'Authorization: token [secret]'],
    ['-H "Authorization: Token abcdef0123456789abcdef"', '-H "Authorization: Token [secret]"'],
    ['the token internationalization', 'the token internationalization'],
  ], [])
})

test('secrets: session, cookie and auth names (final M4)', () => {
  table([
    ['Set-Cookie: session=abcdef0123456789abcdef; Path=/', 'Set-Cookie: [secret]'],
    ['run sessionid=abcdef0123456789 x', 'run sessionid=[secret] x'],
    ['"auth": "abcdef0123456789"', '"auth": "[secret]"'],
    ['author: Sam Ode', 'author: Sam Ode'],
  ], [])
})

test('secrets: code reading a secret stays; Basic only when it decodes to user:password (final M5)', () => {
  table([
    ['secret = os.environ["SECRET"]', 'secret = os.environ["SECRET"]'],
    ["token = os.getenv('TOKEN')", "token = os.getenv('TOKEN')"],
    ['Basic HTTPAuth', 'Basic HTTPAuth'],
    ['Basic 12345678', 'Basic 12345678'],
    ['Authorization: Basic YWRtaW46aHVudGVyMg==', 'Authorization: Basic [secret]'],
    ['Authorization: Basic YWRtaW46aHVudGVyMg', 'Authorization: Basic [secret]'],
    ['curl -d "user=x&password=hunter2hunter2"', 'curl -d "user=x&password=[secret]"'],
  ], [])
})

test('emails: a local part over 64 characters is no address, so the whole run stays (final M6)', () => {
  table([
    [`${'x'.repeat(70)}@x.example`, `${'x'.repeat(70)}@x.example`],
    [`${'x'.repeat(64)}@x.example`, '[email]'],
  ], [])
})

test('emails: an ssh:// remote is a remote, like git@host: (final M7)', () => {
  table([
    ['ssh://git@github.com/x/y.git', 'ssh://git@github.com/x/y.git'],
    ['git clone ssh://git@github.com:22/x/y.git', 'git clone ssh://git@github.com:22/x/y.git'],
    ['ssh://robin@host.example/x', 'ssh://[email]/x'],
  ], [])
})

test('phone numbers: a day-first date and time is no phone; a UK mobile with no separator is (final M1, M2)', () => {
  table([
    ['01-10-2026 08:34', '01-10-2026 08:34'],
    ['05-10-2026 14:22:01 done', '05-10-2026 14:22:01 done'],
    ['07-31-2026 08:34', '07-31-2026 08:34'],
    ['call 07700900123', 'call [phone]'],
  ], [])
})

test('secrets: curl -u and --user keep the user, hide the password (T2-F1)', () => {
  table([
    ['curl -u admin:hunter2hunter2 https://x.example', 'curl -u admin:[secret] https://x.example'],
    ['curl --user admin:pw x', 'curl --user admin:[secret] x'],
    ['curl --user=admin:pw x', 'curl --user=admin:[secret] x'],
    ['git push -u origin main', 'git push -u origin main'],
  ], [])
})

test('card numbers: an unbroken run of 15-16 digits, card network, Luhn (T2-F2)', () => {
  table([
    ['card 4111111111111111 ok', 'card [card] ok'],
    ['amex 378282246310005', 'amex [card]'],
    ['ms 1730275200000', 'ms 1730275200000'],
    ['us 1730275200000000', 'us 1730275200000000'],
    ['id 4111111111111112', 'id 4111111111111112'],
  ], [])
})

test('secrets: a line-start KEY=value with a key word hides to the end of the line (T2-F3)', () => {
  table([
    ['PASSWORD=Pa ss word', 'PASSWORD=[secret]'],
    ['PGPASSWORD=hunter2hunter2 psql', 'PGPASSWORD=[secret]'],
    ['export DB_PASS=a b c\nnext', 'export DB_PASS=[secret]\nnext'],
    ['      - POSTGRES_PASSWORD=Pa ss', '      - POSTGRES_PASSWORD=[secret]'],
    ['+API_KEY=two words', '+API_KEY=[secret]'],
    ["secret='two words here'", "secret='[secret]'"],
    ['PASSWORD="Pa ss"', 'PASSWORD="[secret]"'],
    ['NOTE=Pa ss word', 'NOTE=Pa ss word'],
    ['max_tokens=4096', 'max_tokens=4096'],
    ['PASSWORD=', 'PASSWORD='],
  ], [])
})

test('secrets: JSON-escaped pairs, a quote early in a value (unit 9 F1)', () => {
  table([
    ['curl -d "{\\"password\\":\\"hunter2hunter2\\"}"', 'curl -d "{\\"password\\":\\"[secret]\\"}"'],
    ['{"body":"{\\"token\\":\\"abcdefgh12\\",\\"n\\":1}"}', '{"body":"{\\"token\\":\\"[secret]\\",\\"n\\":1}"}'],
    ['{\\\\\\"secret\\\\\\":\\\\\\"abcdefgh12\\\\\\"}', '{\\\\\\"secret\\\\\\":\\\\\\"[secret]\\\\\\"}'],
    ['run password="ab"cdefghij" x', 'run password="[secret]" x'],
    ['run password=abc"defghijk x', 'run password=[secret] x'],
    ['run password="pa\\"ss word1" x', 'run password="[secret]" x'],
    ["run secret='a'bcdefghij' x", "run secret='[secret]' x"],
    ['x password=\\abcdefghijkl', 'x password=[secret]'],
    // D-F13: a short quoted token now hides; the scan still stops at its closing quote, so the next pair stays.
    ['{"token":"abc","model":"claude"}', '{"token":"[secret]","model":"claude"}'],
    ['{\\"token\\":\\"abc\\",\\"model\\":\\"claude\\"}', '{\\"token\\":\\"[secret]\\",\\"model\\":\\"claude\\"}'],
    ['run token="abc" other="abcdefghij"', 'run token="[secret]" other="abcdefghij"'],
    // M3: a key word not strong keeps a short quoted value (under 8, as prose), and the next pair still reads right.
    ['{"api_key":"abc","model":"claude"}', '{"api_key":"abc","model":"claude"}'],
  ], [])
})

test('secrets: Authorization to the line end, the whole Cookie value, a database -p flag (unit 9 F1)', () => {
  table([
    ['Authorization: Digest username="a", nonce="b"\nnext', 'Authorization: Digest [secret]\nnext'],
    ['Proxy-Authorization: ApiKey abc', 'Proxy-Authorization: ApiKey [secret]'],
    ['Authorization: Bearer abc123', 'Authorization: Bearer [secret]'],
    ['Authorization: AWS4-HMAC-SHA256 Credential=AKID/x, Signature=ab', 'Authorization: [secret] [secret]'],
    ['the authorization header is missing', 'the authorization header is missing'],
    ['Cookie: theme=dark; sid=abcdefgh12345', 'Cookie: [secret]'],
    ['curl -H "Cookie: a=1; sid=abcdefgh12345" x', 'curl -H "Cookie: [secret]'],
    ["Cookie: sessionid='abcdef1234567890'; other=abcdef1234567890", 'Cookie: [secret]'],
    ['Set-Cookie: session="abcdef1234567890"; Path=/; other=abcdef1234567890', 'Set-Cookie: [secret]'],
    ['"Cookie": "a=1; sid=abcdefgh", "next": "x"', '"Cookie": "[secret]", "next": "x"'],
    ['"Cookie": "abc", "next": "abcdefghijkl"', '"Cookie": "abc", "next": "abcdefghijkl"'],
    ['Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456, Signature=abcdef123456', 'Authorization: Bearer [secret]'],
    ['-H "Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456" next', '-H "Authorization: Bearer [secret]" next'],
    ['{\\"Cookie\\":\\"a=1; sid=abcdefgh\\"}', '{\\"Cookie\\":\\"[secret]\\"}'],
    ['cookie: none', 'cookie: none'],
    ['mysql -u root -pSecret db', 'mysql -u root -p[secret] db'],
    ['mysqldump -h x "-p" -p\'a b\' db', 'mysqldump -h x "-p" -p[secret] db'],
    ['mysql -P3306 -p db', 'mysql -P3306 -p db'],
    ['psql -p 5432 db', 'psql -p 5432 db'],
    ['mysql -u x; ls -pfoo', 'mysql -u x; ls -pfoo'],
  ], [])
})

test('secrets: a final key part, credentials (unit 9 F2)', () => {
  table([
    ['APP_KEY=base64abcdefgh', 'APP_KEY=[secret]'],
    ['run ENCRYPTION_KEY=abcdefghijkl x', 'run ENCRYPTION_KEY=[secret] x'],
    ['Protocol=https;AccountName=x;AccountKey=abc123def456==;EndpointSuffix=core', 'Protocol=https;AccountName=x;AccountKey=[secret]'],
    ['tool --signing-key abcdefghijkl', 'tool --signing-key [secret]'],
    ['credential: abcdefghij', 'credential: [secret]'],
    ['DB_CREDS=abcdefghij', 'DB_CREDS=[secret]'],
    ['run creds=abcdefghij', 'run creds=[secret]'],
    ['"primaryKey": "abcdefghijkl"', '"primaryKey": "[secret]"'],
    ['"secondaryKey": "abcdefghijkl"', '"secondaryKey": "[secret]"'],
    ['run APP_KEY_1=abcdefghijkl', 'run APP_KEY_1=[secret]'],
    ['primary_key: true', 'primary_key: true'],
    ['foreign_key=account_id_ref', 'foreign_key=account_id_ref'],
    ['sortKey: created_at_time', 'sortKey: created_at_time'],
    ['public_key: abcdefghijkl', 'public_key: abcdefghijkl'],
    ['key: abcdefghij', 'key: abcdefghij'],
    ['monkey: abcdefghij', 'monkey: abcdefghij'],
    ['keyboard_layout: qwertyuiop', 'keyboard_layout: qwertyuiop'],
  ], [])
})

test('secrets: more bare token shapes (unit 9 F3)', () => {
  table([
    ['ghu' + '_0123456789abcdefABCDEF0123456789abcd', '[secret]'],
    ['ghr' + '_0123456789abcdefABCDEF0123456789abcd', '[secret]'],
    ['ya29.a0AfH6SMB0123456789abcdef', '[secret]'],
    ['SG.abcdefghijklmnopqrstuv.abcdefghijklmnopqrstuvwxyz0123', '[secret]'],
    ['pypi-AgEIcHlwaS5vcmcCJGFiY2Rl', '[secret]'],
    ['dop_v1_0123456789abcdef0123456789abcdef', '[secret]'],
    ['pypi-simple-index-server-01', 'pypi-simple-index-server-01'],
    ['ya29.x SG.small', 'ya29.x SG.small'],
  ], [])
})

test('emails: non-ASCII letters (unit 9 F4)', () => {
  table([
    ['mail josé@example.com now', 'mail [email] now'],
    ['sam@münchen.de', '[email]'],
    ['名前@example.jp', '[email]'],
    ['logo@2x.png', 'logo@2x.png'],
  ], [])
})

test('card numbers: Amex and Diners grouping, Luhn (unit 9 F5)', () => {
  table([
    ['amex 3782 822463 10005 ok', 'amex [card] ok'],
    ['3782-822463-10005', '[card]'],
    ['diners 3056 930902 5904', 'diners [card]'],
    ['3782 822463 10006', '3782 822463 10006'],
    ['1782 822463 10005', '1782 822463 10005'],
    ['3782 822463-10005', '3782 822463-10005'],
  ], [])
})

test('phone numbers: US with dots, spaces, a leading 1 (unit 9 F6)', () => {
  table([
    ['call 555.123.4567 now', 'call [phone] now'],
    ['call 555 123 4567 now', 'call [phone] now'],
    ['1-555-123-4567', '[phone]'],
    ['1.555.123.4567', '[phone]'],
    ['1 555 123 4567', '[phone]'],
    ['123-456-7890', '[phone]'],
    ['row 42 555-123-4567', 'row 42 [phone]'],
    ['555-123-4567 555-987-6543', '[phone] [phone]'],
    ['1 555-123-4567', '[phone]'],
    ['42 555.123.4567', '42 555.123.4567'],
    ['100 200 3000', '100 200 3000'],
    ['555 123-4567x', '555 123-4567x'],
    ['555.123 4567', '555.123 4567'],
    ['7 555 123 4567', '7 555 123 4567'],
    ['2026.10.31', '2026.10.31'],
    ['x-555-123-4567', 'x-555-123-4567'],
  ], [])
})

test('the unit 9 shapes: redacting twice changes nothing more; long runs stay linear', () => {
  for (const text of ['curl -d "{\\"password\\":\\"hunter2hunter2\\"}"', 'Authorization: Digest a="b", c="d"',
    'Authorization: AWS4-HMAC-SHA256 Credential=AKID/x', 'Cookie: a=1; sid=abcdefgh12345', 'mysql -pSecret db',
    'APP_KEY=base64abcdefgh', 'run password="ab"cdefghij" x', 'josé@example.com 3782 822463 10005 555.123.4567']) {
    const once = redact(text, [])
    expect(redact(once, [])).toBe(once)
  }
  const started = Date.now()
  for (const run of ['password="' + 'a"'.repeat(50_000), 'password=' + '\\'.repeat(100_000), 'mysql '.repeat(20_000),
    'Authorization: x '.repeat(10_000), 'é'.repeat(100_000), '5 '.repeat(50_000), `token:"${'\\"'.repeat(50_000)}`]) {
    redact(run, [])
  }
  expect(Date.now() - started).toBeLessThan(1_000)
})
