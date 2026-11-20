# demo-showcase fixture checkout

A tiny stand-in for a project root so `repo_root`/`load_orca_repos` resolve a
repository without leaving the fixture tree. The `.git` directory next to this
file is empty on purpose: `_git_root` only checks that the directory exists.
