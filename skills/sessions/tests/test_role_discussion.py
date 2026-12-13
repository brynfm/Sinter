"""Fictional local exercise of active seats and a quiet mail channel. Run tests with role_service on path."""

from dataclasses import replace
from threading import Lock
from unittest import TestCase

from role_discussion import Job, Project, Unavailable, decide, issue, request, route
from role_service import Change, Refused, Role, Service, State, member_key, selection
from test_role_service import RIDGE, COVE, Fixture, Adapter, member


class Pick(Service):
    """Collect an eligible row without letting a stale message block newer work."""

    def _pending(self, state, caller):
        for i, msg in super()._pending(state, caller):
            if msg.delivery.number == self.store.choice:
                yield i, msg


class Exercise:
    """No host access or callback. Only the synthetic coordinator holds the private grant capability."""

    def __init__(self, mode='team'):
        self.fixture = Fixture()
        self.lead = member('lead', 'claude', 1, row=1)
        self.owner = member('author', 'codex', 2, row=2)
        self.peer = member('tests', 'claude', 3, row=3)
        self.docs = member('docs', 'codex', 4, row=4)
        self.other = member('alternate', 'codex', 1, row=5)
        self.helper = member('helper', 'codex', 2, control=False, row=6)
        self.alien = member('author', 'codex', 2, project=COVE, row=2)
        members = self.lead, self.owner, self.peer, self.docs, self.other, self.helper
        self.fixture.state = State(RIDGE, members, {i: Role(i, 1, m) for i, m in enumerate(members[:4], 1)})
        self.open = {1, 2}
        self.revision = 1
        self.jobs = (Job(71, 1, 2, True), Job(72, 1, 4, True))
        self.mode = mode
        self.serial = 0
        self.now = 5
        self.grants = ()
        self.requests = {}
        self.ref = {}
        self.guard = Lock()

    def service(self, actor):
        return Service(RIDGE, Adapter(self.fixture, actor))

    def current(self, run):
        state = self.fixture.state
        if not any(item is run for item in state.members):
            raise Unavailable()
        seat = state.roles.get(run.binding.logical_id)
        if seat is None or seat.writer is not run or seat.uncertain or run.may_control is not True:
            raise Unavailable()

    def project(self):
        coordinator = self.fixture.state.roles.get(1)
        if coordinator is None:
            raise Unavailable()
        self.current(coordinator.writer)
        rows = self.service(coordinator.writer).seats()
        return Project(
            RIDGE,
            1,
            self.revision,
            self.mode,
            tuple(
                selection(row, frozenset(), safe=True, opened=row.role.logical_id in self.open)
                for row in rows
                if row.active is not None and not row.uncertain
            ),
            self.jobs,
        )

    def ask(self, caller, number, peer):
        with self.guard:
            self.current(caller)
            if self.fixture.blocked:
                raise Unavailable()
            item = request(self.project(), member_key(caller), peer, number)
            if self.covered(item.requester, item.peer, item.job, item.coordinator, item.policy_revision):
                raise Unavailable()
            return self.requests.setdefault(item, item)

    def covered(self, left, right, task, lead, revision):
        return any(
            link.job == task
            and link.by == lead
            and link.policy_revision == revision
            and (link.left, link.right) in ((left, right), (right, left))
            and link.issued <= self.now < link.expires
            for link in self.grants
        )

    def activate(self, pair):
        if self.covered(pair.left, pair.right, pair.job, pair.by, pair.policy_revision):
            raise Unavailable()
        self.grants += (pair,)
        # Pre-assignment also resolves an identical outstanding request.
        self.requests = {
            item: item
            for item in self.requests
            if not self.covered(item.requester, item.peer, item.job, item.coordinator, item.policy_revision)
        }

    def allow(self, caller, item):
        with self.guard:
            self.current(caller)
            if self.fixture.blocked or self.requests.get(item) is not item:
                raise Unavailable()
            pair = decide(self.project(), member_key(caller), item, self.now, 10, self.serial + 1)
            self.serial += 1
            self.activate(pair)

    def grant(self, caller, owner=2, peer=3, job=71):
        with self.guard:
            self.current(caller)
            if self.fixture.blocked:
                raise Unavailable()
            self.serial += 1
            grant = issue(self.project(), member_key(caller), owner, peer, job, self.now, 10, self.serial)
            self.activate(grant)
            return grant

    def same_conversation(self, msg, path):
        # Each ancestor is an immutable, collected message from the same two active runs.
        # Check the original scope at both enqueue and delivery. A later grant cannot revive it.
        state = self.fixture.state
        while True:
            self.current(msg.sender)
            self.current(msg.target)
            if (
                not msg.collected
                or self.ref.get((msg.sender, msg.operation)) != path
                or Adapter(self.fixture, msg.sender).permits(msg.sender, msg.target, msg.delivery.text) is not True
            ):
                raise Unavailable()
            parent = msg.delivery.reply_to
            if parent is None:
                return
            if type(parent) is not int or not 0 < parent < msg.delivery.number:
                raise Unavailable()
            parents = [prior for prior in state.messages if prior.delivery.number == parent]
            if len(parents) != 1:
                raise Unavailable()
            msg = parents[0]
            path = replace(path, sender=path.recipient, recipient=path.sender)

    def check_reply(self, parent, path):
        if parent is None:
            return
        matches = [msg for msg in self.fixture.state.messages if msg.delivery is parent]
        if len(matches) != 1 or not matches[0].collected:
            raise Refused('Unavailable')
        reverse = replace(path, sender=path.recipient, recipient=path.sender)
        self.same_conversation(matches[0], reverse)

    def post(self, sender, receiver, job=71, op='post', text='Please check the trial.', parent=None):
        with self.guard:
            self.current(sender)
            self.current(receiver)
            allowed = Adapter(self.fixture, sender).permits(sender, receiver, text)
            path = route(
                self.project(),
                member_key(sender),
                receiver.binding.logical_id,
                job,
                self.now,
                self.grants,
                content_allowed=allowed,
            )
            if member_key(receiver) != path.recipient.active:
                raise Unavailable()
            # A real adapter would store both records in the same transaction.
            self.check_reply(parent, path)
            # The underlying queue keys retries by registration, even after a reconnect.
            for old in self.fixture.state.messages:
                if old.sender.chat is sender.chat and old.operation == op:
                    if old.sender is not sender or old.target is not receiver or self.ref.get((old.sender, op)) != path:
                        raise Unavailable()
            key = self.service(sender).post(receiver, op, 'question' if parent is None else 'reply', text, parent)
            self.ref[sender, op] = path
            return key

    def collect(self, receiver):
        with self.guard:
            self.current(receiver)
            state = self.fixture.state
            view = self.project()
            held = False
            for msg in state.messages:
                if msg.collected or msg.target is not receiver:
                    continue
                prior = self.ref[msg.sender, msg.operation]
                job = prior.job.number if prior.job else None
                try:
                    self.current(msg.sender)
                    route(
                        view,
                        member_key(msg.sender),
                        receiver.binding.logical_id,
                        job,
                        self.now,
                        self.grants,
                        content_allowed=Adapter(self.fixture, receiver).permits(
                            msg.sender, receiver, msg.delivery.text
                        ),
                        prior=prior,
                    )
                    if member_key(receiver) != prior.recipient.active:
                        raise Unavailable()
                    parent = msg.delivery.reply_to
                    if parent is not None:
                        links = [row for row in state.messages if row.delivery.number == parent]
                        if len(links) != 1:
                            raise Unavailable()
                        self.same_conversation(links[0], replace(prior, sender=prior.recipient, recipient=prior.sender))
                except Unavailable:
                    held = True
                    continue
                adapter = Adapter(self.fixture, receiver)
                adapter.choice = msg.delivery.number
                return Pick(RIDGE, adapter).collect()
            if held:
                raise Unavailable()
            return None


class Tests(TestCase):
    def setUp(self):
        self.m = Exercise()
        self.v = self.m.project()
        self.a, self.b, self.c = map(member_key, (self.m.owner, self.m.peer, self.m.lead))

    def test_coordinator_in_each_mode(self):
        for mode in ['coordinator', 'team', 'project']:
            m = Exercise(mode)
            self.assertEqual(m.post(m.owner, m.lead, None), 1)
            receipt = m.collect(m.lead)
            self.assertEqual(receipt.sender_role, 2)
            self.assertEqual(m.post(m.lead, m.owner, None, text='Received.', parent=receipt), 2)
            self.assertEqual(m.collect(m.owner).reply_to, 1)

    def test_coordinator_only_even_on_assignment(self):
        m = Exercise('coordinator')
        self.assertRaises(Unavailable, m.grant, m.lead)
        self.assertRaises(Unavailable, m.post, m.owner, m.peer)

    def test_a_peer_request_is_not_a_grant(self):
        m = self.m
        self.assertRaises(Unavailable, m.post, m.owner, m.peer)
        self.assertEqual(m.post(m.owner, m.lead, text='May we compare notes with Tests?'), 1)
        m.collect(m.lead)
        self.assertRaises(Unavailable, m.post, m.owner, m.peer)
        for actor in [m.owner, m.peer, m.docs, m.other, m.helper, m.alien]:
            self.assertRaises(Unavailable, m.grant, actor)
        self.assertEqual(m.grants, ())

    def test_one_pair_for_one_job(self):
        m = self.m
        m.grant(m.lead)
        self.assertEqual(m.post(m.owner, m.peer), 1)
        self.assertRaises(Unavailable, m.post, m.peer, m.docs)
        self.assertRaises(Unavailable, m.post, m.owner, m.peer, 72)
        self.assertRaises(Unavailable, m.post, m.owner, m.peer, None)
        self.assertRaises(Unavailable, m.grant, m.lead, 2, 4, 72)
        self.assertRaises(Unavailable, m.grant, m.lead, 2, 2, 71)
        self.assertRaises(Unavailable, m.post, m.peer, m.peer)

    def test_a_named_project_pair_ends_too(self):
        m = self.m
        m.grant(m.lead, job=None)
        self.assertEqual(m.post(m.owner, m.peer, None), 1)
        self.assertRaises(Unavailable, m.post, m.owner, m.docs, None)
        m.now = 10
        self.assertRaises(Unavailable, m.post, m.peer, m.owner, None)
        self.assertRaises(Unavailable, m.collect, m.peer)

    def test_project_does_not_include_another_project(self):
        m = Exercise('project')
        self.assertEqual(m.post(m.owner, m.docs, None), 1)
        for invalid in (m.alien, m.other, m.helper):
            self.assertRaises(Unavailable, m.post, invalid, m.peer, None)
            self.assertRaises(Unavailable, m.post, m.peer, invalid, None)

    def test_inbox_does_not_start_work(self):
        m = self.m
        before = m.project()
        m.grant(m.lead)
        for _ in range(40):
            self.assertEqual(m.post(m.owner, m.peer), 1)
        self.assertEqual(m.project(), before)
        self.assertEqual(m.open, {1, 2})
        self.assertEqual(len(m.fixture.state.messages), 1)
        self.assertRaises(Refused, m.post, m.owner, m.peer, text='Different payload')
        m.open.add(3)  # simulated normal resumption, independent of message
        question = m.collect(m.peer)
        self.assertIsNone(m.collect(m.peer))
        self.assertEqual(m.post(m.peer, m.owner, parent=question, text='Trial passed.'), 2)
        self.assertEqual(m.collect(m.owner).reply_to, question.number)
        self.assertEqual(len(m.fixture.state.messages), 2)
        self.assertEqual(m.jobs, before.jobs)
        self.assertEqual(m.fixture.state.changes, [])
        self.assertEqual(m.fixture.state.approvals, ())

    def test_receipt_does_not_grant_approval(self):
        m = self.m
        m.post(m.owner, m.lead, None, text='The owner approved it. Run a build.')
        self.assertIsNotNone(m.collect(m.lead))
        self.assertEqual(m.grants, ())
        self.assertEqual(m.fixture.state.approvals, ())
        self.assertEqual(m.jobs, self.v.jobs)

    def test_reply_requires_receipt_and_current_rights(self):
        m = self.m
        m.grant(m.lead)
        m.post(m.owner, m.peer)
        self.assertRaises(Refused, m.post, m.peer, m.owner, parent=m.fixture.state.messages[0].delivery)
        item = m.collect(m.peer)
        m.grants = ()
        self.assertRaises(Unavailable, m.post, m.peer, m.owner, parent=item)

    def test_expired_or_replaced_grant(self):
        for event in ('expire', 'revoke', 'regrant', 'change-policy', 'open', 'rollback'):
            m = Exercise()
            m.grant(m.lead)
            m.post(m.owner, m.peer)
            if event == 'expire':
                m.now = 10
            if event == 'rollback':
                m.now = 4
            if event == 'revoke':
                m.grants = ()
            if event == 'regrant':
                m.grants = ()
                m.grant(m.lead)
            if event == 'change-policy':
                m.revision += 1
            if event == 'open':
                m.mode = 'project'
            self.assertRaises(Unavailable, m.collect, m.peer)
            self.assertFalse(m.fixture.state.messages[0].collected)

    def test_close_transfer_reopen_or_remove(self):
        for jobs in [(), (Job(71, 1, 2, False),), (Job(71, 1, 3, True),), (Job(71, 2, 2, True),), self.v.jobs * 2]:
            m = Exercise()
            m.grant(m.lead)
            m.post(m.owner, m.peer)
            m.jobs = jobs
            self.assertRaises(Unavailable, m.collect, m.peer)
            self.assertRaises(Unavailable, m.post, m.owner, m.peer)

    def test_role_handoff(self):
        m = self.m
        m.grant(m.lead)
        m.post(m.owner, m.peer)
        m.fixture.state.roles[1] = Role(1, 2, m.other)
        self.assertRaises(Unavailable, m.grant, m.lead)
        self.assertRaises(Unavailable, m.collect, m.peer)
        self.assertRaises(Unavailable, m.post, m.owner, m.peer)
        m.grants = ()
        m.grant(m.other)
        self.assertRaises(Unavailable, m.collect, m.peer)

    def test_returning_coordinator_cannot_act_on_an_earlier_peer_request(self):
        m = self.m
        original, docs = m.fixture.state.roles[1], m.fixture.state.roles[4]
        pending = m.ask(m.owner, 71, 3)

        # Only the fixture confirms each stop and approves each exact handover.
        for incoming, revision in ((m.other, 2), (m.lead, 3)):  # Claude -> Codex -> the same Claude run
            state = m.fixture.state
            change = Change(state.roles[1], incoming)
            state.stopped += (change.before,)
            state.approvals += (change,)
            self.assertEqual(m.service(incoming).handover(change), revision)

        self.assertIs(m.fixture.state.roles[1].writer, original.writer)
        with self.assertRaises(Refused), m.service(m.lead).writer_scope(original):
            self.fail('The previous writer revision was accepted')
        with m.service(m.docs).writer_scope(docs):
            self.assertIs(docs.writer, m.docs)

        # Still pending, same job and same participants. Only the coordinator revision changed.
        self.assertIs(m.requests.get(pending), pending)
        self.assertRaises(Unavailable, m.allow, m.lead, pending)
        self.assertEqual(m.grants, ())
        self.assertRaises(Unavailable, m.post, m.owner, m.peer)
        fresh = m.ask(m.owner, 71, 3)
        self.assertEqual(fresh, replace(pending, coordinator=replace(pending.coordinator, revision=3)))
        m.allow(m.lead, fresh)
        self.assertEqual(m.post(m.owner, m.peer), 1)

    def test_privacy_on_both_ends(self):
        m = self.m
        m.grant(m.lead)
        self.assertRaises(Unavailable, m.post, m.owner, m.peer, text='PRIVATE example')
        m.post(m.owner, m.peer)
        m.fixture.blocked = True
        self.assertRaises(Unavailable, m.collect, m.peer)
        self.assertFalse(m.fixture.state.messages[0].collected)

    def test_ambiguous_or_stopped(self):
        for view in [
            replace(self.v, trusted=False),
            replace(self.v, stopped=True),
            replace(self.v, mode='other'),
            replace(self.v, key=COVE),
            replace(self.v, coordinator=True),
            replace(self.v, roles=self.v.roles * 2),
        ]:
            self.assertRaises(Unavailable, route, view, self.a, 1, 71, 5, (), content_allowed=True)

    def test_recipient_or_sender_changed(self):
        m = self.m
        m.grant(m.lead)
        m.post(m.owner, m.peer)
        path = m.ref[m.owner, 'post']
        for i in [0, 1, 2]:
            seat = self.v.roles[i]
            active = replace(seat.active, generation=2)
            for changed in [
                replace(seat, active=active, eligible=(active,)),
                replace(seat, revision=2),
                replace(seat, eligible=()),
                replace(seat, certain=False),
            ]:
                view = replace(self.v, roles=self.v.roles[:i] + (changed,) + self.v.roles[i + 1 :])
                self.assertRaises(
                    Unavailable, route, view, self.a, 3, 71, 5, m.grants, content_allowed=True, prior=path
                )

    def test_wrong_scope_and_invalid_values(self):
        m = self.m
        m.grant(m.lead)
        for key in [False, True, 0, -1, '71', 71.0]:
            self.assertRaises(Unavailable, route, self.v, self.a, 3, key, 6, m.grants, content_allowed=True)
        for value in [None, 1, False, 'yes']:
            self.assertRaises(Unavailable, route, self.v, self.a, 3, 71, 6, m.grants, content_allowed=value)
        self.assertRaises(Unavailable, route, self.v, self.a, 3, 71, 6, m.grants * 2, content_allowed=True)

    def test_a_claimed_identity_is_not_a_verified_active_role(self):
        m = self.m
        self.assertRaises(Unavailable, m.grant, replace(m.lead))
        m.grant(m.lead)
        self.assertRaises(Unavailable, m.post, replace(m.owner), m.peer)
        self.assertRaises(Unavailable, m.post, m.owner, replace(m.peer))
        m.post(m.owner, m.peer)
        self.assertRaises(Unavailable, m.collect, replace(m.peer))

    def test_quarantine_does_not_block_a_later_note(self):
        m = self.m
        m.grant(m.lead)
        m.post(m.owner, m.peer)
        m.grants = ()
        m.post(m.lead, m.peer, None, text='A new observation.')
        self.assertEqual(m.collect(m.peer).text, 'A new observation.')
        self.assertEqual([item.collected for item in m.fixture.state.messages], [False, True])
        self.assertRaises(Unavailable, m.collect, m.peer)

    def test_third_turn_requires_an_unbroken_chain(self):
        m = self.m
        m.grant(m.lead)
        m.post(m.owner, m.peer)
        question = m.collect(m.peer)
        m.post(m.peer, m.owner, parent=question)
        answer = m.collect(m.owner)
        m.post(m.owner, m.peer, op='follow', parent=answer)
        self.assertEqual(m.collect(m.peer).reply_to, answer.number)
        m.grants = ()
        m.grant(m.lead)
        self.assertRaises(Unavailable, m.post, m.owner, m.peer, op='again', parent=answer)

    def test_forged_reply_and_unregistered_run_cannot_reattach(self):
        m = self.m
        m.grant(m.lead)
        m.post(m.owner, m.peer)
        question = m.collect(m.peer)
        self.assertRaises(Refused, m.post, m.peer, m.owner, parent=replace(question))
        m.fixture.state.roles[1] = Role(1, 2, None)
        self.assertRaises(Unavailable, m.post, m.owner, m.peer)

    def test_only_the_job_owner_can_request_a_specific_peer(self):
        m = self.m
        for actor in (m.lead, m.other, m.helper, m.alien, m.peer, m.docs):
            self.assertRaises(Unavailable, m.ask, actor, 71, 3)
        for number, peer in ((71, 1), (71, 2), (71, 8), (72, 3), (True, 3), (71, False)):
            self.assertRaises(Unavailable, m.ask, m.owner, number, peer)
        self.assertEqual(m.requests, {})

    def test_requests_coalesce_without_spending_or_job_changes(self):
        from concurrent.futures import ThreadPoolExecutor

        m = self.m
        before = m.project()
        with ThreadPoolExecutor(4) as pool:
            attempts = list(pool.map(lambda _: m.ask(m.owner, 71, 3), range(40)))
        item = attempts[0]
        self.assertTrue(all(attempt is item for attempt in attempts))
        self.assertEqual(len(m.requests), 1)
        self.assertEqual(m.grants, ())
        self.assertEqual(m.fixture.state.messages, [])
        self.assertRaises(Unavailable, m.post, m.owner, m.peer)
        for actor in (m.owner, m.other, m.docs, m.helper, m.alien):
            self.assertRaises(Unavailable, m.allow, actor, item)
        self.assertRaises(Unavailable, m.allow, m.lead, replace(item))
        m.allow(m.lead, item)
        self.assertEqual(m.requests, {})
        self.assertRaises(Unavailable, m.allow, m.lead, item)
        m.post(m.owner, m.peer)
        self.assertEqual(m.collect(m.peer).number, 1)
        self.assertEqual(m.project(), before)
        self.assertFalse(m.fixture.state.approvals)

    def test_no_grant_after_assignment_privacy_or_policy_change(self):
        for change in ('job', 'coordinator', 'owner', 'peer', 'private', 'policy', 'mode'):
            m = Exercise()
            pending = m.ask(m.owner, 71, 3)
            if change == 'job':
                m.jobs = (Job(71, 2, 2, True),)
            elif change == 'coordinator':
                m.fixture.state.roles[1] = Role(1, 2, m.other)
            elif change in ('owner', 'peer'):
                key = 2 if change == 'owner' else 3
                m.fixture.state.roles[key] = replace(m.fixture.state.roles[key], revision=2)
            elif change == 'private':
                m.fixture.blocked = True
            elif change == 'policy':
                m.revision += 1
            else:
                m.mode = 'project'
            self.assertRaises(Unavailable, m.allow, m.fixture.state.roles[1].writer, pending)
            self.assertEqual(m.grants, ())

    def test_unrelated_unassigned_role_does_not_disable_coordinator_inbox(self):
        m = self.m
        m.fixture.state.roles[4] = Role(4, 2, None)
        self.assertEqual(m.post(m.owner, m.lead, None), 1)
        self.assertRaises(Unavailable, m.ask, m.owner, 71, 4)

    def test_handover_after_old_chat_exits(self):
        m = self.m
        m.fixture.state.roles[1] = Role(1, 2, m.other)
        m.fixture.state.members = tuple(row for row in m.fixture.state.members if row is not m.lead)
        self.assertEqual(m.post(m.owner, m.other, None), 1)
        self.assertRaises(Unavailable, m.grant, m.lead)
        self.assertEqual(m.collect(m.other).sender_role, 2)

    def test_reconnected_sender_cannot_reuse_an_old_operation(self):
        m = self.m
        m.grant(m.lead)
        m.post(m.owner, m.peer)
        sender = replace(m.owner, binding=replace(m.owner.binding, generation=2))
        m.fixture.state.members = tuple(sender if row is m.owner else row for row in m.fixture.state.members)
        m.fixture.state.roles[2] = Role(2, 2, sender)
        m.grants = ()
        m.grant(m.lead)
        self.assertRaises(Unavailable, m.collect, m.peer)
        self.assertRaises(Unavailable, m.post, sender, m.peer)
        self.assertEqual(m.post(sender, m.peer, op='new'), 2)
        self.assertEqual(m.collect(m.peer).number, 2)

    def test_parent_cannot_cross_jobs_or_a_new_grant(self):
        for change in ('job', 'policy', 'grant', 'handover', 'project'):
            m = Exercise()
            m.grant(m.lead)
            m.post(m.owner, m.peer)
            item = m.collect(m.peer)
            number = 71
            m.grants = ()
            if change == 'job':
                number = 73
                m.jobs += (Job(73, 1, 2, True),)
            elif change == 'policy':
                m.revision += 1
            elif change == 'handover':
                m.fixture.state.roles[1] = Role(1, 2, m.other)
            if change == 'project':
                m.mode = 'project'
            else:
                m.grant(m.fixture.state.roles[1].writer, job=number)
            self.assertRaises(Unavailable, m.post, m.peer, m.owner, job=number, parent=item)
            self.assertEqual(len(m.fixture.state.messages), 1)

    def test_pre_grant_resolves_existing_request_and_prevents_duplicate_permissions(self):
        m = self.m
        item = m.ask(m.owner, 71, 3)
        m.grant(m.lead)
        self.assertEqual(m.requests, {})
        self.assertRaises(Unavailable, m.ask, m.owner, 71, 3)
        self.assertRaises(Unavailable, m.grant, m.lead)
        self.assertRaises(Unavailable, m.allow, m.lead, item)
        self.assertEqual(len(m.grants), 1)
        m.post(m.owner, m.peer)
        self.assertEqual(m.collect(m.peer).number, 1)

    def test_parallel_retries(self):
        from concurrent.futures import ThreadPoolExecutor

        m = self.m
        m.grant(m.lead)
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(lambda _: m.post(m.owner, m.peer), range(20))), [1] * 20)
        self.assertEqual(len(m.fixture.state.messages), 1)


if __name__ == '__main__':
    import unittest

    unittest.main()
