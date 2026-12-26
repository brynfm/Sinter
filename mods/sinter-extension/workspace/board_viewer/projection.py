"""Pure, read-only projection of a decoded Sinter Board. Keys are local display anchors."""
import hashlib
import re

from .display_text import clean as visible_text
from .timestamps import parse_timestamp

# A UUID can be embedded in a label. Recognize path roots after punctuation as
# well as spaces, but keep ordinary fractions and words like read/write.
_PRIVATE = re.compile(r'(?i)[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}'
                      r'|(?:^|[\W_])(?:[a-z]:|\.{1,2}|~)?[\\/]\S|://')
_LIMIT = 2048
_STAGES = ('intake', 'spec', 'plan', 'build', 'review', 'gates')
# Role lines (j529 D2/D5). Enum values copy sessions_role_lines (pinned by test_role_lines, never imported).
STATES = ('held', 'holder-gone', 'vacant', 'reserved')
HOWS = ('holds', 'claim', 'owner-takeover', 'setup', 'none')
CHAT_MODES = ('running', 'resume', 'recover', 'picker', 'none', 'unknown')
ROLES_VERSION = 1
ROLES_MAX = 64
ROLE_MEMBERS_MAX = 128
ROLE_LABEL_MAX = 200  # raw label length; over it -> blanked to its fallback, never drops roles
ABSENT = object()  # a role field older data lacks, or one of a wrong type
_ROLE_ID = re.compile(r'[0-9A-Za-z][0-9A-Za-z-]*')
# j614 S6 T3: a member's chat state (sessions_role_lines.CHAT_STATES), in board order; the board's tool -> row source.
CHAT_STATES = ('busy', 'idle', 'quiet', 'closed')
_OUTSIDE_ROWS = (('antigravity', 'Antigravity'), ('piSessions', 'Pi'))
_STUCK = 'stuck'  # a request with no ask number: its key ends in this, its ref is empty
_SOURCES = {'claude': 'Claude Code', 'antigravity': 'Antigravity', 'pi': 'Pi', 'codex': 'Codex'}


def _check(ok):
    if not ok:
        raise ValueError('Invalid board snapshot')


def _object(value):
    _check(type(value) is dict)
    return value


def _rows(value):
    _check(type(value) is list and len(value) <= _LIMIT and all(type(r) is dict for r in value))
    return value


def _flag(row, field, default=False):
    value = row.get(field, default)
    _check(type(value) is bool)
    return value


def _number(value, minimum=1):
    _check(type(value) is int and minimum <= value <= 2**53 - 1)
    return value


def _string(value):
    _check(type(value) is str and len(value) <= 16384)
    return value


def _line(value, limit=240):
    clean = visible_text(_string(value))
    if _PRIVATE.search(clean):
        return ''
    return clean if len(clean) <= limit else clean[:limit - 1] + '…'


def _timestamp(value):
    at = _string(value)
    _check(re.fullmatch(r'[0-9T:.+Z-]{16,40}', at))
    try:
        _check(parse_timestamp(at).tzinfo is not None)
    except ValueError:
        raise ValueError('Invalid board timestamp') from None
    return at


def _identity(row):
    token = _string(row.get('id'))
    _check(re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', token))
    return token


def _name(row, fallback):
    name = row.get('name')
    label = _line(name, 80) if name is not None else ''
    token = _identity(row)
    if not label or label in (token, token[:8]) or re.fullmatch('[0-9a-fA-F]{8}', label):
        return fallback
    return label


def _key(source, row):
    data = source + '\0' + _identity(row)
    return 's' + hashlib.sha256(data.encode('ascii')).hexdigest()[:24]


def owner_index(data, section, row):
    """Find one session in the full snapshot. An ask belongs to its sender, even if it blocks another job."""
    ref = row.get('ref')
    if not isinstance(ref, str):
        return None
    if section == 'jobs':
        links = data.get('jobOwners')
        if not isinstance(links, dict) or row.get('key') != ref or not re.fullmatch(r'j[1-9][0-9]*', ref):
            return None
        key = links.get(ref)
    elif section == 'needs':
        if not isinstance(row.get('key'), str) or not re.fullmatch(r'(a[1-9][0-9]*)?', ref):
            return None
        key, _, suffix = row['key'].partition(':')
        if suffix != (ref or _STUCK):
            return None
    else:
        return None
    if not isinstance(key, str) or not re.fullmatch(r's[0-9a-f]{24}', key):
        return None
    matches = [i for i, session in enumerate(data['sessions']) if session['key'] == key]
    return matches[0] if len(matches) == 1 else None


def blocked_index(data, row):
    """Resolve a visible request's exact open job in the full snapshot, independently of its owner."""
    links = data.get('requestJobs')
    if not isinstance(links, dict) or owner_index(data, 'needs', row) is None:
        return None
    key = row['key']
    if sum(r['key'] == key for r in data['needs']) != 1:
        return None
    ref = links.get(key)
    if not isinstance(ref, str) or not re.fullmatch(r'j[1-9][0-9]*', ref):
        return None
    matches = [i for i, job in enumerate(data['jobs']) if job['ref'] == ref]
    if len(matches) == 1 and data['jobs'][matches[0]]['key'] == ref:
        return matches[0]
    return None


def _row(key, ref, title, source, state, detail=''):
    return dict(key=key, ref=ref, title=title, source=source, state=state, detail=detail)


def _state(row, status):
    state = row.get('state')
    if state is not None:
        _string(state)
    busy = _flag(row, 'isBusy', state == 'busy')
    if _flag(row, 'unverified'):
        return 'Unknown'
    if state == 'waiting':
        return 'Waiting for you'
    if busy:
        return 'Busy'
    if row.get('park') is not None:
        _object(row['park'])
        return 'Parked'
    if _string(status.get('stuck', '')) and not _flag(status, 'stuckAnswered'):
        kind = status.get('stuckKind', '')
        _check(kind in ('', 'user', 'session', 'blocked'))
        if kind == 'session':
            return 'Waiting on session'
        return 'Blocked' if kind == 'blocked' else 'Waiting for you'
    return 'Idle' if state == 'idle' else 'Unknown'


def _outside(row):
    quiet = row.get('quietSeconds')
    busy = row.get('busy')
    _check(busy is None or type(busy) is bool)
    if quiet is not None:
        _number(quiet, 0)
        return 'Quiet'
    if 'seenAt' in row and row['seenAt'] is None:
        return 'Never seen'
    if 'seenAt' in row:
        _string(row['seenAt'])
    return 'Busy' if busy else 'Idle' if busy is False else 'Unknown'


def _asks(holder, session, name, seen, blocks, visible):
    for ask in _rows(holder.get('asks', [])):
        ref = 'a' + str(_number(ask.get('id')))
        key = session + ':' + ref
        _check(key not in seen and len(seen) < _LIMIT)
        seen.add(key)
        if _flag(ask, 'answered'):
            continue
        # The producer selects the representative. Never echo the other member's name or ID.
        if 'sameAs' in ask:
            _check(_string(ask['sameAs']).strip())
            continue
        # Only an explicitly empty run denotes a question. Never reuse a command's why.
        run = _string(ask.get('run'))
        at_pc, dialog = _flag(ask, 'atPc'), _flag(ask, 'dialog')
        at_pc = at_pc or dialog
        now, later = _flag(ask, 'now'), _flag(ask, 'later')
        state = 'At PC' if at_pc else 'Now' if now else 'Later' if later else 'Open'
        title = 'Command request' if run else _line(ask.get('why'), 160) or 'Question'
        info = ['Only available on this machine.'] if at_pc else []
        if ask.get('blocks') is not None:
            target = 'j' + str(_number(ask['blocks']))
            if target in visible:
                info.append(f"Blocks {target}.")
                if blocks is not None:
                    blocks[key] = target
        yield _row(key, ref, title, name, state, ' '.join(info))


def _outside_questions(board, waiting, sessions, seen):
    """What an Antigravity or Pi chat waits on the user for: the board's list alone holds it, as they file no asks.
    Its words come marked as outside text."""
    senders = {_identity(row): _key(source, row) for field, source in _OUTSIDE_ROWS for row in _rows(board.get(field, []))}
    for item in _rows(waiting.get('items', [])):
        own = item.get('own')
        if item.get('kind') != 'stuck' or own is None or not _flag(_object(own), 'outside'):
            continue
        sender = senders.get(_string(item.get('session')))
        if sender is None:
            continue  # no row to answer in: the count still says one more
        key = sender + ':' + _STUCK
        _check(key not in seen and len(seen) < _LIMIT)
        seen.add(key)
        yield _row(key, '', _line(own.get('why'), 160) or 'Question', sessions[sender]['title'], 'Open')


def _plan_count(plan):
    """Six digits per count fit the smallest supported inspector. Invalid optional data stays absent."""
    if type(plan) is dict:
        done, total = plan.get('done'), plan.get('total')
        if type(done) is int and type(total) is int and 0 <= done <= total <= 999_999 and total > 0:
            return f'Plan {done}/{total}'
    return ''


class _JobRow(dict):
    """Keep sort priority and the indivisible count separate for terminal layout, outside the v1 fields."""

    def __init__(self, fields, current, progress):
        super().__init__(fields)
        self.current = current
        self.note = self['detail']
        self.progress = progress
        if progress:
            self['detail'] = ' · '.join(filter(None, (self.note, progress)))


def _publishable(job):
    """BoardJob publishes clearedAt, not the store's cleared_by. Older ordinary rows have neither."""
    if 'cleared_at' in job or 'cleared_by' in job:
        return False  # Never treat partial storage rows as legacy BoardJobs.
    if 'origin' not in job:
        return 'clearedAt' not in job and 'clearedBy' not in job
    when = job.get('clearedAt')
    if job['origin'] != 'external':
        return (job['origin'] in ('handover', 'queued', 'request', 'log', 'next')
                and when is None and job.get('clearedBy') is None)
    if job.get('clearedBy', 'coordinator') != 'coordinator' or type(when) is not str or len(when) != 20:
        return False
    try:
        return parse_timestamp(when).isoformat().replace('+00:00', 'Z') == when
    except ValueError:
        return False


def _doing(status, visible, *, gone=False):
    current = status.get('currentJob')
    if current is not None and 'j' + str(_number(current)) not in visible:
        return ''
    doing = status.get('doing', '')
    return '' if gone and doing is None else _line(doing)


def _jobs(board, links):
    seen = set()
    for job in _rows(board.get('jobs', [])):
        ref = 'j' + str(_number(job.get('id')))
        _check(ref not in seen and job.get('handle', ref) == ref)
        seen.add(ref)
        _check('closedAt' in job)
        if job['closedAt'] is not None:
            _check(_string(job['closedAt']).strip())
            continue
        if not _publishable(job):
            continue
        current = _flag(job, 'current', None)
        held = _flag(job, 'held')
        aside = job.get('setAside')
        if aside is not None:
            _check(_string(aside).strip() and not current)
        stage = _string(job.get('stage'))
        label = stage.capitalize() if stage in _STAGES else 'Open'
        state = 'Held' if held else 'Current' if current else 'Set aside' if aside else label
        detail = [] if label == state else [label]
        if held and (current or aside):
            detail.append('Current' if current else 'Set aside')
        if current and job.get('waiting') is not None:
            waiting = _string(job['waiting'])
            detail.append('Waiting for you' if waiting == 'you' else 'Waiting on session')
        owner = _object(job.get('owner'))
        title = _line(job.get('title'), 160) or 'Untitled job'
        fields = _row(ref, ref, title, _name(owner, 'Session'), state, ' · '.join(detail))
        progress = _plan_count(job.get('plan')) if links else ''
        yield _JobRow(fields, current, progress), owner['id']


def project(board: dict, *, links=False) -> dict:
    """Read only display fields. Reject ambiguous identities and malformed consumed fields."""
    _object(board)
    at = _timestamp(board.get('generatedAt'))
    name = _line(board.get('projectName'), 80)
    _check(name and '/' not in name and '\\' not in name)
    sessions, needs, seen_asks = {}, [], set()
    session_keys = {}
    blocks = {} if links == 'all' else None
    published = list(_jobs(board, links))
    visible = {job['ref'] for job, _ in published}

    def add(row, source, state, detail='', *, asks=False, coordinator=False):
        key = _key(source, row)
        _check(key not in sessions and len(sessions) < _LIMIT)
        title = _name(row, 'Coordinator' if coordinator else 'Session')
        if coordinator and title.casefold() != 'coordinator':
            title = 'Coordinator · ' + title
        sessions[key] = _row(key, '', title, source, state, detail)
        if links:
            # The producer resolves aliases. Reused IDs across harnesses stay ambiguous,
            # even if a later display filter hides all but one of the sessions.
            token = row['id']
            session_keys[token] = key if token not in session_keys else None
        if asks:
            needs.extend(_asks(row, key, title, seen_asks, blocks, visible))

    co = board.get('coordinator')
    lead_source = _SOURCES.get(_string(_object(co).get('harness', 'claude')), 'Unknown') if co is not None else ''
    if co is not None and lead_source == 'Claude Code':
        running = _flag(co, 'running', None)
        add(co, 'Claude Code', _state(co, co) if running else 'Not running', asks=running, coordinator=True)
    lead = _key(lead_source, co) if co is not None else None
    for row in _rows(board.get('sessions')):
        status = {} if row.get('status') is None else _object(row['status'])
        add(row, 'Claude Code', _state(row, status), _doing(status, visible), asks=True)
    for field, source in (*_OUTSIDE_ROWS, ('codexSessions', 'Codex')):
        for row in _rows(board.get(field, [])):
            status = row.get('status')
            # Pi can still be busy after a board command was refused. Keep both signals.
            hint = 'No extension. Restart Pi. ' if field == 'piSessions' and row.get('noExtension') is True else ''
            detail = '' if status is None else _line(status, 240 - len(hint))
            add(row, source, _outside(row), hint + detail if detail else hint.rstrip(),
                coordinator=_key(source, row) == lead)
    if co is not None and lead not in sessions:  # a holder outside Claude that no row above shows
        add(co, lead_source, 'Unknown', coordinator=True)
    closed_co = False
    for row in _rows(board.get('notRunning', [])):
        coordinator = _flag(row, 'coordinator')
        if coordinator and co is not None and _identity(row) == _identity(co):
            _check(not closed_co and not co['running'])
            closed_co = True
            continue
        add(row, 'Claude Code', 'Not running', _doing(row, visible, gone=True), coordinator=coordinator)
    # The number of visible rows is not a reliable proxy for the published count. Older boards and live.py's own have
    # no needs.
    waiting = board.get('needs')
    if waiting is None:
        count = _number(_object(board.get('askSummary')).get('open'), 0)
    else:
        count = _number(_object(waiting).get('count'), 0)
        needs.extend(_outside_questions(board, waiting, sessions, seen_asks))
    jobs, owners = [], {}
    for job, token in published:
        jobs.append(job)
        key = session_keys.get(token)
        if key is not None:
            owners[job['ref']] = key
    data = dict(version=1, name=name, at=at, open=count, sessions=_roles_first(board, list(sessions.values()), lead),
                needs=needs, jobs=jobs)
    if links:
        data['jobOwners'] = owners
    if blocks is not None:
        # Preserve the full sender-qualified key. Request numbers alone can repeat.
        data['requestJobs'] = blocks
    roles = _roles(board)
    if roles is not None:
        data['roles'], data['rolesVersion'] = roles, ROLES_VERSION
    return data


def _role_id(value):
    return type(value) is str and _ROLE_ID.fullmatch(value) is not None


def _optional(value, check):
    return None if value is None else check(value)


def _code(value):
    _check(_role_id(value))
    return value


def _role_label(value, fallback):
    _check(type(value) is str)
    if len(value) > ROLE_LABEL_MAX:
        return fallback  # one long session name must not hide every role
    return _line(value, ROLE_LABEL_MAX) or fallback


def _count(value):
    return value if type(value) is int and 0 <= value < 2 ** 53 else ABSENT


def _words(value):
    if value is None:
        return None
    return _role_label(value, '') or ABSENT if type(value) is str else ABSENT


def _present(**fields):
    """The fields without those of a wrong type: each is dropped alone, never its role or member."""
    return {name: value for name, value in fields.items() if value is not ABSENT}


def _role_holder(holder, role):
    _object(holder)
    member = _optional(holder.get('member'), _code)
    harness = _optional(holder.get('harness'), _code)
    label = holder.get('harnessLabel')
    return dict(member=member, harness=harness,
                harnessLabel=None if label is None else _role_label(label, harness or ''),
                label=_role_label(holder.get('label'), member or role), legacy=_flag(holder, 'legacy', None))


def _role_member(member):
    _object(member)
    chat = _object(member.get('chat'))
    _check(chat.get('mode') in CHAT_MODES and member.get('continue') in (*HOWS, None))
    token, harness = member['member'], _code(chat.get('harness'))
    return dict(member=token, harness=_code(member.get('harness')), label=_role_label(member.get('label'), token),
                joinedAt=_timestamp(member.get('joinedAt')), leftAt=_optional(member.get('leftAt'), _timestamp),
                chat=dict(harness=harness, label=_role_label(chat.get('label'), harness), mode=chat['mode']),
                tag=_optional(member.get('tag'), _code), **{'continue': member.get('continue')},  # tag: 'pi' or None
                **({'state': member['state']} if member.get('state') in CHAT_STATES else {}),  # T3; older data: none
                **_present(chatName=_words(member.get('chatName', ABSENT)), ownJobs=_count(member.get('ownJobs')),
                           standby=member['standby'] if type(member.get('standby')) is bool else ABSENT))


def _role(row):
    _check(row.get('state') in STATES)
    members, seen = [], set()
    rows = _rows(row.get('members'))
    _check(len(rows) <= ROLE_MEMBERS_MAX)
    for member in rows:
        token = member.get('member')
        if not _role_id(token):
            continue  # D2 id rule: a bad member is dropped alone
        _check(token not in seen)
        seen.add(token)
        members.append(_role_member(member))
    holder, reserved = row.get('holder'), row.get('reservedFor')
    jobs, shared = row.get('openJobs', ABSENT), row.get('sharedWith')
    is_list = type(shared) is list and len(shared) <= ROLES_MAX and all(_role_id(name) for name in shared)
    return dict(role=row['role'], revision=_number(row.get('revision'), 0),  # bad reservedFor id -> None alone (D2)
                since=_optional(row.get('since'), _timestamp), reservedFor=reserved if _role_id(reserved) else None,
                state=row['state'], holder=None if holder is None else _role_holder(holder, row['role']),
                members=members, fenceOff=_flag(row, 'fenceOff'),  # the owner's fence-off switch; absent -> off
                **_present(openJobs=None if jobs is None else _count(jobs), sharedWith=shared if is_list else ABSENT,
                           shownAs=_words(row.get('shownAs', ABSENT))))


def _roles(board):
    """Validated copy of board.roles, or None: own error scope, a bad block drops only roles, never the board."""
    if 'roles' not in board:
        return None
    try:
        _check(board.get('rolesVersion') == ROLES_VERSION and type(board['rolesVersion']) is int)
        rows = _rows(board['roles'])
        _check(len(rows) <= ROLES_MAX)
        roles, seen = [], set()
        for row in rows:
            if not _role_id(row.get('role')):
                continue  # D2 id rule: a bad role is dropped alone
            _check(row['role'] not in seen)
            seen.add(row['role'])
            roles.append(_role(row))
        return roles
    except Exception:  # untrusted board data: any failure here leaves the rest of the board intact
        return None


def _role_rank(role):
    """A role's state group (T3): its holder's chat state; vacant or legacy -> its best current member's; none last."""
    members = _rows(role.get('members', []))
    states = {member.get('member'): member.get('state') for member in members}
    holder = role.get('holder')
    held = holder.get('member') if type(holder) is dict else None
    if held is not None and held in states:
        found = [states[held]]
    else:
        found = [states[member.get('member')] for member in members if member.get('leftAt') is None]
    ranks = [CHAT_STATES.index(state) for state in found if state in CHAT_STATES]
    return min(ranks, default=len(CHAT_STATES))


def _roles_first(board, rows, lead):
    """T3 (j614 S6): the coordinator's row, then each role's chats (holder first), roles by state group (busy, idle,
    quiet, closed), a vacant role by its best member's; then every other row (no role) in the board's order. A chat
    joins its row by `chats[].row` (a Codex chat through its role member: `chats[].member`, else the member's `row`).
    Own scope: older data or any fault keeps
    the rows as given; never drops or repeats a row."""
    try:
        if 'chats' not in board or 'roles' not in board:
            return rows
        roles = [role for role in _rows(board['roles']) if _role_id(role.get('role'))]
        codex = {member['row']: member.get('member') for role in roles for member in _rows(role.get('members', []))
                 if member.get('harness') == 'codex' and type(member.get('row')) is str}
        by_key = {row['key']: row for row in rows}
        placed = {}
        for chat in _rows(board['chats']):
            role, tool, row = chat.get('role'), chat.get('tool'), chat.get('row')
            if not _role_id(role) or tool not in _SOURCES or type(row) is not str:
                continue
            token = (chat.get('member') or codex.get(row, row)) if tool == 'codex' else row
            if type(token) is not str or not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', token):
                continue
            key = _key(_SOURCES[tool], {'id': token})
            if key in by_key and key != lead:
                placed.setdefault(role, []).append((chat.get('holder') is not True, key))
        out = [by_key[lead]] if lead in by_key else []
        for role in sorted(roles, key=_role_rank):
            out += [by_key[key] for _, key in sorted(placed.get(role['role'], []), key=lambda pair: pair[0])]
        taken = {row['key'] for row in out}
        _check(len(taken) == len(out))
        return out + [row for row in rows if row['key'] not in taken]
    except Exception:  # untrusted board data: the order falls back, the rows stand
        return rows
