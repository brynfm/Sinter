"""installed.json `storeHelper` (R19, F6): each store helper's release hash, read from the shared ref's bytes, never
the working tree (spec: the published release's hash, never a kit file). Order on a new machine: publish, install,
then store setup (m6)."""
from __future__ import annotations

import hashlib
from pathlib import Path

from sinterlib import publish_checks as checks
from sinterlib.config import Refusal
from sinterlib.publish import shared_ref

HELPERS = {'helper.ps1': 'skills/sessions/skill/store/helper.ps1',
           'helper.py': 'skills/sessions/skill/store/helper.py'}  # sessions_trust_change.helper_name -> repo path


def release_helper_hashes(repo: Path) -> dict[str, str | None]:
    """{helper name: sha256 hex | None}, always both keys (F6). None = the shared ref holds no such helper, or `repo`
    is no clone or has no shared ref (unpublished): R19 then refuses the kit helper."""
    try:
        # Use the same clean Git environment for the root guard, object names and bytes.
        if checks.run_git(repo, 'rev-parse', '--show-prefix').strip():
            return dict.fromkeys(HELPERS)
        ref = shared_ref(repo)
    except Refusal:  # not a git folder
        return dict.fromkeys(HELPERS)
    return {name: _blob_hash(repo, f'{ref}:{path}') for name, path in HELPERS.items()}


def _blob_hash(repo: Path, spec: str) -> str | None:
    try:
        found = checks.run_git(repo, 'rev-parse', '--verify', '--quiet', spec, ok=(0, 1)).decode('ascii').strip()
        if not checks.FULL_HASH.fullmatch(found):
            return None
        return hashlib.sha256(checks.run_git(repo, 'cat-file', 'blob', found)).hexdigest()
    except Refusal:
        return None
