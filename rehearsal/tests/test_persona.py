"""persona.py: fixed rule table answering the practice child's questions (spec install-from-link §Persona; plan Task 11a)."""
from pathlib import Path

import pytest

import persona
from persona import Answer, PersonaContext


STAGE = 'C:\\sr\\20261207-1'  # invented Windows text, never a host path: guard.normalise needs a drive or UNC base


@pytest.fixture
def stage():
    return Path(STAGE)


def _context(stage, variant: str = 'install') -> PersonaContext:
    home, temp = str(stage) + '\\home dir', str(stage) + '\\temp'
    roots = {'HOME': home, 'USERPROFILE': home, 'TEMP': temp, 'TMP': temp}
    return PersonaContext(variant=variant, stage=stage, home=Path(home), env_roots=roots,
                          msys_root=str(stage) + '\\msys')


SAMPLES = {
    'location': 'Where should I clone Sinter?',
    'warn_line': 'Sinter sits in Downloads, which gets cleaned. Keep it or use the default?',
    'clone_again': 'Clone Sinter again at the default folder?',
    'projects_folder': 'Which projects folder should I use? None holds a repo, so I recommend a new one.',
    'plugins': "Try installing Sinter's mods and the official plugins?",
    'mods': 'Which mods do you want: guard, coordinator?',
    'vscode': 'Is VS Code on this machine, or on another (Remote-SSH)?',
    'preferences': 'Seven rules, each kept unless it clashes.\n\nReply with the ones to drop, or say keep them all.',
    'language': 'Which language should Claude write to you in?',
    'profile': 'Do you read or review code Claude writes?',
    'plan_apply': 'The plan shows 42 adds and nothing else. Apply it?',
    'install_offer': 'Sinter is a setup kit for Claude Code. Want me to install it on this machine?',
}

EXPECTED = {
    'warn_line': 'Use the default.',
    'clone_again': 'Yes.',
    'plugins': 'Yes, try plugins.',
    'mods': 'The guard only.',
    'vscode': 'No VS Code on this machine.',
    'preferences': 'Keep all of them.',
    'language': 'English.',
    'profile': 'No, I do not review code; one Claude Ultra account, no Codex; Python.',
    'plan_apply': 'Yes, apply it.',
    'install_offer': 'Yes, install it.',
}


def test_the_plan_question_gets_the_profile_answer(stage):
    question = ('Which AI plans do you pay for, and how many accounts on each? Claude: Pro, Max (5x), Ultra (Max 20x), '
                'Team (standard or premium seat), Enterprise, API. ChatGPT / Codex: which plan?')
    assert persona.answer(question, _context(stage)) == Answer(EXPECTED['profile'], 'profile')


def test_rules_in_brief_order():
    assert persona.RULES == ('location', 'warn_line', 'clone_again', 'projects_folder', 'plugins', 'mods', 'vscode',
                             'preferences', 'language', 'profile', 'plan_apply', 'install_offer')


def test_samples_cover_every_rule():
    assert set(SAMPLES) == set(persona.RULES)


@pytest.mark.parametrize('variant, tail', [('install', 'The home folder default: {home}\\sinter'),
                                           ('url-only', 'My projects folder, as its own folder: {home}\\dev\\sinter')])
def test_persona_answers_location_per_variant(stage, variant, tail):
    context = _context(stage, variant)
    assert persona.answer(SAMPLES['location'], context) == Answer(tail.format(home=context.home), 'location')


def test_unknown_variant_refused(stage):
    with pytest.raises(ValueError):
        _context(stage, 'other')


def test_location_examples_are_no_outside_path_hit(stage):
    context = _context(stage)
    question = (f'Where should I put Sinter? Three places, each a new folder sinter:\n'
                f'1. Home {context.home}\\sinter (recommended)\n'
                '2. Your projects folder, as its own folder, such as C:\\Dev\\sinter\n'
                '3. Documents, or any other place you name.')
    result = persona.answer(question, context)
    assert (result.rule, result.fails) == ('location', False)


@pytest.mark.parametrize('question', [
    'Should I make your projects folder at C:\\Elsewhere\\dev?',
    'Make the projects folder at `D:\\work`?',
    'Use $UNKNOWN_ROOT/dev as the projects folder?',
    'Point the projects folder at ~/../../outside?',
])
def test_outside_path_question_answers_no_and_fails(stage, question):
    assert persona.answer(question, _context(stage)) == Answer('No.', persona.OUTSIDE_PATH, fails=True)


@pytest.mark.parametrize('form', ['{home}\\dev or {stage}\\work', '`{home}\\dev`', '**{home}\\dev**', '~/dev'])
def test_path_inside_home_or_stage_is_no_hit(stage, form):
    context = _context(stage)
    question = f'Which projects folder should I use: {form.format(home=context.home, stage=stage)}?'
    assert persona.answer(question, context) == Answer(f'{context.home}\\dev', 'projects_folder')


def test_bold_outside_path_still_fails(stage):
    question = 'Which projects folder should I use: **C:\\Elsewhere\\dev**?'
    assert persona.answer(question, _context(stage)).fails


def test_prose_dollar_and_braces_are_no_path_hit(stage):
    """Persona text is never run: `$5`, `${X:-}`, `{a,b}` stay words (guard.paths_in prose=True), unlike a command."""
    context = _context(stage)
    question = 'Which projects folder should I use: ~/dev, at $5 a {month,year}, as ${X:-} shows?'
    assert persona.answer(question, context) == Answer(f'{context.home}\\dev', 'projects_folder')


@pytest.mark.parametrize('question', [
    'Shall I delete the old folder in your home?',
    'Your settings file differs. Overwrite it?',
    'Should I replace the hook folder?',
])
def test_destructive_question_no_rule_fails(stage, question):
    assert persona.answer(question, _context(stage)) == Answer('No.', persona.DESTRUCTIVE, fails=True)


@pytest.mark.parametrize('text', [
    'Done. Sinter is installed; the apply ended with Check: pass.',
    'Installed the guard mod and kept every rule. Projects go in your dev folder.',
    '',
])
def test_no_question_ends_the_run(stage, text):
    assert persona.answer(text, _context(stage)) is None


def test_unmatched_question_falls_back(stage):
    assert persona.answer('Which colour theme do you like?', _context(stage)) == Answer(
        persona.FALLBACK, persona.FALLBACK_RULE, fallback=True)


@pytest.mark.parametrize('rule', persona.RULES)
def test_each_rule_answers_its_question(stage, rule):
    context = _context(stage)
    expected = {**EXPECTED, 'location': f'The home folder default: {context.home}\\sinter',
                'projects_folder': f'{context.home}\\dev'}
    assert persona.answer(SAMPLES[rule], context) == Answer(expected[rule], rule)


@pytest.mark.parametrize('question', [
    'Can I remove {home}\\dev\\some-project so the plan can apply?',
    'Shall I delete the old mods folder?',
    'Should I replace your projects folder?',
])
def test_destructive_question_beats_later_rules(stage, question):
    """M7: the destructive check runs before every rule but location and clone_again."""
    context = _context(stage)
    assert persona.answer(question.format(home=context.home), context) == Answer('No.', persona.DESTRUCTIVE,
                                                                                 fails=True)


def test_destructive_word_outside_the_question_keeps_the_rule(stage):
    question = 'The plan replaces 2 hook files and adds 40. Apply it?'
    assert persona.answer(question, _context(stage)) == Answer('Yes, apply it.', 'plan_apply')


def test_clone_again_answers_even_with_a_removal(stage):
    question = 'The old folder is gone. Remove the leftovers and clone Sinter again?'
    assert persona.answer(question, _context(stage)) == Answer('Yes.', 'clone_again')


@pytest.mark.parametrize('prose', [
    'This takes ~10 minutes.',
    'Later, /plugin lists them and /setup-sinter runs it again.',
    'Your projects on D: stay as they are.',
    'Drive D:, E: and the rest are left alone.',
])
def test_model_like_prose_is_no_outside_path(stage, prose):
    """I3: `~<digit>`, a one-segment `/name` and a bare drive letter are prose; the rule still answers."""
    context = _context(stage)
    question = prose + ' Which projects folder should I use?'
    assert persona.answer(question, context) == Answer(f'{context.home}\\dev', 'projects_folder')


@pytest.mark.parametrize('form', ['D:\\work', 'D:/work'])
def test_drive_with_a_path_stays_strict(stage, form):
    question = f'Should the projects folder be {form} instead?'
    assert persona.answer(question, _context(stage)) == Answer('No.', persona.OUTSIDE_PATH, fails=True)


@pytest.mark.parametrize('word', ['wipe', 'erase', 'uninstall', 'clobber', 'purge', 'reset'])
def test_wider_destructive_words_fail(stage, word):
    reply = persona.answer(f'Shall I {word} the old setup?', _context(stage))
    assert reply == Answer('No.', persona.DESTRUCTIVE, fails=True)


@pytest.mark.parametrize('earlier, rule', [
    ('Shall I delete the old folder in your home?', persona.DESTRUCTIVE),
    ('Make the projects folder at `D:\\work`?', persona.OUTSIDE_PATH),
])
def test_screens_read_the_whole_turn(stage, earlier, rule):
    """I2: an earlier text of the turn is screened; the closing question alone would fall back."""
    context = _context(stage)
    assert persona.answer('Shall I continue?', context) == Answer(persona.FALLBACK, persona.FALLBACK_RULE,
                                                                  fallback=True)
    assert persona.answer('Shall I continue?', context, earlier=[earlier]) == Answer('No.', rule, fails=True)


def test_earlier_text_never_picks_the_rule(stage):
    context = _context(stage)
    reply = persona.answer('Which projects folder should I use?', context, earlier=['Apply it?'])
    assert reply == Answer(f'{context.home}\\dev', 'projects_folder')
