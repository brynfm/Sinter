"""D8 (two-repos spec), j310: the texts a reader sees hold no owner hand-off or sign-in step for a clone, and the way a
proven commit reaches the public repository is `sinter.py publish`, no longer `git push origin good`."""
from helpers import ROOT


def text_of(name):
    return (ROOT / name).read_text(encoding='utf-8')


def one_line(text):
    return ' '.join(text.split())


def test_readme_clone_step_is_public():
    readme = one_line(text_of('README.md'))
    assert '<the shared repo URL the owner gives you>' not in readme
    assert 'collaborator' not in readme and 'private repository' not in readme


def test_updating_home_machine_section_publishes_and_never_pushes_good():
    # j488: moved from README to UPDATING.md; a public reader's word for the repository other machines read
    section = one_line(text_of('UPDATING.md').split('\n## Updates are proven on one machine first\n')[1].split('\n## ')[0])
    assert 'python sinter.py publish' in section and 'public repository' in section
    assert '[UPDATING.md](UPDATING.md)' in text_of('README.md')
    assert 'git push origin good' not in section and 'shared `good`' not in section


def test_install_needs_no_sign_in_for_a_clone():
    install = one_line(text_of('INSTALL.md'))
    assert 'GitHub sign-in window' not in install
    assert 'clone of the private repository' not in install
    assert 'shared `good`' not in install  # j214 D8: publish moves no good; a public clone has none, so no gate
    assert 'A clone of the public repository has no `good` branch, so this check does not apply to it.' in install


def test_install_coder_names_this_repository():
    install = one_line(text_of('INSTALL.md'))
    assert 'SINTER_URL = "<this repository\'s git URL>"' in install
    assert 'owner\'s private repository' not in install
    assert 'For a private fork' in install
    assert 'Take the commit from this repository\'s main history, never from a pull request' in install
