# Project mode: what this project could lose

Reads only. The result feeds plan mode; nothing is changed here.

1. `backup.py discover`: the git lines (no remote, unpushed branches, stashes) and any ASK line saying the project
   lies inside a sync folder (whose sync: someone else's receives every file; a repository inside a sync client can
   be corrupted). Raise both with the user.
2. Find what git does not hold:
   - ignored files (`git status --ignored --porcelain`), untracked files (`git status --porcelain`);
   - Git LFS objects (`git lfs ls-files`) and old versions only the local LFS store keeps;
   - big files, original recordings and art, data downloaded by hand;
   - work kept outside the project folder: ask the user; check every folder and environment variable the project's
     `CLAUDE.md` or README names.
3. Sort everything into four kinds, each with its reason:
   - in git: pushed, or only local (unpushed branches, no remote);
   - irreplaceable outside git;
   - re-fetchable: public data, marketplace packs, downloads (write down where from, so they can be fetched again);
   - rebuildable: build output, caches, generated files.

   An unknown file is irreplaceable until shown otherwise: over-including is the safe mistake.
4. Give the user the four lists, sizes for the big parts, and the open questions. Then plan mode.
