"""Who may do what on a project: roles, capabilities, and the development directory.

The account model follows GitHub's: a *user* has a unique username and an
email address; an *organization* has owners and members; a *project* is owned
by a user or an organization and may have outside *collaborators*, each with a
role. A person's role on a project is the highest of:

- ``admin`` if they own the project, or own the organization that owns it;
- the organization's ``base_role`` if they are a member of that organization;
- their role as a collaborator on the project.

Roles, from least to most: observer, reviewer, designer, manager, admin.
The capabilities of each role are in :data:`CAPABILITIES`; the Fontra server
checks them for every connection (see :mod:`fontra_hive.fonthandler`) and for
every Hive route.

In production the directory is hive-api (:mod:`fontra_hive.hiveapi`). For
local development,
:class:`DevDirectory` reads the same model from a JSON file::

    {
      "users": {
        "jeremie": {"name": "Jérémie Hornus", "email": "jeremie@example.com"},
        "fabio": {"name": "Fabio Rossi", "email": "fabio@example.com"}
      },
      "organizations": {
        "uplustype": {"name": "U+Type", "members": {"jeremie": "owner", "fabio": "member"},
                      "base_role": "designer"}
      },
      "projects": {
        "MutatorSans": {"owner": "uplustype", "collaborators": {"ana": "observer"}}
      }
    }

A project that is not listed is visible to nobody. The file is re-read when it
changes, so roles can be edited while the server runs.

A project may keep what goes beyond the glyph to some people, as hive-api's
project settings do (:mod:`fontra_hive.writedomains`): ``"writers"`` gives,
for ``fontsettings``, ``kerning`` or ``plugindata``, ``"all"`` (the default:
every designer), ``"managers"`` (managers and admins only) or a list of
usernames (these designers, and managers and admins)::

    "MutatorSans": {"owner": "uplustype", "writers": {"fontsettings": ["fabio"]}}

``"editdefault"`` takes the same values, for writing the default branch
directly (:mod:`fontra_hive.branchaccess`); the others work on branches::

    "MutatorSans": {"owner": "uplustype", "writers": {"editdefault": "managers"}}
"""

from __future__ import annotations

import json
import logging
import os
import pathlib
from dataclasses import dataclass, field

from .branchaccess import EDITDEFAULT
from .gitstore import Signature
from .writedomains import WRITE_DOMAINS

logger = logging.getLogger(__name__)

ROLES = ("observer", "reviewer", "designer", "manager", "admin")

# capability -> least role that has it
_MINIMUM_ROLE = {
    "read": "observer",
    "comment": "reviewer",
    "edit": "designer",  # edit glyphs, restore a version
    # Write the default branch directly (fontra_hive.branchaccess): a project
    # may keep it to some people, who then work on branches.
    "editdefault": "designer",
    # Beyond the glyph (fontra_hive.writedomains): each domain can be kept to
    # some people per project; the role gives them, the project's setting
    # may take them away from designers (Access.closed below).
    "fontsettings": "designer",
    "kerning": "designer",
    "plugindata": "designer",
    "branch": "designer",
    "snapshot": "designer",
    "merge": "manager",
    "tag": "manager",
    "export": "manager",
    "invite": "manager",  # invite, change roles
    "moderate": "manager",  # delete others' comments
    "administer": "admin",  # rename, trash, delete, transfer
}

# The capabilities a project's settings may take away from designers (the
# domains beyond the glyph, and the default branch); the same as hive-api's
# roles.WRITER_SETTINGS.
WRITER_SETTINGS = (*WRITE_DOMAINS, EDITDEFAULT)

CAPABILITIES: dict[str, frozenset[str]] = {
    role: frozenset(
        cap
        for cap, minimum in _MINIMUM_ROLE.items()
        if ROLES.index(role) >= ROLES.index(minimum)
    )
    for role in ROLES
}


def role_rank(role: str | None) -> int:
    return ROLES.index(role) if role in ROLES else -1


def highest_role(*roles: str | None) -> str | None:
    best = max(roles, key=role_rank, default=None)
    return best if role_rank(best) >= 0 else None


@dataclass(frozen=True)
class HiveUser:
    username: str
    name: str
    email: str
    uid: str = ""  # hive-api's stable id (empty in development)

    @property
    def signature(self) -> Signature:
        """The git author for this user's commits: the display name and a
        stable pseudonymous address (never the real email, which a clone of
        the repository would expose)."""
        return Signature(self.name or self.username, f"{self.username}@hive")


@dataclass(frozen=True)
class Access:
    user: HiveUser
    role: str
    capabilities: frozenset[str] = field(default=frozenset())
    # Why some of the role's capabilities are missing, from the accounts
    # service: {"code", "text", "url"} (shown as is; None: nothing to say).
    notice: dict | None = field(default=None, compare=False)
    # The project's default branch as the accounts service said it with this
    # access (None: not said, "main"). Read again at each edit of an open
    # branch (audit R2D-7): an admin may change it while the editor is open.
    defaultBranch: str | None = field(default=None, compare=False)

    def can(self, capability: str) -> bool:
        return capability in self.capabilities

    @property
    def read_only(self) -> bool:
        return not self.can("edit")

    def to_json(self) -> dict:
        return {
            "user": {
                "username": self.user.username,
                "name": self.user.name,
                "email": self.user.email,
            },
            "role": self.role,
            "capabilities": sorted(self.capabilities),
            "notice": self.notice,
        }


def closedDomains(writers, username: str, role: str) -> frozenset[str]:
    """The capabilities of :data:`WRITER_SETTINGS` (the domains beyond the
    glyph, ``editdefault``) that a project's ``writers`` setting closes to
    this person: none for managers and admins, nor for anyone when the
    project says nothing (hive-api's ``billing.closed_domains`` decides in
    production)."""
    if role_rank(role) >= role_rank("manager") or not isinstance(writers, dict):
        return frozenset()
    closed = set()
    for domain in WRITER_SETTINGS:
        setting = writers.get(domain, "all")
        if setting == "managers":
            closed.add(domain)
        elif isinstance(setting, list) and username not in setting:
            closed.add(domain)
    return frozenset(closed)


# A connection opened read-only (Fontra's ``read-only=true``, which Hive's
# Font info page asks for when its settings are closed to the person): its
# token carries this mark, so that the shared font handler answers
# ``isReadOnly()`` and refuses edits for that connection only.
READ_ONLY_MARK = " read-only"


def markReadOnlyConnection(token: str | None, request) -> str | None:
    """The token of a websocket request, marked if it asks for read-only."""
    if (
        token
        and getattr(request, "path", None) == "/websocket"
        and request.query.get("read-only", "").lower() == "true"
    ):
        return token + READ_ONLY_MARK
    return token


def splitReadOnlyMark(token: str | None) -> tuple[str | None, bool]:
    if token and token.endswith(READ_ONLY_MARK):
        return token[: -len(READ_ONLY_MARK)], True
    return token, False


TOKEN_PREFIX = "hive-user:"


def token_for(username: str) -> str:
    return TOKEN_PREFIX + username


def username_from_token(token: str | None) -> str | None:
    if token and token.startswith(TOKEN_PREFIX):
        return token[len(TOKEN_PREFIX) :] or None
    return None


class DevDirectory:
    """Users, organizations and project roles read from a JSON file."""

    def __init__(self, path: os.PathLike | str):
        self.path = pathlib.Path(path)
        self._mtime: float | None = None
        self._data: dict = {}
        self._load()

    def _load(self) -> None:
        try:
            mtime = self.path.stat().st_mtime
        except FileNotFoundError:
            self._data, self._mtime = {}, None
            return
        if mtime == self._mtime:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            logger.error(
                "cannot read %s: %s (keeping the previous one)", self.path, error
            )
            return
        self._data, self._mtime = data, mtime

    @property
    def data(self) -> dict:
        self._load()  # cheap: one stat() per call
        return self._data

    def users(self) -> list[HiveUser]:
        return [
            self._user(name, info) for name, info in self.data.get("users", {}).items()
        ]

    def user(self, username: str | None) -> HiveUser | None:
        info = self.data.get("users", {}).get(username or "")
        return self._user(username, info) if info is not None else None

    @staticmethod
    def _user(username, info) -> HiveUser:
        # "uid": the account's stable id, as hive-api gives it (optional).
        return HiveUser(
            username,
            info.get("name") or username,
            info.get("email", ""),
            uid=str(info.get("uid") or ""),
        )

    def role(self, username: str, project: str) -> str | None:
        data = self.data
        if username not in data.get("users", {}):
            return None
        info = data.get("projects", {}).get(project)
        if info is None:
            return None
        owner = info.get("owner")
        roles = [info.get("collaborators", {}).get(username)]
        if owner == username:
            roles.append("admin")
        org = data.get("organizations", {}).get(owner or "")
        if org is not None:
            membership = org.get("members", {}).get(username)
            if membership == "owner":
                roles.append("admin")
            elif membership == "member":
                roles.append(org.get("base_role", "observer"))
        return highest_role(*roles)

    def access(self, username: str | None, project: str) -> Access | None:
        user = self.user(username)
        if user is None:
            return None
        role = self.role(user.username, project)
        if role is None:
            return None
        info = self.data.get("projects", {}).get(project, {})
        closed = closedDomains(info.get("writers"), user.username, role)
        return Access(
            user,
            role,
            CAPABILITIES[role] - closed,
            defaultBranch=self.defaultBranch(project),
        )

    def defaultBranch(self, project: str) -> str | None:
        """A project's default branch in the development file
        (``projects.<name>.defaultBranch``; None: "main")."""
        value = self.data.get("projects", {}).get(project, {}).get("defaultBranch")
        return value if isinstance(value, str) and value else None

    def members(self, project: str) -> list[dict]:
        """Everyone with a role on the project, highest role first, with where
        the role comes from (``owner``, ``organization``, ``collaborator``)."""
        data = self.data
        info = data.get("projects", {}).get(project)
        if info is None:
            return []
        owner = info.get("owner")
        org = data.get("organizations", {}).get(owner or "")
        result = []
        for username in data.get("users", {}):
            role = self.role(username, project)
            if role is None:
                continue
            collaborator = info.get("collaborators", {}).get(username)
            if username == owner:
                via = "owner"
            elif (
                org is not None
                and username in org.get("members", {})
                and (role_rank(role) > role_rank(collaborator))
            ):
                via = f"organization {org.get('name') or owner}"
            else:
                via = "collaborator"
            user = self.user(username)
            result.append(
                {
                    "username": username,
                    "name": user.name,
                    "email": user.email,
                    "role": role,
                    "via": via,
                    "collaboratorRole": collaborator,
                    **({"uid": user.uid} if user.uid else {}),
                }
            )
        result.sort(key=lambda m: (-role_rank(m["role"]), m["name"].lower()))
        return result

    def set_collaborator(self, project: str, username: str, role: str | None) -> None:
        """Add, change or remove (``role=None``) an outside collaborator, and
        write the file back. Refuses to leave the project without an admin."""
        data = json.loads(json.dumps(self.data))  # a copy to edit
        if username not in data.get("users", {}):
            raise KeyError(f"unknown user {username!r}")
        if role is not None and role not in ROLES:
            raise ValueError(f"unknown role {role!r}")
        info = data.get("projects", {}).get(project)
        if info is None:
            raise KeyError(f"unknown project {project!r}")
        collaborators = info.setdefault("collaborators", {})
        if role is None:
            collaborators.pop(username, None)
        else:
            collaborators[username] = role
        previous = self._data
        self._data = data
        try:
            if not any(m["role"] == "admin" for m in self.members(project)):
                raise ValueError("a project must keep at least one admin")
        finally:
            self._data = previous
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temporary, self.path)
        self._mtime = None
        self._load()

    def projects_for(self, username: str) -> list[str]:
        return [p for p in self.data.get("projects", {}) if self.role(username, p)]
