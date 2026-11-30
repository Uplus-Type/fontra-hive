"""Who may write a branch: the project's default branch, and a branch kept
to some people.

Two settings, decided apart:

- **the default branch** ("main" most often): writing it directly takes the
  capability ``editdefault``, which designers have by role and which a
  project may keep to managers and admins, or to some people (hive-api's
  project settings; ``"writers": {"editdefault": …}`` in the development
  file). The others work on branches. Merging *into* the default branch
  stays ``merge``.
- **a branch**: its maker, managers and admins may keep it to some people
  (``writers`` in the branch's information, ``refs/hive/meta``,
  :meth:`fontra_hive.gitstore.GitRepoStore.branch_info`). Absent: everyone
  who can edit the project. A list: those usernames, and always its maker;
  managers and admins write it anyway. A person who left the project writes
  nothing, even if their name stays on a list: the role decides first.

Everyone who reads the project reads every branch: nothing here hides one.

The same check guards every way of writing a branch: the editor's edits
(:mod:`fontra_hive.fonthandler`), the routes that commit or tag on it
(restore a glyph or the font, a snapshot, a merge into it, *Update from
main*), and the recipes' ``hive-write``.
"""

from __future__ import annotations

EDITDEFAULT = "editdefault"

# The branch's information key for its list of usernames.
WRITERS = "writers"

MANAGER_ROLES = ("manager", "admin")


def defaultBranchRefusal(branch: str) -> str:
    """What a person without ``editdefault`` reads, with the real name of
    the default branch."""
    return f"{branch} is protected on this project. Work on a branch."


def ownerName(info: dict | None) -> str:
    """The name to say for a branch's maker."""
    info = info or {}
    for key in ("createdByName", "createdBy"):
        value = info.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "someone else"


def reservedRefusal(info: dict | None) -> str:
    return f"This branch is {ownerName(info)}'s. Ask them to add you."


def branchWriters(info: dict | None) -> list[str] | None:
    """The usernames a branch is kept to, its maker first (None: everyone
    who can edit the project)."""
    if not isinstance(info, dict):
        return None
    listed = info.get(WRITERS)
    if not isinstance(listed, list):
        return None
    names = [name for name in listed if isinstance(name, str) and name]
    creator = info.get("createdBy")
    if isinstance(creator, str) and creator:
        names = [creator] + [n for n in names if n != creator]
    return list(dict.fromkeys(names))


def isDefaultBranch(branch: str | None, default: str) -> bool:
    """Whatever its case: on a disk that ignores case, ``Main`` is the file
    of ``main`` (the store answers only exact names anyway)."""
    return isinstance(branch, str) and branch.casefold() == default.casefold()


def isManager(access) -> bool:
    return access is not None and access.role in MANAGER_ROLES


def mayChangeWriters(access, info: dict | None) -> bool:
    """Who sets a branch's list: its maker, managers and admins (with
    ``edit``: a project without a plan changes nothing). None: no accounts."""
    if access is None:
        return True
    if not access.can("edit"):
        return False
    if isManager(access):
        return True
    creator = (info or {}).get("createdBy")
    return bool(creator) and creator == access.user.username


def branchRefusal(access, branch: str, default: str, info: dict | None) -> str | None:
    """Why this person may not write ``branch`` (None: they may, as far as
    the branch goes; ``edit`` and the domains are checked elsewhere).
    ``info``: the branch's information (``branch_info().get(branch)``).
    ``access`` None: a development server without accounts."""
    if access is None:
        return None
    if isDefaultBranch(branch, default):
        return None if access.can(EDITDEFAULT) else defaultBranchRefusal(default)
    writers = branchWriters(info)
    if writers is None or isManager(access):
        return None
    if access.user.username in writers:
        return None
    return reservedRefusal(info)


def writersJSON(
    info: dict | None, names: dict[str, str] | None = None
) -> list[dict] | None:
    """A branch's list for the pages: ``[{"username", "name"}]``, its maker
    first; None when the branch is open to everyone who can edit."""
    writers = branchWriters(info)
    if writers is None:
        return None
    names = names or {}
    creator = (info or {}).get("createdBy")
    result = []
    for username in writers:
        name = names.get(username)
        if name is None and username == creator:
            name = (info or {}).get("createdByName")
        result.append({"username": username, "name": name or username})
    return result


class BranchInfoCache:
    """A repository's ``branches.json``, read again only when
    ``refs/hive/meta`` moves: the editor asks at each edit."""

    def __init__(self):
        self._key = None
        self._info: dict = {}

    def get(self, store) -> dict:
        from .gitstore import HIVE_META_REF

        sha = store.repo.refs.read_ref(HIVE_META_REF)
        if sha != self._key or sha is None:
            self._info = store.branch_info()
            self._key = sha
        return self._info
