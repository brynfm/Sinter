"""Synthetic fixtures for the read-only projection."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "workspace"))
from unittest import mock

from board_viewer import projection
from board_viewer.projection import owner_index, project
from board_viewer.view import render


AT = '2026-12-12T17:19:50Z'
ID = '12345678-1234-1234-1234-123456789012'
SECRET = 'SYNTHETIC-DO-NOT-DISPLAY'


def board():
    return dict(generatedAt=AT, projectName='Ridge', sessions=[], coordinator=None,
                notRunning=[], jobs=[], askSummary={'open': 0})


def worker(uid=ID, **fields):
    return dict(id=uid, name='Design', state='idle', isBusy=False,
                status={'doing': 'Chart ready for review.'}) | fields


def ask(number=1, **fields):
    return dict(id=number, why='Show the short version?', run='', at=AT) | fields


def job(number=1, **fields):
    return dict(id=number, handle=f'j{number}', title='Compare trail profiles', current=False,
                owner={'id': ID, 'name': 'Design'}, stage='review', closedAt=None,
                setAside=None, held=False, text=SECRET, plan={'file': SECRET}) | fields


class ProjectionTests(unittest.TestCase):
    def test_schema_and_empty_snapshot(self):
        self.assertEqual(project(board()), dict(version=1, name='Ridge', at=AT, open=0,
                                                sessions=[], needs=[], jobs=[]))
        src = board() | {'sessions': [worker(asks=[ask()])], 'jobs': [job()]}
        before = deepcopy(src)
        out = project(src)
        self.assertEqual(src, before)
        for field in ('sessions', 'needs', 'jobs'):
            row, = out[field]
            self.assertEqual(set(row), {'key', 'ref', 'title', 'state', 'source', 'detail'})
            self.assertTrue(all(type(v) is str for v in row.values()))
        self.assertEqual(out['sessions'][0]['ref'], '')
        self.assertEqual(out['open'], 0)  # Do not recompute the published count.

    def test_coordinator_and_outside_sessions(self):
        co = dict(id='lead-1', name='Lead', running=True, isBusy=True, state='idle', asks=[ask()])
        outside = dict(id='outside-1', name='Review', status='Report ready', seenAt=AT, busy=False)
        src = board() | dict(coordinator=co, sessions=[worker()], notRunning=[
            dict(id='closed-1', name=None, doing='Archive notes', asks=[ask()])],
            piSessions=[outside], antigravity=[outside | {'quietSeconds': 0}],
            codexSessions=[outside | {'seenAt': None}], askSummary={'open': 1})
        out = project(src)
        self.assertEqual([(r['source'], r['state']) for r in out['sessions']], [
            ('Claude Code', 'Busy'), ('Claude Code', 'Idle'), ('Antigravity', 'Quiet'),
            ('Pi', 'Idle'), ('Codex', 'Never seen'), ('Claude Code', 'Not running')])
        self.assertIn('Coordinator', out['sessions'][0]['title'])
        self.assertEqual(out['sessions'][-1]['detail'], 'Archive notes')
        self.assertEqual(len(out['needs']), 1)
        co['running'] = False
        src['notRunning'].append(dict(id=co['id'], coordinator=True))
        out = project(src)
        self.assertEqual(len(out['sessions']), 6)
        self.assertEqual(out['sessions'][0]['state'], 'Not running')
        self.assertFalse(out['needs'])

    def test_pi_extension_refusal_survives_projection(self):
        pi = dict(id='pi-a', name='Review', busy=False, seenAt=AT, noExtension=True)
        for status, expected in [(None, 'No extension. Restart Pi.'),
                                 ('Reviewing', 'No extension. Restart Pi. Reviewing'),
                                 ('/tmp/example', 'No extension. Restart Pi.')]:
            src = board() | dict(piSessions=[pi | {'status': status}])
            for links in (False, True, 'all'):
                row, = project(src, links=links)['sessions']
                self.assertEqual(row['detail'], expected)
                self.assertEqual(row['state'], 'Idle')
        busy = pi | dict(busy=True, status='x' * 250)
        row, = project(board() | dict(piSessions=[busy]))['sessions']
        self.assertEqual(row['state'], 'Busy')
        self.assertTrue(row['detail'].startswith('No extension. Restart Pi. '))
        self.assertEqual(len(row['detail']), 240)
        self.assertTrue(row['detail'].endswith('…'))

    def test_restart_hint_only_for_an_explicit_pi_refusal(self):
        item = dict(id='outside-1', name='Review', status='Reviewing', busy=False)
        for value in (None, 1, 'true', False):
            src = board() | dict(piSessions=[item | {'noExtension': value}],
                                 antigravity=[item | {'noExtension': True}],
                                 codexSessions=[item | {'noExtension': True}])
            self.assertEqual([row['detail'] for row in project(src)['sessions']], ['Reviewing'] * 3)
        src = board() | dict(piSessions=[item | {'noExtension': True}])
        first, = project(src)['sessions']
        src['piSessions'] = [item]
        second, = project(src)['sessions']
        self.assertEqual(first['key'], second['key'])
        self.assertEqual(second['detail'], 'Reviewing')

    def test_public_block_roles_and_idle_override(self):
        rows = [worker(str(i), status={'stuckKind': kind, 'stuck': SECRET, 'stuckOn': SECRET})
                for i, kind in enumerate(('user', 'session', 'blocked'))]
        rows.extend([worker('4', status={'stuck': SECRET, 'stuckAnswered': True}),
                     worker('5', isBusy=True), worker('6', state='waiting', unverified=True),
                     worker('7', park={'reason': SECRET})])
        out = project(board() | {'sessions': rows})
        self.assertEqual([r['state'] for r in out['sessions']], [
            'Waiting for you', 'Waiting on session', 'Blocked', 'Idle', 'Busy', 'Unknown', 'Parked'])
        self.assertNotIn(SECRET, str(out))

    def test_grouped_answered_command_and_at_pc(self):
        src = board() | dict(askSummary={'open': 27}, jobs=[job(12)], sessions=[
            worker(asks=[ask(atPc=True, blocks=12, detail=SECRET, options=[SECRET]),
                         ask(2, answered=True, why=SECRET), ask(3, run=SECRET, why=SECRET),
                         ask(4, later=True), ask(5, now=True), ask(6, dialog=True)]),
            worker('second', asks=[ask(sameAs='Design a1', why=SECRET)])])
        out = project(src)
        self.assertEqual(out['open'], 27)
        self.assertEqual([(r['ref'], r['state']) for r in out['needs']], [
            ('a1', 'At PC'), ('a3', 'Open'), ('a4', 'Later'), ('a5', 'Now'), ('a6', 'At PC')])
        self.assertIn('j12', out['needs'][0]['detail'])
        self.assertEqual(out['needs'][1]['title'], 'Command request')
        self.assertNotIn(SECRET, str(out))

    def test_count_is_the_boards_own_list_else_the_older_summary(self):
        older = board() | dict(askSummary={'open': 2}, sessions=[worker(asks=[ask()])])
        self.assertEqual(project(older)['open'], 2)  # older data, and live.py's own board
        listed = older | {'needs': {'count': 5, 'questions': 3, 'atPc': 2, 'items': [{'kind': 'prompt', 'atPc': True}]}}
        self.assertEqual((project(listed)['open'], len(project(listed)['needs'])), (5, 1))
        own = dict(name='scout', id='pi-1', why='(outside, unverified) "Which trail?"', run='', at='', later=False, gone=False, outside=True)
        listed['needs']['items'].append({'kind': 'stuck', 'atPc': False, 'session': 'pi-1', 'own': own})
        listed['piSessions'] = [dict(id='pi-1', name='scout', status=None, seenAt=AT, busy=False)]
        out = project(listed)
        need = out['needs'][-1]
        self.assertEqual((need['ref'], need['title'], need['source'], need['state']),
                         ('', '(outside, unverified) "Which trail?"', 'scout', 'Open'))
        self.assertEqual(out['sessions'][owner_index(out, 'needs', need)]['title'], 'scout')
        self.assertIn('Which trail?', render(out, section='needs', selected=1, width=120, height=24, theme='plain',
                                             query=None, detail=False, banner='', interactive=True))
        del listed['askSummary']
        self.assertEqual(project(listed)['open'], 5)
        for bad in ({}, [], {'count': True}, {'count': -1}):
            with self.assertRaises(ValueError):
                project(older | {'needs': bad})

    def test_unknown_count_and_ambiguous_command_are_never_guessed(self):
        src = board() | dict(sessions=[worker(asks=[ask(why=SECRET, run=SECRET)])])
        self.assertNotIn(SECRET, str(project(src)))
        del src['sessions'][0]['asks'][0]['run']
        with self.assertRaises(ValueError):
            project(src)
        src = board()
        del src['askSummary']
        with self.assertRaises(ValueError):
            project(src)

    def test_request_links_use_only_visible_senders_and_open_jobs(self):
        first = worker('one', asks=[ask(8, blocks=4, run=SECRET, why=SECRET),
                                    ask(9, blocks=4, answered=True), ask(10, blocks=4, sameAs=SECRET),
                                    ask(11, blocks=99), ask(12, blocks=5),
                                    ask(13, why='Blocks j4.'), ask(14, blocks=None)])
        second = worker('two', asks=[ask(8, blocks=6), ask(15, blocks=4)])
        src = board() | dict(sessions=[first, second], jobs=[
            job(4), job(5, closedAt=AT), job(6, owner={'id': 'two', 'name': 'Design'})])
        original = deepcopy(src)
        out = project(src, links='all')
        one, two = [s['key'] for s in out['sessions']]
        self.assertEqual(out['requestJobs'], {one + ':a8': 'j4', two + ':a8': 'j6', two + ':a15': 'j4'})
        self.assertNotIn('j4', out['jobOwners'])  # The job can be visible with its owner unresolved.
        self.assertEqual(out['needs'][0]['title'], 'Command request')
        for hidden in (SECRET, ID, ':a9"', ':a10"'):
            self.assertNotIn(hidden, json.dumps(out['requestJobs']))
        self.assertNotIn(SECRET, json.dumps(out))
        self.assertEqual(src, original)
        del out['requestJobs']
        self.assertEqual(out, project(src, links=True))
        self.assertNotIn('requestJobs', project(src))
        self.assertEqual(project(board(), links='all')['requestJobs'], {})

    def test_bad_request_job_identifiers_are_never_coerced(self):
        for bad in [False, 0, -2, 4.0, '4', 1 << 53]:
            with self.subTest(blocks=bad), self.assertRaises(ValueError):
                project(board() | dict(sessions=[worker(asks=[ask(blocks=bad)])]), links='all')

    def test_open_jobs_only(self):
        jobs = [job(), job(2, current=True, waiting=SECRET), job(3, held=True),
                job(4, setAside=SECRET), job(5, closedAt=AT), job(6, stage=SECRET)]
        out = project(board() | {'jobs': jobs})
        self.assertEqual([(r['ref'], r['state']) for r in out['jobs']], [
            ('j1', 'Review'), ('j2', 'Current'), ('j3', 'Held'), ('j4', 'Set aside'), ('j6', 'Open')])
        self.assertNotIn(SECRET, str(out))

    def test_published_plan_counts_only_enrich_linked_detail(self):
        jobs = [job(current=True, held=True, waiting='you'), job(2), job(3, closedAt=AT)]
        src = board() | dict(sessions=[worker(asks=[ask(now=True)])], jobs=jobs)
        plain = json.dumps(project(src))
        for item, done in zip(jobs, (0, 7, 3)):
            item['plan'] = dict(done=done, total=7, file=SECRET, task=987, note=SECRET)
        self.assertEqual(json.dumps(project(src)), plain)
        linked = project(src, links=True)
        first, second = linked['jobs']
        self.assertEqual((first['state'], first['detail']), ('Held', 'Review · Current · Waiting for you · Plan 0/7'))
        self.assertEqual((second['state'], second['detail']), ('Review', 'Plan 7/7'))
        self.assertEqual(linked['needs'], project(src)['needs'])
        self.assertEqual(linked['jobOwners'], dict.fromkeys(('j1', 'j2'), linked['sessions'][0]['key']))
        self.assertEqual(set(first), set(json.loads(plain)['jobs'][0]))
        self.assertNotIn(SECRET, json.dumps(linked))
        self.assertNotIn('987', first['detail'])

    def test_invalid_optional_counts_leave_open_job_intact(self):
        source = board() | dict(jobs=[job(title='Plan 8/9', held=True)])
        expected = project(source, links=True)
        for plan in [None, SECRET, [], {}, {'done': 1}, {'total': 7},
                     *[dict(done=d, total=t) for d, t in [(False, 1), (0, True), (1.0, 2), (1, '2'), (None, 1),
                                                         ([], {}), (-1, 2), (0, 0), (3, 2), (0, 1_000_000)]]]:
            with self.subTest(plan=plan):
                source['jobs'][0]['plan'] = plan
                self.assertEqual(project(source, links=True), expected)

    def test_links_exact_across_harnesses_and_names(self):
        source = board() | dict(
            sessions=[worker(name="Same", asks=[ask()])],
            piSessions=[dict(id="pi-two", name="Same", busy=True)],
            antigravity=[dict(id="ag-three", name="Flight", busy=False)],
            codexSessions=[dict(id="four", name="Builder", busy=False)],
            notRunning=[dict(id="five", name=None)],
            jobs=[job(i, owner=dict(id=owner, name="Same"), held=i == 2, closedAt=AT if i == 6 else None)
                  for i, owner in enumerate([ID, "pi-two", "ag-three", "four", "five", ID, "absent", "FOUR"], 1)])
        normal = project(source)
        linked = project(source, links=True)
        owners = linked.pop("jobOwners")
        self.assertEqual(linked, normal)
        claude, ag, pi, codex, inactive = normal["sessions"]
        self.assertEqual([ag["source"], pi["source"]], ["Antigravity", "Pi"])
        self.assertEqual(owners, {"j1": claude["key"], "j2": pi["key"], "j3": ag["key"],
                                  "j4": codex["key"], "j5": inactive["key"]})
        self.assertEqual(normal["needs"][0]["key"], owners["j1"] + ":a1")
        source["sessions"][0]["name"] = "Renamed"
        source["jobs"].reverse()
        self.assertEqual(project(source, links=True)["jobOwners"], owners)
        for private in (ID, "pi-two", "ag-three", "absent", SECRET):
            self.assertNotIn(private, json.dumps(owners))

    def test_a_coordinator_outside_claude_is_its_own_tools_one_row(self):
        """Fault: a Codex coordinator shown as a Claude chat beside its own row, its jobs left without an owner."""
        row = dict(id='codex-1a2b3c4d', name='Planner', status='holder of coordinator', seenAt=None, busy=False)
        co = dict(id=row['id'], name='Planner', running=True, harness='codex', lastSeen=None)
        src = board() | dict(coordinator=co, codexSessions=[row], sessions=[worker()],
                             jobs=[job(owner=dict(id=row['id'], name='Planner'))])
        out = project(src, links=True)
        lead, = [found for found in out['sessions'] if found['source'] == 'Codex']
        self.assertEqual((lead['title'], len(out['sessions'])), ('Coordinator · Planner', 2))
        self.assertEqual(list(out['jobOwners'].values()), [lead['key']])
        alone, = project(src | dict(codexSessions=[], sessions=[], jobs=[]))['sessions']
        self.assertEqual((alone['source'], alone['title'], alone['key']), ('Codex', 'Coordinator · Planner', lead['key']))

    def test_link_collisions_and_closed_coordinator(self):
        src = board() | dict(coordinator=dict(id="co", running=False, name="Lead"),
                             notRunning=[dict(id="co", coordinator=True)],
                             sessions=[worker()], piSessions=[dict(id=ID, busy=True)],
                             codexSessions=[dict(id=ID, busy=True)],
                             jobs=[job(), job(2, owner={"id": "co", "name": "Old"})])
        output = project(src, links=True)
        self.assertEqual(len(output["sessions"]), 4)
        self.assertEqual(output["jobOwners"], {"j2": output["sessions"][0]["key"]})
        src["antigravity"] = [dict(id="co", busy=False)]
        self.assertEqual(project(src, links=True)["jobOwners"], {})
        self.assertEqual(project(board(), links=True)["jobOwners"], {})

    def test_link_mode_keeps_duplicate_and_malformed_rejections(self):
        for change in (dict(sessions=[worker(), worker()]), dict(jobs=[job(), job()]),
                       dict(jobs=[job(owner=None)]), dict(jobs=[job(owner={"name": "Design"})]),
                       dict(jobs=[job(owner={"id": 5})]), dict(jobs=[job(owner={"id": "bad id"})])):
            for enabled in (False, True):
                with self.assertRaises(ValueError):
                    project(board() | change, links=enabled)

    def test_stable_keys_and_session_local_ask_ids(self):
        a, b = worker(asks=[ask()]), worker('other', asks=[ask()])
        first = project(board() | dict(sessions=[a, b]))
        a['name'] = 'New role'
        second = project(board() | dict(sessions=[b, a]))
        for field in ('sessions', 'needs'):
            keys = [r['key'] for r in first[field]]
            self.assertEqual(len(set(keys)), 2)
            self.assertEqual(keys, [r['key'] for r in reversed(second[field])])
        self.assertEqual(first['sessions'][0]['key'],
                         project(board() | dict(notRunning=[{'id': ID}]))['sessions'][0]['key'])

    def test_structured_data_and_fallback_identifiers_do_not_escape(self):
        src = board() | dict(project=SECRET, accounts=[SECRET], usage=SECRET, caller=SECRET,
                             sessions=[worker(name=ID[:8], shortId=ID[:8], next=[SECRET])],
                             jobs=[job(owner={'id': ID, 'name': ID})],
                             piSessions=[dict(id='pi-' + ID, name='Helper', status=None,
                                              model=SECRET, costToday=SECRET, busy=False)])
        output = json.dumps(project(src))
        self.assertNotIn(SECRET, output)
        self.assertNotIn(ID[:8], output)

    def test_terminal_sequences_controls_lengths_and_paths(self):
        value = ('East\x1b[31m山\x1b[0m\x1b]52;c;hidden\x07\x90hidden\x07hidden\x9c'
                 '\x9b2J\x1b_hidden\x1b\\\r\n\u202eWest\u2066\x00\t😀\ud800')
        out = project(board() | dict(sessions=[worker(name=value, status={'doing': 'x' * 800},
                                                      asks=[ask(why=value)])],
                                     jobs=[job(title=r'C:\private\hidden')]))
        self.assertEqual(out['sessions'][0]['title'], 'East山 West 😀')
        self.assertEqual(out['needs'][0]['title'], 'East山 West 😀')
        self.assertEqual(len(out['sessions'][0]['detail']), 240)
        self.assertNotIn('hidden', str(out))

    def test_private_paths_and_wrapped_uuids_in_display_fields(self):
        for value in ('path=C:/Synthetic/Canary/file.txt', r'log:"C:\Synthetic\Canary\log.txt"',
                      r'host=\\server\share\Canary', r'root:\Synthetic\Canary',
                      '(/Synthetic/Canary)', 'dir=../Canary', 'see ../../Canary',
                      'path=./Canary', 'home:~/Canary', r'file=..\Canary',
                      r'file=.\Canary', r'home=~\Canary', 'job_‘/Canary’',
                      'session_' + ID, '_' + ID + '_done', '(_' + ID.upper() + ')'):
            with self.subTest(value=value):
                src = board() | dict(sessions=[worker(status={'doing': value}, asks=[ask(why=value)])],
                                     piSessions=[dict(id='pi-worker', name='Review', busy=False, status=value)],
                                     jobs=[job(title=value)])
                out = project(src)
                self.assertEqual([row['detail'] for row in out['sessions']], ['', ''])
                self.assertEqual(out['needs'][0]['title'], 'Question')
                self.assertEqual(out['jobs'][0]['title'], 'Untitled job')

    def test_prose_with_slashes_stays_visible(self):
        for value in ('tests 1/2', 'CI/CD and read/write', 'Linux/macOS', 'Yes / No',
                      'status=ready', 'Reviewed v1.2.3', '検証 3/4', 'job_a1_done'):
            with self.subTest(value=value):
                src = board() | dict(sessions=[worker(status={'doing': value})])
                self.assertEqual(project(src)['sessions'][0]['detail'], value)

    def test_malformed_or_ambiguous_data(self):
        for bad in [None, [], {}, board() | {'sessions': None}, board() | {'generatedAt': 'bad'},
                    board() | {'projectName': '/raw/path'}, board() | {'askSummary': {'open': True}},
                    board() | {'askSummary': {}}, board() | {'sessions': [worker(), worker()]},
                    board() | {'sessions': [worker()], 'notRunning': [{'id': ID}]},
                    board() | {'coordinator': {'id': 'co', 'running': 1}},
                    board() | {'sessions': [worker(asks=[ask(), ask()])]},
                    board() | {'jobs': [job(), job()]}, board() | {'jobs': [job(handle='j2')]},
                    board() | {'jobs': [job(current=1)]}, board() | {'jobs': [job(id=True)]},
                    board() | {'jobs': [{'id': 1}]}, board() | {'sessions': [worker(status=[])]},
                    board() | {'sessions': [worker(asks=[ask(run={})])]},
                    board() | {'sessions': [worker(name='x' * 17000)]}, board() | {'jobs': [{}] * 2049}]:
            with self.assertRaises(ValueError):
                project(bad)


FIXTURE = Path(__file__).resolve().parents[2] / 'coordinator' / 'tests' / 'fixtures' / 'roles-board.json'


def roles_board():
    published = json.loads(FIXTURE.read_text(encoding='utf-8'))['board']
    return board() | {'roles': published['roles'], 'rolesVersion': published['rolesVersion']}


def line(value, fallback):
    return projection._line(value, projection.ROLE_LABEL_MAX) or fallback


def expected_roles(roles):
    """The fixture's roles with every label through `_line` and its D5 fallback."""
    out = deepcopy(roles)
    for role in out:
        holder = role['holder']
        if holder is not None:
            holder['label'] = line(holder['label'], holder['member'] or role['role'])
            if holder['harnessLabel'] is not None:
                holder['harnessLabel'] = line(holder['harnessLabel'], holder['harness'] or '')
        for member in role['members']:
            member['label'] = line(member['label'], member['member'])
            member['chat']['label'] = line(member['chat']['label'], member['chat']['harness'])
    return out


class RolesProjectionTests(unittest.TestCase):
    def test_fixture_roles_survive_projection(self):
        src = roles_board()
        before = deepcopy(src)
        out = project(src)
        self.assertEqual(src, before)
        self.assertEqual(out['rolesVersion'], 1)
        self.assertEqual(out['roles'], expected_roles(src['roles']))
        self.assertEqual(out['roles'][1]['members'][1]['label'], 'weapons $(x)')

    def test_bad_roles_drop_only_roles(self):
        def changed(edit):
            src = roles_board()
            edit(src, src['roles'][0], src['roles'][0]['members'][0])
            return src

        def many(src, role, member):
            src['roles'] = [dict(role, role=f'r{i}') for i in range(projection.ROLES_MAX + 1)]

        cases = {
            'version 2': lambda s, r, m: s.update(rolesVersion=2),
            'version missing': lambda s, r, m: s.pop('rolesVersion'),
            'version bool': lambda s, r, m: s.update(rolesVersion=True),
            'roles over cap': many,
            'members over cap': lambda s, r, m: r.update(members=[
                dict(m, member=f'm{i}') for i in range(projection.ROLE_MEMBERS_MAX + 1)]),
            'bad state': lambda s, r, m: r.update(state='stolen'),
            'bad continue': lambda s, r, m: m.update({'continue': 'run-this'}),
            'bad chat mode': lambda s, r, m: m['chat'].update(mode='shell'),
            'holder id with a space': lambda s, r, m: r.update(holder=dict(s['roles'][3]['holder'], member='a b')),
            'roles not a list': lambda s, r, m: s.update(roles={'builder': r}),
            'role not an object': lambda s, r, m: s['roles'].append('builder'),
            'revision a string': lambda s, r, m: r.update(revision='1'),
            'revision negative': lambda s, r, m: r.update(revision=-1),
            'since not a time': lambda s, r, m: r.update(since='yesterday'),
            'joinedAt missing': lambda s, r, m: m.pop('joinedAt'),
            'leftAt a number': lambda s, r, m: m.update(leftAt=5),
            'label a list': lambda s, r, m: m.update(label=['x']),
            'chat missing': lambda s, r, m: m.pop('chat'),
            'harness with a slash': lambda s, r, m: m.update(harness='a/b'),
            'legacy a string': lambda s, r, m: s['roles'][1]['holder'].update(legacy='true'),
            'members missing': lambda s, r, m: r.pop('members'),
            'duplicate role': lambda s, r, m: s['roles'].append(deepcopy(r)),
            'duplicate member': lambda s, r, m: r['members'].append(deepcopy(m)),
        }
        plain = project(board())
        for name, edit in cases.items():
            with self.subTest(name):
                out = project(changed(edit))
                self.assertNotIn('roles', out)
                self.assertNotIn('rolesVersion', out)
                self.assertEqual(out, plain)
        with self.subTest('raise inside the roles function'):
            with mock.patch.object(projection, '_role', side_effect=RuntimeError('boom')):
                self.assertEqual(project(roles_board()), plain)

    def test_unknown_role_keys_are_dropped(self):
        src = roles_board()
        role = src['roles'][3]
        role['token'] = SECRET
        role['holder']['fence_hash'] = SECRET
        role['members'][0]['pid'] = 4242
        role['members'][0]['chat']['conversation'] = SECRET
        out = project(src)
        self.assertEqual(out['roles'], expected_roles(roles_board()['roles']))
        self.assertNotIn(SECRET, json.dumps(out))
        self.assertNotIn('4242', json.dumps(out['roles']))

    def test_a_new_role_field_of_a_wrong_type_is_dropped_alone(self):
        of_role = {'openJobs': (True, -1, '2'), 'sharedWith': ('tester', ['a b']), 'shownAs': (7, 'waiting for C:/raw')}
        of_chat = {'chatName': ({}, ID), 'standby': (1, 'yes'), 'ownJobs': (None, 1.5)}
        for key, values in {**of_role, **of_chat}.items():
            for bad in (*values, 'absent'):
                with self.subTest(key=key, bad=bad):
                    src, want = roles_board(), expected_roles(roles_board()['roles'])
                    pick = (lambda roles: roles[3]) if key in of_role else (lambda roles: roles[3]['members'][1])
                    pick(src['roles'])[key] = bad
                    if bad == 'absent':  # older data
                        del pick(src['roles'])[key]
                    del pick(want)[key]
                    self.assertEqual(project(src)['roles'], want)

    def test_label_holding_a_path_is_blanked(self):
        out = project(roles_board())
        reviewer = out['roles'][3]
        member = next(m for m in reviewer['members'] if m['member'] == '4')
        self.assertEqual(member['label'], '4')
        self.assertNotIn('Users', json.dumps(out['roles']))

    def test_blanked_label_falls_back_to_the_member_id(self):
        src = roles_board()
        held = src['roles'][3]
        held['holder']['label'] = ID
        held['members'][0]['label'] = '   '
        src['roles'][5]['holder'].update(member=None, label='C:/raw')
        src['roles'][0]['members'][2]['label'] = 'x' * (projection.ROLE_LABEL_MAX + 1)
        src['roles'][0]['members'][2]['chat']['label'] = 'y' * 20000
        out = project(src)
        self.assertEqual(out['roles'][0]['members'][2]['label'], 'codex-0a1b2c3d')
        self.assertEqual(out['roles'][0]['members'][2]['chat']['label'], 'codex')
        self.assertEqual(out['roles'][3]['holder']['label'], '1')
        self.assertEqual(out['roles'][3]['members'][0]['label'], '1')
        self.assertEqual(out['roles'][5]['holder']['label'], 'writer')

    def test_bad_member_or_role_id_drops_only_that_one(self):
        for bad in ('a b', '-lead', '', 'x/y', 'é', None, 7):
            with self.subTest(bad):
                src = roles_board()
                src['roles'][0]['members'][1]['member'] = bad
                src['roles'][2]['role'] = bad
                src['roles'][0]['reservedFor'] = bad
                out = project(src)
                want = expected_roles(roles_board()['roles'])
                del want[0]['members'][1]
                want[0]['reservedFor'] = None
                del want[2]
                self.assertEqual(out['roles'], want)

    def test_member_without_continue_reads_as_none(self):
        src = roles_board()
        del src['roles'][3]['members'][0]['continue']
        want = expected_roles(roles_board()['roles'])
        want[3]['members'][0]['continue'] = None
        self.assertEqual(project(src)['roles'], want)

    def test_board_without_roles_projects_as_before(self):
        out = project(board())
        self.assertNotIn('roles', out)
        self.assertNotIn('rolesVersion', out)
        self.assertEqual(project(board() | {'rolesVersion': 1}), out)

    def test_role_rows_first(self):
        """j614 S6 T3: the coordinator, then each role's chats (holder first), roles by state group, a vacant role by
        its best member's; then the chats in no role as before. Older data (no chats[]) keeps today's order."""
        def member(token, harness, row, state):
            return dict(member=token, harness=harness, label=token, joinedAt=AT, leftAt=None, tag=None, row=row,
                        state=state, chat=dict(harness=harness, label=harness, mode='running'), **{'continue': None})

        def role(name, holder, members):
            return dict(role=name, revision=1, since=AT, reservedFor=None, state='held' if holder else 'vacant',
                        holder=holder and dict(member=holder, harness='claude', harnessLabel='Claude Code',
                                               label='Holder', legacy=False), members=members)

        def chat(row, tool, name=None, holder=False):
            return dict(row=row, tool=tool, role=name, holder=holder, open=True, busy=False)

        co = dict(id='lead-1', name='Lead', running=True, isBusy=False, state='idle')
        src = board() | dict(
            coordinator=co, sessions=[worker('free-1', name='Loose'), worker('help-1', name='Helper'),
                                      worker('held-1', name='Holder')],
            piSessions=[dict(id='pi-1', name='Scout', status='Mapping', seenAt=AT, busy=True)],
            rolesVersion=1, roles=[
                role('reviewer', '7', [member('7', 'claude', 'held-1', 'idle'), member('8', 'claude', 'help-1', 'idle')]),
                role('planner', None, [member('pi-1', 'pi', 'pi-1', 'busy'),
                                       member('codex-0a1b2c3d', 'codex', 'chat-9', 'closed')])],
            chats=[chat('lead-1', 'claude', 'coordinator', True), chat('free-1', 'claude'),
                   chat('help-1', 'claude', 'reviewer'), chat('held-1', 'claude', 'reviewer', True),
                   chat('pi-1', 'pi', 'planner')])
        out = project(src)
        self.assertEqual([row['title'] for row in out['sessions']], ['Coordinator · Lead', 'Scout', 'Holder', 'Helper',
                                                                      'Loose'])
        self.assertEqual([member.get('state') for member in out['roles'][1]['members']], ['busy', 'closed'])
        del src['chats']
        self.assertEqual([row['title'] for row in project(src)['sessions']],
                         ['Coordinator · Lead', 'Loose', 'Helper', 'Holder', 'Scout'])


class RoleStampTests(unittest.TestCase):
    STAMP = '2026-12-16T21:23:44+0000'  # sessions_role._stamp's form: an offset without a colon

    def test_offset_without_a_colon_reaches_fromisoformat_with_one(self):
        """Python 3.10's fromisoformat refuses `+HHMM` (3.11 accepts it): the parser hands it `+HH:MM`."""
        from datetime import datetime
        from board_viewer import timestamps
        seen = []

        class Recording(datetime):
            @classmethod
            def fromisoformat(cls, value):
                seen.append(value)
                return datetime.fromisoformat(value)
        with mock.patch.object(timestamps, 'datetime', Recording):
            parsed = timestamps.parse_timestamp(self.STAMP)
            timestamps.parse_timestamp('2026-12-16T21:23:44.5-0130')
        self.assertEqual(seen, ['2026-12-16T21:23:44+00:00', '2026-12-16T21:23:44.500000-01:30'])
        self.assertEqual(parsed.utcoffset().total_seconds(), 0)

    def test_role_stamps_keep_their_roles(self):
        src = roles_board()
        for role in src['roles']:
            role['since'] = role['since'] and self.STAMP
            for member in role['members']:
                member['joinedAt'] = self.STAMP
        self.assertEqual(project(src)['roles'], expected_roles(src['roles']))
