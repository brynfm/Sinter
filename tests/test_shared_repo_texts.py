"""D8 (two-repos spec): the texts a colleague reads name the shared repository, never the owner's private one, and the
way a proven commit reaches them is `sinter.py publish`, no longer `git push origin good`."""
import re

from helpers import ROOT


def text_of(name):
    return (ROOT / name).read_text(encoding='utf-8')


def one_line(text):
    return ' '.join(text.split())


def test_readme_clone_step_names_the_shared_repository():
    readme = one_line(text_of('README.md'))
    assert 'clone the shared repository' in readme and '<the shared repo URL the owner gives you>' in readme
    assert 'private repository' not in readme


def test_readme_home_machine_section_publishes_and_never_pushes_good():
    section = one_line(text_of('README.md').split('## Home machine first')[1].split('\n## ')[0])
    assert 'python sinter.py publish' in section and 'shared repository' in section
    assert 'git push origin good' not in section and 'shared `good`' not in section


def test_install_names_the_shared_repository():
    install = one_line(text_of('INSTALL.md'))
    assert 'The first clone of the shared repository opens a GitHub sign-in window' in install
    assert 'clone of the private repository' not in install
    assert 'shared `good`' not in install and 'published it (`python sinter.py publish`)' in install


def test_install_coder_pins_are_shared_hashes():
    install = one_line(text_of('INSTALL.md'))
    assert 'SINTER_URL = "<the shared repo\'s git URL>"' in install
    assert 'a commit id from the owner\'s private repository does not exist there' in install
    assert re.search(r'Take the commit from the shared repository\'s main history, never from a pull request', install)


def test_macos_clone_doc_is_about_the_shared_repository():
    doc = one_line(text_of('docs/macos-clone.md'))
    assert 'invited to the shared Sinter repository' in doc and '<the shared repo URL the owner gives you>' in doc
    assert 'private' not in doc
