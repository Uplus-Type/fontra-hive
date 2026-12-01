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
# username -> the stable id of that account (hive-api's ``uid``), for its
# maker and the people of its list (audit R2D-8): a username is freed when
# an account is deleted, and someone else may take it.
UIDS = "uids"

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


def uidOf(info: dict | None, username: str) -> str | None:
    """The account a branch's information knows behind ``username`` (None:
    not known, a branch written before R2d's audit fixes)."""
    uids = (info or {}).get(UIDS)
    uid = uids.get(username) if isinstance(uids, dict) else None
    return uid if isinstance(uid, str) and uid else None


def isNamed(access, info: dict | None, username: str | None) -> bool:
    """The person of ``access`` is the one a branch's information names as
    ``username``: the same username, and the same account when the
    information knows which (an account deleted, its username taken by
    someone else, is not its successor). Without a known account, the
    username alone, as before."""
    if access is None or not username or access.user.username != username:
        return False
    known = uidOf(info, username)
    return known is None or known == getattr(access.user, "uid", "")


def isMaker(access, info: dict | None) -> bool:
    """Whoever made the branch (``createdBy``), the same account."""
    return isNamed(access, info, (info or {}).get("createdBy"))


def withUids(info: dict, people: dict[str, str], chosen=()) -> dict:
    """``info`` with the accounts of its maker and its list completed:
    ``people`` is username -> uid (the project's people, or the person who
    writes). A known account is kept, except for the names in ``chosen``
    (the people a list was just given, among the project's people now: the
    maker's stays whatever happens); the accounts of names no longer there
    are dropped."""
    info = dict(info)
    names = set(branchWriters(info) or [])
    creator = info.get("createdBy")
    if isinstance(creator, str) and creator:
        names.add(creator)
    uids = info.get(UIDS) if isinstance(info.get(UIDS), dict) else {}
    kept = {n: u for n, u in uids.items() if n in names and isinstance(u, str) and u}
    for name in names:
        uid = people.get(name)
        if not (isinstance(uid, str) and uid):
            continue
        if name not in kept or (name in chosen and name != creator):
            kept[name] = uid
    if kept:
        info[UIDS] = dict(sorted(kept.items()))
    else:
        info.pop(UIDS, None)
    return info


def mayChangeWriters(access, info: dict | None) -> bool:
    """Who sets a branch's list: its maker, managers and admins (with
    ``edit``: a project without a plan changes nothing). None: no accounts."""
    if access is None:
        return True
    if not access.can("edit"):
        return False
    if isManager(access):
        return True
    return isMaker(access, info)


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
    if any(isNamed(access, info, name) for name in writers):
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
