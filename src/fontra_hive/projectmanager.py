"""Development project manager: serve git-backed projects without authentication.

Usage::

    fontra hive-dev /path/to/repos

where ``/path/to/repos`` contains one bare repository per project
(``<name>.git``). Project identifiers are ``<name>@<branch>``; a bare
``<name>`` means the default branch.

This manager is for local development and tests. The Hive service uses
:class:`fontra_hive.hivemanager.HiveProjectManager` (``fontra hive``), a
subclass that checks hive-api's access token and asks hive-api for roles;
the git side is the same.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import datetime
import functools
import hashlib
import json
import logging
import os
import random
import time
from functools import partial
from html import escape as html_escape
from urllib.parse import parse_qs, quote, urlsplit
import pathlib
import re
import shutil
import sys
import tempfile
from importlib import resources
from types import SimpleNamespace
from typing import Any

from aiohttp import web
from dulwich.objects import Blob
from fontra.backends.filenames import fileNameToString, stringToFileName
from fontra.core.fonthandler import FontHandler
from fontra.core.protocols import ProjectManager

from . import fontdiff
from . import fontrestore
from . import glyphscompat
from . import merge as merging
from . import mergepresets
from . import mergeselect
from . import partialmerge
from . import runner
from . import versionglyph
from .access import (
    ROLES,
    Access,
    DevDirectory,
    markReadOnlyConnection,
    role_rank,
    splitReadOnlyMark,
    token_for,
    username_from_token,
)
from .backend_git import GitFontraBackend, untouched
from .backend_git import _COMMIT_THREADS as COMMIT_THREADS
from .branchaccess import (
    UIDS,
    WRITERS,
    BranchInfoCache,
    branchRefusal,
    isDefaultBranch,
    isMaker,
    mayChangeWriters,
    uidOf,
    withUids,
    writersJSON,
)
from .commentroutes import CommentRoutesMixin
from .environment import markEnvironment
from .hiveapi import HiveApiUnavailable
from .historywork import HistoryWork, TooLong
from .sizedcache import SizedCache, approx_size  # noqa: F401 (tests import them here)
from .fonthandler import HiveFontHandler
from .glyphdiff import changed_sources, font_source_names
from .gitstore import (
    DEFAULT_BRANCH,
    FOLLOWS_REMOTE,
    SERVER_SIGNATURE,
    GitRepoStore,
    GlyphSnapshotInfo,
    RefMovedError,
    follows_remote,
    glyphs_trailer,
    hive_glyphs,
    one_line,
    Signature,
    SnapshotInfo,
)

from .fontracompat import guard_feature_reading
from .recipe import projectResolverFor
from .writedomains import LABELS as DOMAIN_LABELS
from .writedomains import FONTSETTINGS, WRITE_DOMAINS, refusal
from .glyphsexport import TEMPLATE_FOLDER as GLYPHS_SOURCE

# Fontra reading OpenType features with an outside program (sr-aef): best
# effort, in Try (no program in the browser) and on the server.
guard_feature_reading()

logger = logging.getLogger(__name__)

# The font's history names the sources changed in commits touching at most
# this many glyphs (a larger change is read as "many").
MAX_GLYPHS_FOR_SOURCES = 20


class DevHiveProjectManagerFactory:
    @staticmethod
    def addArguments(parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "root",
            type=pathlib.Path,
            help="Folder containing <name>.git bare repositories",
        )
        parser.add_argument("--read-only", action="store_true")
        parser.add_argument("--author-name", default="Fontra Hive dev")
        parser.add_argument("--author-email", default="dev@fontrahive.local")
        parser.add_argument("--commit-delay", type=float, default=2.0, help="seconds")
        addCommitMaxIntervalArgument(parser)
        parser.add_argument(
            "--users",
            type=pathlib.Path,
            help="JSON file of users, organizations and project roles (default: "
            "<root>/hive-dev-users.json if it exists; without it, no login and "
            "everyone may edit everything)",
        )

    @staticmethod
    def getProjectManager(arguments: SimpleNamespace) -> ProjectManager:
        root = arguments.root.resolve()
        usersPath = getattr(arguments, "users", None) or root / DEV_USERS_FILE
        _logAccounts(root, usersPath)
        return DevHiveProjectManager(
            rootPath=root,
            readOnly=arguments.read_only,
            author=Signature(arguments.author_name, arguments.author_email),
            commitDelay=arguments.commit_delay,
            commitMaxInterval=arguments.commit_max_interval,
            directory=DevDirectory(usersPath) if usersPath.exists() else None,
        )


# At most one commit by one person in this many seconds: the edits in
# between go into their next commit (--commit-max-interval).
DEFAULT_COMMIT_MAX_INTERVAL = 5.0


def addCommitMaxIntervalArgument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--commit-max-interval",
        type=float,
        default=DEFAULT_COMMIT_MAX_INTERVAL,
        help="at most one commit by one person in this many seconds (default "
        f"{DEFAULT_COMMIT_MAX_INTERVAL:g}; 0: a commit after each pause of "
        "--commit-delay seconds)",
    )


DEV_USERS_FILE = "hive-dev-users.json"

# Fontra's view pages, served by Hive with its script added (see viewHandler).
FONTRA_VIEWS = ("editor", "fontoverview", "fontinfo", "applicationsettings")
PRESENCE_TIMEOUT = 20.0  # seconds without a heartbeat before someone is gone


def _logAccounts(root: pathlib.Path, usersPath: pathlib.Path) -> None:
    """Say at startup whether accounts are on: a misnamed users file would
    otherwise silently leave the server without sign-in."""
    if usersPath.exists():
        directory = DevDirectory(usersPath)
        logger.info(
            "Hive accounts: on (%s: %d users, %d projects)",
            usersPath,
            len(directory.users()),
            len(directory.data.get("projects", {})),
        )
        return
    logger.info("Hive accounts: off (no %s)", usersPath)
    lookalikes = sorted(p.name for p in root.glob("*users*.json"))
    if lookalikes:
        logger.warning(
            "Hive accounts: found %s in %s, but only %s is read: rename it to enable accounts",
            ", ".join(lookalikes),
            root,
            DEV_USERS_FILE,
        )


DEV_USER_COOKIE = "hive-dev-user"


def glyphPath(glyphName: str) -> str:
    return f"glyphs/{stringToFileName(glyphName)}.json"


def splitProjectIdentifier(identifier: str) -> tuple[str, str]:
    name, _, branch = identifier.partition("@")
    return name, branch or DEFAULT_BRANCH


class DevHiveProjectManager(CommentRoutesMixin):
    def __init__(
        self,
        rootPath: pathlib.Path,
        *,
        readOnly: bool = False,
        author: Signature | None = None,
        commitDelay: float = 2.0,
        commitMaxInterval: float = 0.0,
        directory: DevDirectory | None = None,
    ):
        self.rootPath = rootPath
        self.readOnly = readOnly
        self.author = author
        self.commitDelay = commitDelay
        self.commitMaxInterval = commitMaxInterval
        # None: no accounts (single author, everyone may edit everything).
        self.directory = directory
        self.fontHandlers: dict[str, FontHandler] = {}
        self._openings: dict[str, asyncio.Future] = {}  # key -> opening in progress
        # key -> the end of the closing of a font forgotten from fontHandlers
        # whose aclose has not ended (what waits in it not yet committed):
        # whoever looks for the font waits for it (audit G2-V2).
        self._closingFonts: dict[str, asyncio.Future] = {}
        # project name -> client id -> presence entry (see presenceHandler)
        self.presence: dict[str, dict[str, dict]] = {}
        self.runsRoot = runner.runsFolder(rootPath)
        from .export import BuildTracker

        # Where the builds of the Download panel are (see exportProgressHandler).
        self.exportBuilds = BuildTracker()
        # Who has a Download going on (waiting for the runner or running).
        self.exportsInProgress: set[str] = set()
        self._runSweepTask: asyncio.Task | None = None
        # The history, the font diff, the merge preview and the merge's
        # domain check: an executor of their own, a limit per person.
        self.historyWork = HistoryWork()
        self._aheadBehindCache = SizedCache(AHEAD_BEHIND_BYTES, AHEAD_BEHIND_ENTRIES)
        self._snapshotsCache = SizedCache(SNAPSHOTS_BYTES, SNAPSHOTS_ENTRIES)

    async def aclose(self) -> None:
        if self._runSweepTask is not None:
            self._runSweepTask.cancel()
        self.historyWork.shutdown()
        for fontHandler in list(self.fontHandlers.values()):
            await fontHandler.aclose()
        for closing in list(self._closingFonts.values()):
            await asyncio.shield(closing)

    # --- identity -------------------------------------------------------------

    async def authorize(self, request: web.Request) -> str | None:
        """The token of the request: ``"dev"`` without a directory, else the
        user chosen on the development login page (a plain cookie: this is
        for local development only, there is no password)."""
        if not _sameOrigin(request):
            return None
        if self.directory is None:
            return markReadOnlyConnection("dev", request)
        username = request.cookies.get(DEV_USER_COOKIE)
        if self.directory.user(username) is None:
            return None
        return markReadOnlyConnection(token_for(username), request)

    async def _accessForView(self, request: web.Request, name: str) -> Access | None:
        """The requester's access to a project, for a view page (None: none
        known)."""
        if self.directory is None:
            return None
        return self.accessFor(await self.authorize(request), name)

    async def _glyphsCompatibleOfView(self, request: web.Request, name: str) -> bool:
        """The option GlyphsApp-compatible of the branch a view page opens
        (``project=<name>@<branch>``; the default branch without one). True
        when it cannot be read: the server checks each edit anyway."""
        _, branch = splitProjectIdentifier(request.query.get("project", ""))
        if "@" not in request.query.get("project", ""):
            branch = await self._defaultBranch(request, name)
        try:
            repoPath, _ = await self._project(request, name, "read")
            on = await asyncio.to_thread(_glyphsCompatibleAt, repoPath, branch)
        except Exception:
            return True
        return True if on is None else on

    async def _mayOpen(self, request: web.Request, name: str) -> bool:
        """Whether the requester may read a project, for its pages (always,
        without a directory)."""
        if self.directory is None:
            return True
        access = self.accessFor(await self.authorize(request), name)
        return access is not None and access.can("read")

    def accessFor(self, token: str | None, projectName: str) -> Access | None:
        """What the holder of ``token`` may do on a project (None: nothing).
        Without a directory everyone is an anonymous admin."""
        if self.directory is None:
            return None
        return self.directory.access(username_from_token(token), projectName)

    async def _require(
        self, request: web.Request, projectName: str, capability: str
    ) -> Access | None:
        """For the Hive routes: raise unless the requester has ``capability``
        on the project. A project the requester cannot read looks absent."""
        if self.directory is None:
            return None
        access = self.accessFor(await self.authorize(request), projectName)
        if access is None or not access.can("read"):
            raise web.HTTPNotFound()
        if not access.can(capability):
            if capability in WRITE_DOMAINS and access.can("edit"):
                raise web.HTTPForbidden(text=refusal(capability))
            raise web.HTTPForbidden(text=f"{access.role} cannot {capability}")
        return access

    async def _project(
        self, request: web.Request, name: str, capability: str
    ) -> tuple[pathlib.Path, Access | None]:
        """For the Hive routes: the project's repository, and the requester's
        access, which must include ``capability``."""
        repoPath = self._repoPath(name)
        if repoPath is None:
            raise web.HTTPNotFound()
        return repoPath, await self._require(request, name, capability)

    async def _refuseBranchWrite(
        self,
        request: web.Request,
        name: str,
        repoPath: pathlib.Path,
        branch: str,
        access: Access | None,
        store: GitRepoStore | None = None,
    ) -> None:
        """403, with the sentence that says why, when the requester may not
        write ``branch``: the default branch without "editdefault", a branch
        kept to some people (fontra_hive.branchaccess)."""
        if access is None:
            return
        default = await self._defaultBranch(request, name)
        info = None
        if not isDefaultBranch(branch, default):
            own = store is None
            store = store or GitRepoStore.open(repoPath)
            try:
                info = store.branch_info().get(branch)
            finally:
                if own:
                    store.close()
        text = branchRefusal(access, branch, default, info)
        if text:
            raise web.HTTPForbidden(text=text)

    async def rootDocumentHandler(self, request: web.Request) -> web.Response:
        if self.directory is not None and await self.authorize(request) is None:
            return _htmlResponse(
                _devLoginPage(
                    self.directory, getattr(request, "query", {}).get("ref", "/")
                )
            )
        text = self.fontraClientFile("landing.html").read_text(encoding="utf-8")
        return _htmlResponse(injectHiveScripts(text))

    def fontraClientFile(self, fileName: str):
        """One of Fontra's built client files (a page of the editor)."""
        return resources.files("fontra") / "client" / fileName

    async def viewHandler(self, request: web.Request, *, view: str) -> web.Response:
        """Fontra's own view page, with the Hive script added. With accounts,
        a visitor who is not signed in goes to the sign-in page first and
        comes back here afterwards.

        With a site of its own for Try Fontra ($HIVE_TRY_URL), its pages are
        served there only, and the real projects never there: two origins,
        so that nothing opened in Try (files from anyone, run in the page)
        comes near the accounts' cookies and data."""
        onTry = _onTryHost(request)
        if _isTryRequest(request, view):
            if tryURL() and not onTry:
                raise web.HTTPFound(tryURL() + _pathQs(request, view))
            return await self.tryViewHandler(request, view=view)
        if onTry:
            main = os.environ.get("HIVE_PUBLIC_URL", "").rstrip("/")
            if not main:
                raise web.HTTPNotFound()
            raise web.HTTPFound(main + _pathQs(request, view))
        if self.directory is not None and await self.authorize(request) is None:
            ref = quote(str(getattr(request, "path_qs", f"/{view}.html")), safe="")
            raise web.HTTPFound(f"/?ref={ref}")
        name, _ = splitProjectIdentifier(request.query.get("project", ""))
        if name and not await self._mayOpen(request, name):
            # Said here, before Fontra's page opens a connection the server
            # would close without a word ("The connection to the server
            # closed unexpectedly"). The same page for a project that does
            # not exist: it says nothing of which ones do.
            return _noAccessResponse()
        # Font info opens writable for a designer to whom the project keeps
        # the font settings closed (audit G3-1, Jérémie's decision of 8 Dec
        # 2026): its zone of the bracket rules is theirs. The page keeps the
        # other panels read-only (hive-views.js, keepFontInfoToTheBracketRules);
        # the server refuses what goes beyond, read on what a change writes.
        # That is the GlyphsApp-compatible projects' (lot g3-s5): without the
        # option, the rules are font settings, as before G3, and Font info
        # opens read-only (Fontra's own read-only mode) for that designer.
        if (
            view == "fontinfo"
            and name
            and request.query.get("read-only", "").lower() != "true"
        ):
            access = await self._accessForView(request, name)
            if (
                access is not None
                and access.can("edit")
                and not access.can("fontsettings")
                and not await self._glyphsCompatibleOfView(request, name)
            ):
                raise web.HTTPFound(str(request.rel_url.update_query({"read-only": "true"})))
        try:
            text = self.fontraClientFile(f"{view}.html").read_text(encoding="utf-8")
        except FileNotFoundError:
            raise web.HTTPNotFound()
        return _htmlResponse(injectHiveScripts(text))

    async def tryViewHandler(self, request: web.Request, *, view: str) -> web.Response:
        """"Try Fontra": Fontra's own page with the engine in the browser,
        open to all.

        The font never reaches this server: ``client/try/try-engine.js``
        answers the editor's WebSocket calls in the browser, from the example
        font (nothing kept) or from a font kept in the browser, served by
        Hive's own code in Python there. So there is nothing to sign in to."""
        try:
            text = self.fontraClientFile(f"{view}.html").read_text(encoding="utf-8")
        except FileNotFoundError:
            raise web.HTTPNotFound()
        return _htmlResponse(
            injectTryScripts(
                text, pyodideURL(), fontcURL(), tryVersion(), plugins=hivePlugins()
            )
        )

    async def pythonBundleHandler(self, request: web.Request) -> web.Response:
        """/hive/try/python.zip: the Python "Try Fontra" runs in the browser
        (fontra_hive.trybundle), built once from this server's packages;
        /hive/try/python-glyphs.zip: what reads Glyphs files, loaded when
        one is opened."""
        from . import trybundle

        build = (
            trybundle.glyphsBundle
            if request.match_info.get("which") == "-glyphs"
            else trybundle.bundle
        )
        built = await asyncio.get_running_loop().run_in_executor(None, build)
        if built is None:
            raise web.HTTPNotFound(text="Glyphs files cannot be read on this server")
        data, etag = built
        headers = {"Cache-Control": "no-cache", "ETag": etag}
        if request.headers.get("If-None-Match") == etag:
            raise web.HTTPNotModified(headers=headers)
        return web.Response(body=data, content_type="application/zip", headers=headers)

    async def pyodideHandler(self, request: web.Request) -> web.Response:
        """/hive/pyodide/<file>: Pyodide, when this server hosts it
        ($HIVE_PYODIDE_DIR, the unpacked pyodide-core release); else 404 and
        the page takes it from the CDN."""
        folder = os.environ.get("HIVE_PYODIDE_DIR")
        name = request.match_info.get("name", "")
        if not folder or not re.fullmatch(r"[A-Za-z0-9_.-]+", name) or name[0] == ".":
            raise web.HTTPNotFound()
        path = pathlib.Path(folder) / name
        contentType = PYODIDE_CONTENT_TYPES.get(path.suffix.lower())
        if contentType is None or not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(
            path,
            headers={
                "Content-Type": contentType,
                "Cache-Control": "public, max-age=86400",
            },
        )

    async def fontcHandler(self, request: web.Request) -> web.Response:
        """/hive/try/fontc.wasm: fontc built for the browser
        (tools/build-fontc-wasm.sh), when this server has it
        ($HIVE_FONTC_WASM, the file): "Try Fontra" then exports TTF and
        WOFF2. Else 404."""
        path = os.environ.get("HIVE_FONTC_WASM")
        if not path or not pathlib.Path(path).is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(
            path,
            headers={"Content-Type": "application/wasm", "Cache-Control": "no-cache"},
        )

    async def tryHandler(self, request: web.Request) -> web.Response:
        """/try: Try Fontra's start page (client/try/try-start.html), on
        Try's own site when there is one. It opens the font last kept in the
        visitor's browser, or keeps the example font there first: Fontra with
        Hive from the start. The demo with nothing kept (TRY_DEMO_PAGE) is
        where the page falls back to when the browser cannot keep files."""
        if tryURL() and not _onTryHost(request):
            raise web.HTTPFound(tryURL() + TRY_START)
        text = (
            resources.files("fontra_hive")
            .joinpath("client", "try", "try-start.html")
            .read_text(encoding="utf-8")
        )
        return _htmlResponse(injectTryMeta(text, pyodideURL(), fontcURL(), tryVersion()))

    async def devLoginHandler(self, request: web.Request) -> web.Response:
        form = await request.post()
        username = form.get("user", "")
        if self.directory is None or self.directory.user(username) is None:
            raise web.HTTPBadRequest(text="unknown user")
        response = web.HTTPFound(_safeRef(form.get("ref")))
        response.set_cookie(DEV_USER_COOKIE, username, httponly=True, samesite="Lax")
        raise response

    async def devLogoutHandler(self, request: web.Request) -> web.Response:
        response = web.HTTPFound("/")
        response.del_cookie(DEV_USER_COOKIE)
        raise response

    async def meHandler(self, request: web.Request) -> web.Response:
        """Who is logged in (for the Hive UI in Fontra's views)."""
        if self.directory is None:
            return web.json_response({"user": None, "accounts": False})
        user = self.directory.user(username_from_token(await self.authorize(request)))
        if user is None:
            raise web.HTTPUnauthorized()
        return web.json_response(
            {
                "user": {
                    "username": user.username,
                    "name": user.name,
                    "email": user.email,
                },
                "accounts": True,
            }
        )

    async def accessHandler(self, request: web.Request) -> web.Response:
        """The requester's role and capabilities on a project."""
        name = request.match_info["name"]
        repoPath, access = await self._project(request, name, "read")
        # The option GlyphsApp-compatible of the branch (lot g3-s5): the
        # pages show the GlyphsApp model only where it is on.
        branch = request.query.get("branch") or await self._defaultBranch(request, name)
        try:
            on = await asyncio.to_thread(_glyphsCompatibleAt, repoPath, branch)
        except Exception:
            on = None
        if access is None:
            body = {"role": None, "capabilities": ["*"]}
        else:
            body = access.to_json()
        if on is not None:
            body["glyphsappCompatible"] = on
        return web.json_response(body)

    def _repoPath(self, name: str) -> pathlib.Path | None:
        if not name or "/" in name or name.startswith("."):
            return None
        path = self.rootPath / f"{name}.git"
        return path if path.is_dir() else None

    async def presenceHandler(self, request: web.Request) -> web.Response:
        """Heartbeat of one open view: who, where (view, branch, glyph).
        Answers with the others currently on the project."""
        name = request.match_info["name"]
        _, access = await self._project(request, name, "read")
        body = await request.json()
        client = str(body.get("client", ""))[:64]
        if not client:
            raise web.HTTPBadRequest(text="client is required")
        user = access.user if access is not None else None
        now = time.monotonic()
        entries = self.presence.setdefault(name, {})
        entries[client] = {
            "username": user.username if user else "dev",
            "name": user.name if user else "Anonymous",
            "role": access.role if access else None,
            "view": str(body.get("view", ""))[:32],
            "branch": str(body.get("branch", ""))[:64],
            "glyph": body.get("glyph") if isinstance(body.get("glyph"), str) else None,
            "seen": now,
        }
        for key in [
            k for k, e in entries.items() if now - e["seen"] > PRESENCE_TIMEOUT
        ]:
            del entries[key]
        others = [
            {k: v for k, v in e.items() if k != "seen"}
            for k, e in sorted(entries.items(), key=lambda item: item[1]["name"])
            if k != client
        ]
        return web.json_response({"others": others})

    async def membersHandler(self, request: web.Request) -> web.Response:
        """Who has a role on the project, and whether the requester may
        change it (in development: outside collaborators in the users file)."""
        name = request.match_info["name"]
        if self._repoPath(name) is None:
            raise web.HTTPNotFound()
        if self.directory is None:
            return web.json_response(
                {"members": [], "canManage": False, "accounts": False}
            )
        access = await self._require(request, name, "read")
        members = self.directory.members(name)
        canManage = access.can("invite")
        memberNames = {m["username"] for m in members}
        users = (
            [
                {"username": u.username, "name": u.name}
                for u in self.directory.users()
                if u.username not in memberNames
            ]
            if canManage
            else []
        )
        return web.json_response(
            {
                "members": members,
                "canManage": canManage,
                "you": access.user.username,
                "users": users,
                "roles": list(ROLES),
                "accounts": True,
            }
        )

    async def projectMembers(self, name: str) -> list[dict]:
        """Everyone with a role on the project (username, name, role), for
        assigning comments. Empty without accounts."""
        if self.directory is None:
            return []
        return [
            {
                "username": m["username"],
                "name": m["name"],
                "role": m["role"],
                **({"uid": m["uid"]} if m.get("uid") else {}),
            }
            for m in self.directory.members(name)
        ]

    async def setMemberHandler(self, request: web.Request) -> web.Response:
        """Add, change or remove an outside collaborator (managers, admins)."""
        name = request.match_info["name"]
        if self._repoPath(name) is None or self.directory is None:
            raise web.HTTPNotFound()
        await self._require(request, name, "invite")
        body = await request.json()
        try:
            self.directory.set_collaborator(
                name, body.get("username"), body.get("role")
            )
        except KeyError as error:
            raise web.HTTPNotFound(text=str(error))
        except ValueError as error:
            raise web.HTTPConflict(text=str(error))
        return await self.membersHandler(request)

    async def projectAvailable(self, projectIdentifier: str, token: str) -> bool:
        name, branch = splitProjectIdentifier(projectIdentifier)
        token, _ = splitReadOnlyMark(token)
        repoPath = self._repoPath(name)
        if repoPath is None:
            return False
        if self.directory is not None and self.accessFor(token, name) is None:
            return False
        store = GitRepoStore.open(repoPath)
        try:
            return store.head(branch) is not None
        finally:
            store.close()

    async def getProjectList(self, token: str) -> list[str]:
        projects = []
        for repoPath in sorted(self.rootPath.glob("*.git")):
            if not repoPath.is_dir():
                continue
            name = repoPath.name[: -len(".git")]
            if self.directory is not None and self.accessFor(token, name) is None:
                continue
            store = GitRepoStore.open(repoPath)
            try:
                branches = store.branches()
                if DEFAULT_BRANCH in branches:  # the default branch comes first
                    projects.append(name)
                projects.extend(f"{name}@{b}" for b in branches if b != DEFAULT_BRANCH)
            finally:
                store.close()
        return projects

    async def getRemoteSubject(
        self, projectIdentifier: str, token: str, readOnly: bool = False
    ) -> FontHandler | None:
        name, branch = splitProjectIdentifier(projectIdentifier)
        token, _ = splitReadOnlyMark(token)  # the connection keeps its mark
        if self.directory is not None and self.accessFor(token, name) is None:
            return None  # not a member: the connection is refused
        repoPath = self._repoPath(name)
        if repoPath is None:
            return None
        return await self._openFontHandler(
            repoPath,
            branch,
            identifier=f"{name}@{branch}",
            accessForToken=(
                (lambda token, name=name: self.accessFor(token, name))
                if self.directory is not None
                else None
            ),
            readOnly=readOnly,
            defaultBranch=DEFAULT_BRANCH,
        )

    @staticmethod
    def _handlerKey(repoPath: pathlib.Path, branch: str) -> str:
        return f"{repoPath.name}@{branch}"

    async def _openFontHandler(
        self,
        repoPath: pathlib.Path,
        branch: str,
        *,
        identifier: str,
        accessForToken,
        readOnly: bool,
        defaultBranch: str = DEFAULT_BRANCH,
    ) -> FontHandler | None:
        """The one shared handler of a project's branch, opened if needed.
        Who may write the branch (the default one, or one kept to some
        people) is asked at each edit (fontra_hive.branchaccess)."""
        key = self._handlerKey(repoPath, branch)
        # A font that is closing is opened again once what waited in it is
        # committed (audit G2-V2): the new one reads it.
        await self._closingEnded(key)
        fontHandler = self.fontHandlers.get(key)
        if fontHandler is not None:
            return fontHandler
        # Two people opening the branch at once share one opening.
        opening = self._openings.get(key)
        if opening is not None:
            return await asyncio.shield(opening)
        opening = asyncio.ensure_future(
            self._makeFontHandler(
                repoPath,
                branch,
                key=key,
                identifier=identifier,
                accessForToken=accessForToken,
                readOnly=readOnly,
                defaultBranch=defaultBranch,
            )
        )
        self._openings[key] = opening
        try:
            return await asyncio.shield(opening)
        finally:
            if self._openings.get(key) is opening and opening.done():
                del self._openings[key]

    async def _makeFontHandler(
        self,
        repoPath: pathlib.Path,
        branch: str,
        *,
        key: str,
        identifier: str,
        accessForToken,
        readOnly: bool,
        defaultBranch: str,
    ) -> FontHandler | None:
        def openBackend():
            # In a thread: the listing of the commit (63,000 files for a CJK
            # font) and Fontra's reading of glyph-info.csv would hold the
            # event loop, and every editor of the server, meanwhile.
            store = GitRepoStore.open(repoPath)
            if store.head(branch) is None:
                store.close()
                return None
            if not (self.readOnly or readOnly or follows_remote(branch)):
                _stampGlyphsCompatible(store, defaultBranch, self.author)
            try:
                return GitFontraBackend(
                    store,
                    branch,
                    author=self.author,
                    commit_delay=self.commitDelay,
                    commit_max_interval=self.commitMaxInterval,
                    read_only=self.readOnly or readOnly,
                )
            except BaseException:
                store.close()
                raise

        backend = await asyncio.get_running_loop().run_in_executor(None, openBackend)
        if backend is None:
            return None
        store = backend.store

        async def closeFontHandler():
            logger.info("closing FontHandler for %r", identifier)
            # Found as closing until its aclose has committed what waits in
            # it: a gesture, a merge or an advance made meanwhile waits for
            # that, then sees the head that moved (audit G2-V2).
            closed = asyncio.get_running_loop().create_future()
            self._closingFonts[key] = closed
            self.fontHandlers.pop(key, None)
            assert fontHandler is not None
            try:
                await fontHandler.aclose()
                store.close()
            finally:
                if self._closingFonts.get(key) is closed:
                    del self._closingFonts[key]
                closed.set_result(None)

        branchInfo = BranchInfoCache()

        def branchRefusalFor(access):
            # The default branch as the connection's access says it now (its
            # cache is refreshed in the background), not as it was when the
            # handler opened: an admin may change it meanwhile (audit R2D-7).
            default = getattr(access, "defaultBranch", None) or defaultBranch
            info = None
            if not isDefaultBranch(branch, default):
                info = branchInfo.get(store).get(branch)
            return branchRefusal(access, branch, default, info)

        logger.info("new FontHandler for %r (head %s)", identifier, backend.head)
        fontHandler = HiveFontHandler(
            backend=backend,
            projectIdentifier=identifier,
            metaInfoProvider=self,
            # With accounts, read-only is decided per connection by the
            # role; the handler itself is shared by everyone. A branch that
            # follows the remote repository is read only for all.
            readOnly=self.readOnly
            or follows_remote(branch)
            or (readOnly and accessForToken is None),
            followsRemote=follows_remote(branch),
            allConnectionsClosedCallback=closeFontHandler,
            accessForToken=accessForToken,
            branchRefusalFor=branchRefusalFor,
            # "File › Export as" lists these; Hive's page script turns the
            # choice into a download from /api/hive/projects/<id>/export.
            exportManager=self.makeExportManager(backend),
        )
        await fontHandler.startTasks()
        self.fontHandlers[key] = fontHandler
        return fontHandler

    def makeExportManager(self, backend=None):
        """What "File › Export as" lists (Try Fontra adds what the browser
        compiles); Glyphs when the branch of ``backend`` has its Glyphs
        source."""
        return HiveExportManager(backend)

    def setupWebRoutes(self, server) -> None:
        server.httpApp.add_routes(self.webRoutes())

        async def startRunSweeps(app):
            self.startRunSweeps()

        server.httpApp.on_startup.append(startRunSweeps)

    def webRoutes(self) -> list:
        return [
            web.post("/hive/dev-login", self.devLoginHandler),
            web.get("/hive/logout", self.devLogoutHandler),
            *self.projectRoutes(),
        ]

    def projectRoutes(self) -> list:
        return [
            # Registered before Fontra adds its own route for the
            # "fontra.webcontent" entry point, so this one answers.
            *(
                web.get(f"/{view}.html", partial(self.viewHandler, view=view))
                for view in FONTRA_VIEWS
            ),
            web.get("/try", self.tryHandler),
            web.get("/hive/try/python{which:(-glyphs)?}.zip", self.pythonBundleHandler),
            web.get("/hive/pyodide/{name}", self.pyodideHandler),
            web.get("/hive/try/fontc.wasm", self.fontcHandler),
            web.get("/hive/views/register.js", self.registerScriptHandler),
            web.get("/hive/{path:.*}", self.clientFileHandler),
            # Editor plug-ins Hive serves from a folder ($HIVE_PLUGINS_DIR):
            # U+Marks at /umarks/.
            *(
                web.get(
                    f"/{name}/{{path:.*}}",
                    partial(self.folderPluginHandler, plugin=name),
                )
                for name in FOLDER_PLUGINS
            ),
            web.get("/favicon.ico", self.faviconHandler),
            web.get("/api/hive/me", self.meHandler),
            web.get("/api/hive/projects/{name}/access", self.accessHandler),
            web.post("/api/hive/projects/{name}/presence", self.presenceHandler),
            web.get("/api/hive/projects/{name}/members", self.membersHandler),
            web.post("/api/hive/projects/{name}/members", self.setMemberHandler),
            web.get("/api/hive/projects/{name}/branches", self.branchesHandler),
            web.post("/api/hive/projects/{name}/branches", self.createBranchHandler),
            web.delete("/api/hive/projects/{name}/branches", self.deleteBranchHandler),
            web.post(
                "/api/hive/projects/{name}/branches/restore", self.restoreBranchHandler
            ),
            web.get(
                "/api/hive/projects/{name}/branches/writers", self.branchWritersHandler
            ),
            web.put(
                "/api/hive/projects/{name}/branches/writers", self.branchWritersHandler
            ),
            web.get(
                "/api/hive/projects/{name}/merge-preview", self.mergePreviewHandler
            ),
            web.post("/api/hive/projects/{name}/merge", self.mergeHandler),
            web.get("/api/hive/projects/{name}/merge-presets", self.mergePresetsHandler),
            web.get(
                "/api/hive/projects/{name}/merge-presets/{preset}/match",
                self.mergePresetMatchHandler,
            ),
            web.get("/api/hive/projects/{name}/log", self.logHandler),
            web.get("/api/hive/projects/{name}/font-diff", self.fontDiffHandler),
            web.get("/api/hive/projects/{name}/glyph", self.glyphHandler),
            web.get("/api/hive/projects/{name}/font-axes", self.fontAxesHandler),
            web.get("/api/hive/projects/{name}/glyphs-file", self.glyphsFileHandler),
            web.get(
                "/api/hive/projects/{name}/glyphsapp-compatible",
                self.glyphsCompatibleHandler,
            ),
            web.put(
                "/api/hive/projects/{name}/glyphsapp-compatible",
                self.glyphsCompatibleHandler,
            ),
            web.get("/api/hive/projects/{name}/glyph-deduced", self.glyphDeducedHandler),
            web.get("/api/hive/projects/{name}/metrics", self.metricsHandler),
            web.post(
                "/api/hive/projects/{name}/metrics/update", self.metricsUpdateHandler
            ),
            web.get(
                "/api/hive/projects/{name}/glyph-outline", self.glyphOutlineHandler
            ),
            web.get("/api/hive/projects/{name}/head", self.headHandler),
            web.post("/api/hive/projects/{name}/restore", self.restoreHandler),
            web.post(
                "/api/hive/projects/{name}/restore-font", self.restoreFontHandler
            ),
            web.get("/api/hive/projects/{name}/snapshots", self.snapshotsHandler),
            web.post("/api/hive/projects/{name}/snapshot", self.snapshotHandler),
            web.post(
                "/api/hive/projects/{name}/glyph-snapshot", self.glyphSnapshotHandler
            ),
            web.get("/api/hive/projects/{name}/export", self.exportHandler),
            web.get("/api/hive/export-formats", self.exportFormatsHandler),
            web.get(
                "/api/hive/recipe-runs/{run}/progress", self.exportProgressHandler
            ),
            web.get(
                "/api/hive/recipe-runs/{run}/artifacts/{artifact}",
                self.recipeArtifactHandler,
            ),
            *self.commentRoutes(),
        ]

    async def glyphsCompatibleHandler(self, request: web.Request) -> web.Response:
        """The project's option GlyphsApp-compatible (lot g3-s5,
        :mod:`fontra_hive.glyphscompat`). ``GET`` (whoever may read the
        project): ``{on, branch, mayChange}``, as the default branch has it
        (``?branch=``: that branch). ``PUT`` with ``{"on": true|false}``:
        the project's admins only (``administer``); written into every
        branch but those that follow the remote repository (Jérémie's answer
        of 13 December 2026, 11 h 18), one commit each, in the admin's
        name, by the open font when there is one (what waits there goes
        first, the editors reload). Nothing else of the font changes."""
        name = request.match_info["name"]
        repoPath, access = await self._project(request, name, "read")
        default = await self._defaultBranch(request, name)
        # The project's admins, who may write the font now (a read-only
        # plan keeps their role, not the writing).
        mayChange = access is None or (access.can("administer") and access.can("edit"))
        changed: list[str] = []
        if request.method == "PUT":
            if access is not None and not access.can("administer"):
                raise web.HTTPForbidden(
                    text="Only the admins of a project turn GlyphsApp-compatible on or off."
                )
            if not mayChange:
                notice = getattr(access, "notice", None) or {}
                raise web.HTTPForbidden(text=notice.get("text") or "You cannot change this font now.")
            if self.readOnly:
                raise web.HTTPForbidden(text="read-only server")
            try:
                body = await request.json()
            except Exception:
                raise web.HTTPBadRequest(text="Not JSON.")
            on = body.get("on") if isinstance(body, dict) else None
            if not isinstance(on, bool):
                raise web.HTTPBadRequest(text="on: true or false.")
            author = _author(access, self.author)
            branches = await asyncio.to_thread(_branchesOf, repoPath)
            for branch in branches:
                if follows_remote(branch):
                    continue
                if await self._setGlyphsCompatible(repoPath, branch, on, author):
                    changed.append(branch)
        branch = request.query.get("branch") or default
        on = await asyncio.to_thread(_glyphsCompatibleAt, repoPath, branch)
        if on is None:
            raise web.HTTPNotFound(text=f"No branch {branch!r}.")
        body: dict[str, Any] = {"on": on, "branch": branch, "mayChange": mayChange}
        if request.method == "PUT":
            body["changed"] = changed
        return web.json_response(body)

    async def glyphDeducedHandler(self, request: web.Request) -> web.Response:
        """What GlyphsApp deduces of a glyph from its name (``name``) and its
        code points (``unicodes``: hexadecimal, comma-separated), as glyphsLib
        reads GlyphsApp's GlyphData (:mod:`fontra_hive.glyphdeduced`): the
        grey placeholders of the GlyphsApp panel's glyph properties (lot
        g3-s5, point 4). Whoever may read the project; nothing written."""
        from . import glyphdeduced

        await self._project(request, request.match_info["name"], "read")
        name = request.query.get("name", "")
        unicodes = [u for u in request.query.get("unicodes", "").split(",") if u]
        found = await asyncio.to_thread(glyphdeduced.deduced, name, unicodes)
        return web.json_response({"name": name, "deduced": found})

    async def _setGlyphsCompatible(self, repoPath, branch: str, on: bool, author) -> bool:
        """The option written at the head of ``branch`` (False: it had it
        already). By the open font's backend when there is one, else in a
        commit thread; again on a head that moved meanwhile."""
        message = f"GlyphsApp-compatible: {glyphscompat.words(on)}\n\nChanged in Project settings."
        for attempt in range(5):
            read = await asyncio.to_thread(_fontDataAtHead, repoPath, branch)
            if read is None:
                return False
            head, data = read
            if glyphscompat.kept(glyphscompat.custom_data_of(data)) is on:
                return False
            changes = {glyphscompat.FONT_DATA: glyphscompat.font_data_with(data, on)}
            try:
                await self._commitGesture(
                    repoPath, branch, changes, message=message, author=author, expectedHead=head
                )
                return True
            except RefMovedError:
                continue
        raise web.HTTPConflict(text=f"The branch {branch} kept moving. Try again.")

    async def exportFormatsHandler(self, request: web.Request) -> web.Response:
        """What this server can export: sources always, fonts when it can
        build them. With ``project`` (for whoever may export it): ``glyphs``,
        the Glyphs download (:meth:`_glyphsVersions`)."""
        from . import export

        labels = export.all_formats()
        body: dict[str, Any] = {
            "formats": [
                {"format": f, "label": labels[f][0]}
                for f in export.supported_formats()
            ]
        }
        name = request.query.get("project")
        if name:
            repoPath, _ = await self._project(request, name, "export")
            body["glyphs"] = await asyncio.get_running_loop().run_in_executor(
                None, self._glyphsVersions, repoPath
            )
        return web.json_response(body)

    @staticmethod
    def _glyphsVersions(repoPath) -> dict:
        """The Glyphs download: ``{format, label, available, branches,
        snapshots}``. ``available``: this server can write Glyphs files
        (then every branch and snapshot can be downloaded as one); each
        branch and snapshot as ``{name, template}``, ``template`` true when
        its version has its Glyphs source (the font is written into it),
        false when the export builds a skeleton (a font born in Hive). The
        lists are empty when the server cannot write Glyphs files."""
        from . import export

        found: dict[str, Any] = {
            "format": "glyphs",
            "label": export.GLYPHS_FORMATS["glyphs"][0],
            "available": False,
            "branches": [],
            "snapshots": [],
        }
        if not export.can_export_glyphs() or not repoPath.is_dir():
            return found
        found["available"] = True
        store = GitRepoStore.open(repoPath)
        try:
            for branch in store.branches():
                head = store.head(branch)
                if head:
                    found["branches"].append(
                        {"name": branch, "template": bool(store.glyphs_template(head))}
                    )
            for name in store.snapshot_tag_names():
                commit = store.snapshot_commit(name)
                if commit:
                    found["snapshots"].append(
                        {"name": name, "template": bool(store.glyphs_template(commit))}
                    )
        finally:
            store.close()
        return found

    async def exportHandler(self, request: web.Request) -> web.StreamResponse:
        """Download a branch of a project (``branch``), or one of its
        snapshots (``ref=snapshot/<name>``): its sources (.fontra or
        .designspace + UFOs, zipped) or, when the server can build them,
        fonts. Needs the "export" capability (managers and admins). Edits not
        yet committed to a branch are committed first; the build is the
        built-in recipe "download", run by the recipe runner, one at a time."""
        from . import export

        name = request.match_info["name"]
        repoPath, access = await self._project(request, name, "export")
        format = request.query.get("format", "fontra")
        if format == "glyphs":
            if not export.can_export_glyphs():
                raise web.HTTPBadRequest(text="Cannot export as 'glyphs' here.")
        elif format not in export.supported_formats():
            raise web.HTTPBadRequest(text=f"Cannot export as {format!r} here.")
        ref = request.query.get("ref")
        if ref is not None:
            # A snapshot, as it was named: what was shown to a client. Only a
            # snapshot's tag, never another reference.
            if "branch" in request.query:
                raise web.HTTPBadRequest(text="Give a branch or a snapshot, not both.")
            snapshot = ref[len("snapshot/") :] if ref.startswith("snapshot/") else ""
            if not snapshot:
                raise web.HTTPBadRequest(
                    text="Only a snapshot can be downloaded this way (ref=snapshot/<name>)."
                )
            store = GitRepoStore.open(repoPath)
            try:
                head = store.snapshot_commit(snapshot)
            finally:
                store.close()
            if head is None:
                raise web.HTTPNotFound(text=f"No snapshot {snapshot!r}.")
            stem = export.safe_stem(f"{name.split('/')[-1]}-{snapshot}")
        else:
            branch = request.query.get("branch", DEFAULT_BRANCH)
            backend = await self._openBackend(repoPath, branch)
            if backend is not None:
                # What waits, committed in the backend's commit thread, after
                # the commit in flight: never on the event loop (audit G2-F4).
                await backend.commit_in_background()
            store = GitRepoStore.open(repoPath)
            try:
                head = store.head(branch)
            finally:
                store.close()
            if head is None:
                raise web.HTTPNotFound(text=f"No branch {branch!r}.")
            stem = export.safe_stem(
                name.split("/")[-1] + ("" if branch == DEFAULT_BRANCH else f"-{branch}")
            )
        # One export at a time per person, asked before the run is opened.
        # hive-api's stable id; in development (no uid) the username.
        who = (access.user.uid or access.user.username) if access is not None else ""
        if who in self.exportsInProgress:
            raise web.HTTPConflict(text=export.EXPORT_IN_PROGRESS)
        self.exportsInProgress.add(who)
        try:
            if format == "glyphs":
                # One Glyphs file per combination of the values of the
                # discrete axes: refused before the run beyond the most
                # (audit G2-1; the export refuses as well).
                refusal = await asyncio.to_thread(_combinationsRefusal, repoPath, head)
                if refusal:
                    raise web.HTTPUnprocessableEntity(text=refusal)
            token = await self.authorize(request)
            # The browser's own identifier, to be asked about while this goes on.
            tracked = request.query.get("run")
            if tracked is not None:
                try:
                    self.exportBuilds.start(tracked, name)
                except ValueError as error:
                    if str(error) == "known identifier":
                        raise web.HTTPConflict(text="This run is known.")
                    raise web.HTTPBadRequest(text="Not a run identifier.")
            try:
                result = await runner.runRecipe(
                    runner.downloadRequest(
                        name,
                        head,
                        stem,
                        format,
                        user=who,
                    ),
                    resolver=projectResolverFor(self, token),
                    registry=self.recipeRuns,
                    runsRoot=self.runsRoot,
                    serverPaths=[self.rootPath],
                    onProgress=(
                        (lambda event: self.exportBuilds.update(tracked, event))
                        if tracked
                        else None
                    ),
                )
            except runner.RunRefused as error:
                if tracked:
                    self.exportBuilds.finish(tracked, False)
                return web.Response(status=error.status, text=error.text)
            except BaseException:
                if tracked:
                    self.exportBuilds.finish(tracked, False)
                raise
            if tracked:
                self.exportBuilds.finish(tracked, result.succeeded)
            try:
                if not result.succeeded:
                    # The log stays here (no path of the server in it); the
                    # browser gets one of our sentences.
                    logger.warning(
                        "export of %s as %s ended %s: %s",
                        name,
                        format,
                        result.state,
                        result.log[-2000:],
                    )
                    message = export.failure_message(result)
                    if message in (export.FEATURES_REFUSED, export.TOO_MANY_COMBINATIONS):
                        raise web.HTTPUnprocessableEntity(text=message)
                    if message == export.EXPORT_TOO_LONG:
                        raise web.HTTPGatewayTimeout(text=message)
                    raise web.HTTPInternalServerError(text=message)
                return await _sendFile(
                    request, result.directory / result.artifacts[0]["name"]
                )
            finally:
                result.discard()
        finally:
            self.exportsInProgress.discard(who)

    async def exportProgressHandler(self, request: web.Request) -> web.Response:
        """Where a Download build is: ``{state, stage, engine, fallback,
        seconds}``, for whoever may read the project, while it runs and a
        little after. The identifier is the one the browser gave the export."""
        run = request.match_info["run"]
        project = self.exportBuilds.project(run)
        if project is None:
            raise web.HTTPNotFound()
        await self._project(request, project, "read")
        snapshot = self.exportBuilds.snapshot(run)
        if snapshot is None:
            raise web.HTTPNotFound()
        return web.json_response(snapshot, headers={"Cache-Control": "no-store"})

    async def recipeArtifactHandler(self, request: web.Request) -> web.StreamResponse:
        """A file of a recipe run, for whoever may read the recipe."""
        token = await self.authorize(request)
        run = request.match_info["run"]
        artifact = await self.recipeRuns.artifact(
            run,
            request.match_info["artifact"],
            token,
            projectResolverFor(self, token),
        )
        if artifact is None:
            raise web.HTTPNotFound()
        path = self.runsRoot / run / pathlib.PurePath(artifact["name"]).name
        if not path.is_file():
            raise web.HTTPGone(text="This file is no longer kept.")
        return await _sendFile(request, path)

    @property
    def recipeRuns(self) -> runner.RunRegistry:
        return runner.LocalRunRegistry(self.runsRoot)

    async def sweepRuns(self, startedAt: str | None = None) -> str | None:
        """One sweep of recipe runs. ``startedAt``, while the runs of the
        previous server are not closed yet; returns it until they are."""
        registry = self.recipeRuns
        try:
            if startedAt is not None:
                await runner.sweepInterruptedRuns(registry, self.runsRoot, startedAt)
                startedAt = None
            await runner.sweepExpiredRuns(registry, self.runsRoot)
        except HiveApiUnavailable as error:
            logger.warning("recipe runs not swept: %s", error)
        except Exception:  # never stop sweeping
            logger.exception("sweeping recipe runs")
        return startedAt

    async def _sweepRunsPeriodically(self, startedAt: str) -> None:
        pending: str | None = startedAt
        while True:
            pending = await self.sweepRuns(pending)
            await asyncio.sleep(runner.SWEEP_SECONDS)

    def startRunSweeps(self) -> None:
        """When the server starts, before it serves anyone: no run is going
        on, so what is left of working folders is a stopped server's."""
        startedAt = datetime.datetime.now(datetime.timezone.utc).isoformat()
        runner.removeWorkFolders(self.runsRoot)
        self._runSweepTask = asyncio.create_task(
            self._sweepRunsPeriodically(startedAt)
        )

    async def faviconHandler(self, request: web.Request) -> web.Response:
        """/favicon.ico, which browsers ask for on every site."""
        data = resources.files("fontra_hive").joinpath("client", "icons", "favicon.ico")
        return web.Response(
            body=data.read_bytes(),
            content_type="image/x-icon",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    async def clientFileHandler(self, request: web.Request) -> web.Response:
        """The editor plug-in's files, always revalidated by the browser;
        its modules (``plugin/*.js``) with the plug-in's version in the
        address of each module they import (:func:`_pluginModuleResponse`).

        Fontra's own static handler sends ``Last-Modified`` (server start) and
        no ``Cache-Control``: browsers then reuse a cached ``init.js`` without
        asking, and a reload does not refresh a module the editor loads with
        ``import()``, so a new plug-in version may never show. Here every
        request is revalidated (``no-cache``) against an ETag of the content:
        a 304 when nothing changed, the new file as soon as it did.
        """
        parts = request.match_info.get("path", "").split("/")
        if not parts or any(p in ("", ".", "..") or p.startswith(".") for p in parts):
            raise web.HTTPNotFound()
        contentType = CLIENT_CONTENT_TYPES.get(parts[-1].rsplit(".", 1)[-1].lower())
        if contentType is None:
            raise web.HTTPNotFound()
        resource = resources.files("fontra_hive").joinpath("client", *parts)
        try:
            data = resource.read_bytes()
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
            raise web.HTTPNotFound()
        if len(parts) == 2 and parts[0] == PLUGIN_FOLDER and parts[1].endswith(".js"):
            return _pluginModuleResponse(request, data)
        if parts[-1].endswith(".js") and parts[0] != PLUGIN_FOLDER:
            # A page script importing a module of the plug-in asks for it at
            # the address the plug-in uses: one instance of it in the page.
            data = versionedPluginImports(data, pluginVersion())
        return _revalidatedResponse(request, data, contentType)

    async def registerScriptHandler(self, request: web.Request) -> web.Response:
        """/hive/views/register.js, with the list of the editor plug-ins this
        server serves written into it (hivePlugins): the script runs before
        Fontra's modules and registers them in the browser, without asking
        the server anything. Revalidated like the other files: a plug-in
        added or removed changes the script, and so its ETag."""
        source = (
            resources.files("fontra_hive")
            .joinpath("client", "views", "register.js")
            .read_text(encoding="utf-8")
        )
        data = renderRegisterScript(source, hivePlugins()).encode("utf-8")
        return _revalidatedResponse(request, data, "text/javascript")

    async def folderPluginHandler(
        self, request: web.Request, *, plugin: str
    ) -> web.Response:
        """/<plugin>/<file>: an editor plug-in entirely in the browser (U+Marks),
        served from its folder in $HIVE_PLUGINS_DIR, a checkout of its public
        repository at a pinned tag (hive-api's install.sh). Files only (no
        listing of a folder), nothing hidden or outside the folder, a few
        types, always revalidated: a plug-in updated on the server is the one
        the browser gets at the next reload. 404 when the folder is not there
        (the plug-in is then not in hivePlugins either)."""
        folder = folderPluginPath(plugin)
        parts = request.match_info.get("path", "").split("/")
        if folder is None or any(
            p in ("", ".", "..") or p.startswith(".") for p in parts
        ):
            raise web.HTTPNotFound()
        contentType = FOLDER_PLUGIN_CONTENT_TYPES.get(
            parts[-1].rsplit(".", 1)[-1].lower() if "." in parts[-1] else ""
        )
        if contentType is None:
            raise web.HTTPNotFound()
        path = folder.joinpath(*parts)
        try:
            # Not through a link to elsewhere either.
            if not path.resolve().is_relative_to(folder.resolve()):
                raise web.HTTPNotFound()
            data = path.read_bytes()
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError, OSError):
            raise web.HTTPNotFound()
        return _revalidatedResponse(request, data, contentType)

    async def restoreHandler(self, request: web.Request) -> web.Response:
        """Bring one glyph back to the state it had at ``ref``, as a new commit.

        History is never rewritten: the old glyph file is committed again on
        top of the branch. If the project is open in the editor, the commit
        is made by its backend, after the edits in waiting, in its commit
        thread, and every connected client reloads the glyph
        (:meth:`_commitGesture`, audit G2-R1).
        """
        name = request.match_info["name"]
        glyphName = request.query.get("glyph")
        ref = request.query.get("ref")
        branch = request.query.get("branch", DEFAULT_BRANCH)
        repoPath, access = await self._project(request, name, "read")
        if not glyphName or not ref:
            raise web.HTTPBadRequest(text="glyph and ref are required")
        if self.readOnly:
            raise web.HTTPForbidden(text="read-only server")
        _refuseFollowsRemote(branch)
        access = await self._require(request, name, "edit")
        await self._refuseBranchWrite(request, name, repoPath, branch, access)

        # Its own repository object: the open font may close meanwhile, and
        # its backend is looked for at each step (audit G2-F3).
        store = GitRepoStore.open(repoPath)
        path = glyphPath(glyphName)
        try:
            head = store.head(branch)
            if head is None:
                raise web.HTTPNotFound(text=f"no branch {branch}")
            try:
                sha = store.resolve_commit(ref)
                data = store.read_file(sha, path)
            except (KeyError, ValueError):
                raise web.HTTPNotFound(text=f"{glyphName} does not exist at {ref}")
            message = (
                f"Restore {one_line(glyphName)} to {sha[:10]}\n\n"
                + "".join(
                    f"{line}\n" for line in [glyphs_trailer([glyphName])] if line
                )
                + f"Hive-Restore: {sha}\n"
            )
            for attempt in range(3):
                backend = await self._openBackend(repoPath, branch)
                if backend is not None:
                    # Pending edits first, so nothing is lost: in the
                    # backend's commit thread (audit G2-4).
                    await backend.commit_in_background()
                head = store.head(branch)
                try:
                    current = store.read_file(head, path)
                except KeyError:
                    current = None
                if current == data:
                    return web.json_response(
                        {"branch": branch, "head": head, "restored": sha, "changed": False}
                    )
                try:
                    newHead = await self._commitGesture(
                        repoPath,
                        branch,
                        {path: data},
                        message=message,
                        author=_author(access, self.author),
                        expectedHead=head,
                    )
                    break
                except RefMovedError:
                    continue  # someone committed meanwhile: look again
            else:
                raise web.HTTPConflict(text="The branch kept moving. Try again.")
        finally:
            store.close()
        return web.json_response(
            {"branch": branch, "head": newHead, "restored": sha, "changed": True}
        )

    async def restoreFontHandler(self, request: web.Request) -> web.Response:
        """Bring the whole font, or some parts of it (``parts``, comma
        separated: :data:`fontrestore.PARTS`), back to the state they had at
        ``ref`` (a version or a snapshot), as a new commit. ``tzOffset``
        (the browser's ``getTimezoneOffset()``) dates a version in the
        person's time in the sentence they read; the commit says UTC.

        The whole font is the managers' (``merge``); a part, of whoever has
        the capability of its domain. Restoring the axes and sources, or the
        whole font, is refused when the glyphs would no longer match the
        font's sources and axes (409, ``{"message", "wholeFont"}``). As for a
        glyph: pending edits are committed first, the commit is made against
        the head it was computed on (by the open font's backend, after what
        waits, in its commit thread: :meth:`_commitGesture`), and every open
        editor reloads. A glyph added in the last seconds is committed
        first, then the whole font goes back to the version, without it.
        """
        name = request.match_info["name"]
        ref = request.query.get("ref")
        branch = request.query.get("branch", DEFAULT_BRANCH)
        repoPath, access = await self._project(request, name, "read")
        if not ref:
            raise web.HTTPBadRequest(text="ref is required")
        if "parts" in request.query:
            try:
                parts = fontrestore.parse_parts(request.query["parts"])
            except fontrestore.UnknownPart as error:
                raise web.HTTPBadRequest(text=str(error))
        else:
            parts = None  # the whole font
        if self.readOnly:
            raise web.HTTPForbidden(text="read-only server")
        _refuseFollowsRemote(branch)
        if access is not None:
            if parts is None and not access.can(fontrestore.WHOLE_FONT_CAPABILITY):
                raise web.HTTPForbidden(text=fontrestore.WHOLE_FONT_REFUSAL)
            for key in parts or ():
                if not access.can(fontrestore.PARTS[key].domain):
                    raise web.HTTPForbidden(text=fontrestore.part_refusal(key))
        await self._refuseBranchWrite(request, name, repoPath, branch, access)

        # Its own repository object: the open font may close meanwhile, and
        # its backend is looked for at each step (audit G2-F3).
        store = GitRepoStore.open(repoPath)
        try:
            if store.head(branch) is None:
                raise web.HTTPNotFound(text=f"No branch {branch!r}.")
            try:
                sha = store.resolve_commit(ref)
            except (KeyError, ValueError):
                raise web.HTTPNotFound(text=f"No version {ref!r} in this project.")
            label = fontrestore.ref_label(store, sha)  # the commit: UTC
            # The sentence the person reads: in their time.
            said = fontrestore.ref_label(
                store, sha, fontrestore.parse_tz_offset(request.query.get("tzOffset"))
            )
            for attempt in range(3):
                backend = await self._openBackend(repoPath, branch)
                if backend is not None:
                    # Pending edits first, so nothing is lost: in the
                    # backend's commit thread (audit G2-4).
                    await backend.commit_in_background()
                head = store.head(branch)
                changes, headTree, oldTree = fontrestore.restore_changes(
                    store, head, sha, parts
                )
                # "U+0061 stays with a.": no code point gets two glyphs.
                kept = ""
                if parts is not None and "glyphInfo" in parts:
                    kept = fontrestore.kept_sentence(
                        fontrestore.code_points_kept(headTree, oldTree)
                    )
                if not changes:
                    return web.json_response(
                        {
                            "branch": branch,
                            "head": head,
                            "restored": sha,
                            "parts": parts,
                            "changed": False,
                            "result": " ".join(
                                filter(
                                    None,
                                    [fontrestore.result_sentence(parts, said, False), kept],
                                )
                            ),
                        }
                    )
                if parts is None or fontrestore.GUARDED_PARTS & set(parts):
                    problem = fontrestore.coherence_problem(
                        headTree, oldTree, changes, wholeFont=parts is None, parts=parts
                    )
                    if problem:
                        return web.json_response(
                            {"message": problem, "wholeFont": parts is not None},
                            status=409,
                        )
                message, summary = fontrestore.commit_message(
                    store, headTree, oldTree, parts, changes
                )
                try:
                    newHead = await self._commitGesture(
                        repoPath,
                        branch,
                        changes,
                        message=message,
                        author=_author(access, self.author),
                        expectedHead=head,
                    )
                    break
                except RefMovedError:
                    continue  # someone committed meanwhile: compute it again
            else:
                raise web.HTTPConflict(text="The branch kept moving. Try again.")
        finally:
            store.close()
        return web.json_response(
            {
                "branch": branch,
                "head": newHead,
                "restored": sha,
                "parts": parts,
                "changed": True,
                "title": message.split("\n", 1)[0],
                "summary": [c.summary for c in summary],
                "result": " ".join(
                    filter(None, [fontrestore.result_sentence(parts, said, True), kept])
                ),
            }
        )

    async def headHandler(self, request: web.Request) -> web.Response:
        """The current commit of a branch: cheap to poll."""
        repoPath, _ = await self._project(request, request.match_info["name"], "read")
        branch = request.query.get("branch", DEFAULT_BRANCH)
        store = GitRepoStore.open(repoPath)
        try:
            head = store.head(branch)
        finally:
            store.close()
        if head is None:
            raise web.HTTPNotFound()
        return web.json_response({"branch": branch, "head": head})

    # --- branches -------------------------------------------------------------

    async def _defaultBranch(self, request: web.Request, name: str) -> str:
        """The project's default branch (hive-api knows it; here the
        development file's ``defaultBranch``, else "main")."""
        if self.directory is not None:
            return self.directory.defaultBranch(name) or DEFAULT_BRANCH
        return DEFAULT_BRANCH

    def _aheadBehind(self, store: GitRepoStore, head: str, base: str):
        """``store.ahead_behind``, cached by pair of commits (the answer for
        two given commits never changes). Read from the event loop and from
        the merge preview's thread: a :class:`SizedCache`, behind its lock."""
        # Made with the manager; made here too for a manager built without
        # __init__ (setdefault is atomic: two threads get the same cache).
        cache = self.__dict__.get("_aheadBehindCache")
        if cache is None:
            cache = self.__dict__.setdefault(
                "_aheadBehindCache", SizedCache(AHEAD_BEHIND_BYTES, AHEAD_BEHIND_ENTRIES)
            )
        key = (head, base)
        value = cache.get(key)
        if value is None:
            value = store.ahead_behind(head, base)
            cache[key] = value
        return value

    def _branchJSON(
        self, store: GitRepoStore, branch: str, default: str, info: dict
    ) -> dict:
        head = store.head(branch)
        commit = store.commit_info(head)
        defaultHead = store.head(default)
        if branch == default or defaultHead is None:
            ahead, behind = 0, 0
        else:
            ahead, behind = self._aheadBehind(store, head, defaultHead)
        meta = info.get(branch) or {}
        return {
            "name": branch,
            "head": head,
            "isDefault": branch == default,
            # The latest change: when, by whom, what.
            "time": commit.time,
            "author": commit.author,
            "message": commit.message.split("\n", 1)[0],
            # Compared with the default branch.
            "ahead": ahead,
            "behind": behind,
            "merged": branch != default and ahead == 0,
            "createdBy": meta.get("createdBy"),
            "createdByName": meta.get("createdByName"),
            "created": meta.get("created"),
            "from": meta.get("from"),
            # Someone has it open in the editor (on this server).
            "open": any(
                key == self._handlerKey(store.path, branch)
                for key in [*self.fontHandlers, *self._closingFonts]
            ),
        }

    def _branchAccessJSON(
        self, access: Access | None, branch: str, default: str, meta, names: dict
    ) -> dict:
        """Who may write a branch, for the pages: its list (None: everyone
        who can edit), whether the requester may write it and why not, and
        whether they may change the list (fontra_hive.branchaccess)."""
        meta = meta if isinstance(meta, dict) else None
        isDefault = isDefaultBranch(branch, default)
        if self.readOnly or follows_remote(branch):
            cannot = "read-only server" if self.readOnly else FOLLOWS_REMOTE
        elif access is not None and not access.can("edit"):
            cannot = f"{access.role} cannot edit"
        else:
            cannot = branchRefusal(access, branch, default, meta)
        return {
            "writers": None if isDefault else writersJSON(meta, names),
            "canEdit": cannot is None,
            "cannotEdit": cannot,
            "canChangeWriters": not isDefault
            and not self.readOnly
            and not follows_remote(branch)
            and mayChangeWriters(access, meta),
        }

    async def _memberNames(self, name: str) -> dict[str, str]:
        """username -> display name of the people on the project."""
        return {
            m["username"]: m.get("name") or m["username"]
            for m in await self.projectMembers(name)
            if m.get("username")
        }

    async def branchWritersHandler(self, request: web.Request) -> web.Response:
        """Who may write a branch (``branch``): ``GET`` says it; ``PUT``
        with ``{"writers": [usernames]}`` keeps it to them (its maker
        always), ``{"writers": null}`` opens it again to everyone who can
        edit. Its maker, managers and admins; never the default branch,
        which has its own setting in the project's settings. The people
        chosen must be on the project and able to edit."""
        name = request.match_info["name"]
        branch = request.query.get("branch") or ""
        repoPath, access = await self._project(request, name, "read")
        default = await self._defaultBranch(request, name)
        members = None
        store = GitRepoStore.open(repoPath)
        try:
            if branch not in store.branches():
                raise web.HTTPNotFound(text=f"No branch {branch!r}.")
            # Read for the checks (its maker) and the answer; the list is
            # written below on the information as it is then.
            meta = store.branch_info().get(branch)
            meta = dict(meta) if isinstance(meta, dict) else {}
            if request.method == "PUT":
                if self.readOnly:
                    raise web.HTTPForbidden(text="read-only server")
                _refuseFollowsRemote(branch)
                if isDefaultBranch(branch, default):
                    raise web.HTTPConflict(
                        text=f"{default} has its own setting, in the project's settings."
                    )
                if not mayChangeWriters(access, meta):
                    raise web.HTTPForbidden(
                        text="Only whoever made a branch, managers and admins "
                        "choose who can edit it."
                    )
                try:
                    body = await request.json()
                except Exception:
                    raise web.HTTPBadRequest(text="Not JSON.")
                listed = body.get("writers") if isinstance(body, dict) else None
                if listed is not None and not (
                    isinstance(listed, list) and all(isinstance(u, str) for u in listed)
                ):
                    raise web.HTTPBadRequest(
                        text="writers: a list of usernames, or null."
                    )
                # The project's people (hive-api, over the network) before
                # the branch's information is read for writing: the list is
                # then written as a change of its own key only, inside the
                # compare-and-swap (audit R2D-4).
                members = await self.projectMembers(name)
                writers = (
                    None
                    if listed is None
                    else self._writersOf(members, listed, meta, access)
                )

                # The accounts behind the names (audit R2D-8): the people
                # chosen now are those of the project now.
                accounts = {m["username"]: m.get("uid") for m in members if m.get("uid")}

                def mutate(info):
                    # Only the list: a partial merge finished meanwhile keeps
                    # its partialMerges, a merge its mergedInto.
                    info = dict(info or {})
                    if writers is None:
                        info.pop(WRITERS, None)
                    else:
                        info[WRITERS] = writers
                    return withUids(info, accounts, chosen=writers or ())

                meta = store.update_branch_info(
                    branch,
                    mutate,
                    author=_author(access, self.author),
                    message=f"Who can edit branch {branch}",
                )
                meta = dict(meta) if isinstance(meta, dict) else {}
            if members is None:
                members = await self.projectMembers(name)
            names = {m["username"]: m.get("name") or m["username"] for m in members}
            data = self._branchAccessJSON(access, branch, default, meta, names)
        finally:
            store.close()
        return web.json_response(
            dict(
                data,
                branch=branch,
                createdBy=meta.get("createdBy"),
                createdByName=meta.get("createdByName"),
                you=access.user.username if access is not None else None,
                # Who could be on the list: the designers (managers and
                # admins always write the branch).
                people=[
                    {"username": m["username"], "name": m.get("name") or m["username"]}
                    for m in members
                    if m.get("role") == "designer"
                ],
            )
        )

    @staticmethod
    def _writersOf(
        members: list[dict], listed: list[str], meta: dict, access: Access | None
    ) -> list[str]:
        """The list to keep, among the project's people (``members``): its
        maker first, then each person once; 422 for someone who is not on
        the project or cannot edit there."""
        people = {m["username"]: m for m in members}
        creator = meta.get("createdBy")
        result = [creator] if isinstance(creator, str) and creator else []
        for username in listed:
            username = username.strip()
            if not username or username in result:
                continue
            member = people.get(username)
            if access is not None:  # with accounts: people of the project only
                if member is None:
                    raise web.HTTPUnprocessableEntity(
                        text=f"{username} is not on this project."
                    )
                if role_rank(member.get("role")) < role_rank("designer"):
                    raise web.HTTPUnprocessableEntity(
                        text=f"{username} cannot edit this project: a designer, at least."
                    )
            result.append(username)
        if not result and access is not None:
            result = [access.user.username]
        return result

    def _archivedJSON(self, store: GitRepoStore, archived, defaultHead) -> dict:
        ahead = (
            self._aheadBehind(store, archived.sha, defaultHead)[0]
            if defaultHead is not None
            else 0
        )
        info = archived.info
        return {
            "tag": archived.tag,
            "name": archived.branch,
            "head": archived.sha,
            "deleted": archived.time,
            "deletedBy": archived.deletedBy,
            "deletedByUsername": archived.deletedByUsername,
            "createdBy": info.get("createdBy"),
            "createdByName": info.get("createdByName"),
            # Changes of the branch still not in the default branch.
            "ahead": ahead,
        }

    async def branchesHandler(self, request: web.Request) -> web.Response:
        """The branches of a project, the default one first, then the most
        recently changed; each compared with the default branch. Also what
        the requester may do with them."""
        name = request.match_info["name"]
        repoPath, access = await self._project(request, name, "read")
        default = await self._defaultBranch(request, name)
        store = GitRepoStore.open(repoPath)
        try:
            info = store.branch_info()
            names = (
                await self._memberNames(name)
                if any(isinstance(i, dict) and WRITERS in i for i in info.values())
                else {}
            )
            branches = [
                dict(
                    self._branchJSON(store, b, default, info),
                    **self._branchAccessJSON(access, b, default, info.get(b), names),
                )
                for b in store.branches()
            ]
            defaultHead = store.head(default)
            archived = [
                self._archivedJSON(store, a, defaultHead)
                for a in store.archived_branches()
            ]
        finally:
            store.close()
        # A branch merged in part into the default branch: what it has left
        # (units, not commits), in the history's executor.
        partly = [
            b["name"]
            for b in branches
            if not b["isDefault"] and _partlyMergedInto(info.get(b["name"]), default)
        ]
        left = {}
        if partly:
            left = await self.historyWork.run(
                _person(access),
                ("units-left", str(repoPath), default, tuple(partly)),
                self._unitsLeftOf,
                repoPath,
                partly,
                default,
                heavy=True,
            )
        for b in branches:
            b["partlyMerged"] = b["name"] in left
            b["left"] = left.get(b["name"])
            if b["name"] in left and left[b["name"]] == 0:
                b["merged"] = True
        branches.sort(key=lambda b: (not b["isDefault"], -b["time"], b["name"]))
        can = (lambda cap: access.can(cap)) if access is not None else (lambda _: True)
        return web.json_response(
            {
                "default": default,
                "branches": branches,
                # Deleted before being merged, newest first: can be restored.
                "archived": archived,
                "you": access.user.username if access is not None else None,
                "can": {
                    "create": can("branch") and not self.readOnly,
                    # Delete any branch (else only those one made), merge.
                    "delete": can("merge") and not self.readOnly,
                    "merge": can("merge") and not self.readOnly,
                    # Import a font into a new branch (Hive's server).
                    "import": await self._mayImport(request, access),
                },
            }
        )

    def _unitsLeftOf(self, repoPath, branches: list[str], default: str) -> dict[str, int]:
        store = GitRepoStore.open(repoPath)
        try:
            return {b: self._unitsLeft(store, b, default) for b in branches}
        finally:
            store.close()

    async def createBranchHandler(self, request: web.Request) -> web.Response:
        """A new branch ``name``, starting at ``from`` (a branch, a snapshot
        tag or a commit; the default branch if not given). Pending edits of
        the branch it starts from are committed first: the new branch starts
        from what people see."""
        name = request.match_info["name"]
        branch = (request.query.get("name") or "").strip()
        repoPath, access = await self._project(request, name, "branch")
        if self.readOnly:
            raise web.HTTPForbidden(text="read-only server")
        default = await self._defaultBranch(request, name)
        fromRef = (request.query.get("from") or "").strip() or default

        store = GitRepoStore.open(repoPath)
        try:
            if branch in store.branches():
                raise web.HTTPConflict(text=f"There is already a branch {branch!r}.")
            error = store.branch_name_error(branch)
            if error:
                raise web.HTTPBadRequest(text=error)
            backend = await self._openBackend(repoPath, fromRef)
            if backend is not None:
                # From what people see: committed in the backend's commit
                # thread, never on the event loop (audit G2-F4).
                await backend.commit_in_background()
            try:
                sha = store.resolve_commit(fromRef)
            except (KeyError, ValueError):
                raise web.HTTPNotFound(
                    text=f"Nothing called {fromRef!r} to start from."
                )
            try:
                store.create_branch(branch, sha)
            except ValueError as error:
                raise web.HTTPConflict(text=str(error))
            user = access.user if access is not None else None
            info = {
                "createdBy": user.username if user else None,
                "createdByName": user.name if user else None,
                "created": int(time.time()),
                "from": fromRef,
                "base": sha,
            }
            if user is not None and user.uid:
                # The maker's account, beside the username (audit R2D-8).
                info[UIDS] = {user.username: user.uid}
            store.set_branch_info(branch, info, author=_author(access, self.author))
            data = self._branchJSON(store, branch, default, store.branch_info())
        finally:
            store.close()
        return web.json_response({"branch": data})

    async def _mayImport(self, request: web.Request, access: Access | None) -> bool:
        """May import a font (into a new branch, from the Branches menu):
        only where there is an import route (Hive's server)."""
        return False

    def importIntoNewBranch(
        self,
        repoPath: pathlib.Path,
        access: Access | None,
        default: str,
        branch: str,
        font: pathlib.Path,
        *,
        filename: str,
    ) -> dict:
        """An imported font (``font``, the ``.fontra`` package made of the
        upload, with its Glyphs source) as a new branch ``branch``, started
        at the head of the default branch: its commit replaces the whole
        package there (the font and the Glyphs source), as an import into
        the project would. The default branch does not change; a merge
        brings what one wants of it (*Font settings only*, *Kerning only*,
        some glyphs). The way back from production: the ``.glyphs`` that the
        engineers changed comes back as a branch. Raises 409 for a branch
        that exists, 400 for a name git refuses.

        Blocking, with a repository object of its own: run in a thread (the
        commit of a large font, its Glyphs source up to 200 MB, reads and
        compresses every file). The pending edits of the default branch are
        committed first, in the backend's commit thread, by the caller
        (:meth:`flushBranch`)."""
        branch = (branch or "").strip()
        _refuseFollowsRemote(branch)
        store = GitRepoStore.open(repoPath)
        try:
            if branch in store.branches():
                raise web.HTTPConflict(text=f"There is already a branch {branch!r}.")
            error = store.branch_name_error(branch)
            if error:
                raise web.HTTPBadRequest(text=error)
            sha = store.head(default)
            if sha is None:
                raise web.HTTPNotFound(text="This project has no font yet: import it first.")
            try:
                store.create_branch(branch, sha)
            except ValueError as error:
                raise web.HTTPConflict(text=str(error))
            author = _author(access, self.author)
            try:
                head = store.import_directory(
                    font, branch=branch, message=one_line(f"Import {filename}"), author=author
                )
            except Exception:
                store.delete_branch(branch, default)
                raise
            user = access.user if access is not None else None
            info = {
                "createdBy": user.username if user else None,
                "createdByName": user.name if user else None,
                "created": int(time.time()),
                "from": default,
                "base": sha,
                "imported": filename,
            }
            if user is not None and user.uid:
                info[UIDS] = {user.username: user.uid}
            store.set_branch_info(branch, info, author=author)
            data = self._branchJSON(store, branch, default, store.branch_info())
        finally:
            store.close()
        return {"head": head, "created": False, "branch": data}

    async def flushBranch(self, repoPath: pathlib.Path, branch: str):
        """The backend of ``branch`` if it is open in an editor, its pending
        edits committed now, in its commit thread (never on the event loop:
        audit G2-F4); None when it is not open."""
        backend = await self._openBackend(repoPath, branch)
        if backend is not None:
            await backend.commit_in_background()
        return backend

    async def deleteBranchHandler(self, request: web.Request) -> web.Response:
        """Delete a branch (``branch``): managers and admins, or whoever made
        it. Never the default branch, nor a branch open in the editor. A
        branch whose head is not in the default branch's history is kept as
        an ``archive/<name>`` tag, so nothing is lost: one merged in part is
        always kept, even with nothing left (a partial merge has one parent,
        audit R2D-3), and so are its commits, their authors and dates."""
        name = request.match_info["name"]
        branch = request.query.get("branch") or ""
        repoPath, access = await self._project(request, name, "branch")
        if self.readOnly:
            raise web.HTTPForbidden(text="read-only server")
        _refuseFollowsRemote(branch)
        default = await self._defaultBranch(request, name)
        if branch == default:
            raise web.HTTPConflict(text="The default branch cannot be deleted.")
        # One that is closing commits what waits in it first (audit G2-V2).
        await self._closingEnded(self._handlerKey(repoPath, branch))
        if self._handlerKey(repoPath, branch) in self.fontHandlers:
            raise web.HTTPConflict(
                text=f"Someone has {branch} open: it can be deleted once it is closed."
            )
        store = GitRepoStore.open(repoPath)
        try:
            # Only a listed branch: the name goes into a reference path.
            if branch not in store.branches():
                raise web.HTTPNotFound(text=f"No branch {branch!r}.")
            head = store.head(branch)
            meta = store.branch_info().get(branch) or {}
            if access is not None and not access.can("merge"):
                # Its maker, the same account (audit R2D-8).
                if not isMaker(access, meta):
                    raise web.HTTPForbidden(
                        text="Only managers, admins and whoever made a branch can delete it."
                    )
            defaultHead = store.head(default)
            # Its head in the default branch's history: nothing to keep.
            contained = (
                defaultHead is not None
                and self._aheadBehind(store, head, defaultHead)[0] == 0
            )
            merged = contained
            # Merged in part: what is left, in units (nothing left: merged).
            left = None
            if not merged and defaultHead is not None and _partlyMergedInto(meta, default):
                left = await self.historyWork.run(
                    _person(access),
                    None,
                    self._unitsLeftOf,
                    repoPath,
                    [branch],
                    default,
                    heavy=True,
                )
                left = left[branch]
                merged = left == 0
            archived = None
            if not contained:
                # Merged in part, even wholly: a partial merge is a commit
                # with one parent, so no reference would reach the branch's
                # commits any more (lost to the next gc, absent from the
                # backups). The archive keeps them.
                archived = store.archive_branch(
                    branch,
                    tagger=_author(access, self.author),
                    deleted_by=access.user.username if access is not None else None,
                    # And the account (RV-R2D-4): a successor to the
                    # username is not whoever deleted it.
                    deleted_by_uid=(
                        getattr(access.user, "uid", None) or None if access is not None else None
                    ),
                )
            store.delete_branch(branch, default)
            store.set_branch_info(branch, None, author=_author(access, self.author))
        finally:
            store.close()
        return web.json_response(
            {
                "deleted": branch,
                "head": head,
                "merged": merged,
                "archived": archived,
                "left": left,
            }
        )

    # --- merging ------------------------------------------------------------------

    def _cache(self, name: str, maxBytes: int, maxEntries: int) -> "SizedCache":
        """A cache made on first use (also for a manager built without
        __init__; setdefault is atomic: two threads get the same one)."""
        cache = self.__dict__.get(name)
        if cache is None:
            cache = self.__dict__.setdefault(name, SizedCache(maxBytes, maxEntries))
        return cache

    def _mergeState(
        self,
        store: GitRepoStore,
        source: str,
        target: str,
        resolutions: dict | None = None,
        *,
        units=None,
        prefer=None,
        prepared=None,
    ):
        """What merging ``source`` into ``target`` would do: the JSON the
        preview answers, and the merge itself (None: nothing to merge).
        ``units``: only these units of the branch (a partial merge; None:
        everything). A unit an earlier partial merge took has the version
        taken for its base (partialmerge, merge.UnitMerge). The merge
        carries ``unitMerge`` and ``partialMerges`` (those that count)."""
        if source == target:
            raise web.HTTPBadRequest(text="A branch cannot be merged into itself.")
        branches = store.branches()
        for branch in (source, target):
            if branch not in branches:
                raise web.HTTPNotFound(text=f"No branch {branch!r}.")
        theirs, ours = store.head(source), store.head(target)
        base = store.merge_base(ours, theirs)
        ahead, behind = self._aheadBehind(store, theirs, ours)
        state = {
            "from": source,
            "into": target,
            "fromHead": theirs,
            "intoHead": ours,
            "base": base,
            # Commits of the branch merged that the other one lacks, and
            # the other way round.
            "ahead": ahead,
            "behind": behind,
            "upToDate": ahead == 0,
            "fastForward": ahead > 0 and behind == 0,
            "partialMerges": [],
        }
        if ahead == 0:
            state.update(changes={"from": [], "into": [], "files": []}, merged=[])
            state["conflicts"] = []
            return state, None
        if prepared is not None:  # (UnitMerge, partial merges), made already
            um, kept = prepared
        else:
            um, kept = partialmerge.unit_merge(store, source, target, theirs, ours, base)
        # A partial merge that counts makes the next merge one of units.
        if kept:
            state["fastForward"] = False
        state["partialMerges"] = [
            {k: r.get(k) for k in ("commit", "from", "into", "head", "at", "by")}
            for r in kept
        ]
        result = um.merge(units=units, resolutions=resolutions, prefer=prefer)
        result.unitMerge = um
        result.partialMerges = kept

        def glyphs(paths):
            return [
                fileNameToString(p[len("glyphs/") : -len(".json")])
                for p in paths
                if p.startswith("glyphs/") and p.endswith(".json")
            ]

        def files(paths):
            return [p for p in paths if not p.startswith("glyphs/")]

        state["changes"] = {
            "from": glyphs(result.theirs_only),
            "into": glyphs(result.ours_only),
            "files": files(result.theirs_only),
        }
        state["merged"] = glyphs(result.merged) + files(result.merged)
        state["conflicts"] = [c.to_json() for c in result.conflicts]
        return state, result

    def _catalogJSON(self, store: GitRepoStore, state: dict, result) -> bytes:
        """The catalog of what the branch would bring, unit by unit
        (partialmerge.build_catalog), as JSON: kept per pair of heads and
        partial merges that count."""
        return self._catalog(store, state, result)[0]

    def _catalog(self, store: GitRepoStore, state: dict, result) -> tuple[bytes, int]:
        """``(catalog as JSON, how many units)``."""
        cache = self._cache("_catalogCache", CATALOG_BYTES, CATALOG_ENTRIES)
        key = (
            str(store.path),
            state["fromHead"],
            state["intoHead"],
            partialmerge.records_key(result.partialMerges),
        )
        found = cache.get(key)
        if found is None:
            catalog = partialmerge.build_catalog(
                store, result.unitMerge, state["fromHead"], state["intoHead"]
            )
            data = json.dumps(catalog, ensure_ascii=False, separators=(",", ":")).encode(
                "utf-8"
            )
            found = (data, len(catalog["units"]))
            cache[key] = found
        return found

    def _unitsLeft(self, store: GitRepoStore, source: str, target: str) -> int:
        """How many units ``source`` would still bring to ``target`` (what a
        partly merged branch has left), kept per pair of heads."""
        theirs, ours = store.head(source), store.head(target)
        if theirs is None or ours is None:
            return 0
        base = store.merge_base(ours, theirs)
        kept = partialmerge.applicable(
            store,
            partialmerge.records(store, source, target),
            {source: theirs, target: ours},
            base,
        )
        key = (str(store.path), theirs, ours, partialmerge.records_key(kept))
        cache = self._cache("_unitsLeftCache", 1024 * 1024, 4096)
        left = cache.get(key)
        if left is None:
            catalog = self._cache("_catalogCache", CATALOG_BYTES, CATALOG_ENTRIES).get(key)
            if catalog is not None:
                left = catalog[1]
            elif self._aheadBehind(store, theirs, ours)[0] == 0:
                left = 0
            else:
                um, _ = partialmerge.unit_merge(store, source, target, theirs, ours, base)
                left = len(um.changed())
            cache[key] = left
        return left

    async def mergePreviewHandler(self, request: web.Request) -> web.Response:
        """What merging ``from`` into ``into`` (the default branch if not
        given) would do: the glyphs changed on each side, those merged
        automatically (changed on both sides, in different sources), the
        conflicts; and whether the requester may do it.

        ``catalog``: each unit the branch would bring, with what the
        browser needs to apply a selection's rules (mergeselect.js), unless
        ``units=0``; ``left``: how many; ``partialMerges``: the partial
        merges between the two branches that count. Compressed."""
        name = request.match_info["name"]
        repoPath, access = await self._project(request, name, "read")
        default = await self._defaultBranch(request, name)
        source = request.query.get("from") or ""
        target = request.query.get("into") or default
        withCatalog = request.query.get("units") != "0"
        # A merge preset (R2d, session 3): its selection, ready for the
        # browser to resolve (mergepresets.prepare), with what this
        # project cannot apply.
        presetId = request.query.get("preset")
        preset = None
        if presetId:
            # A preset is read by whoever can merge (merge-presets' guard),
            # before it is read (audit R2D-5); the preview without one
            # stays open to readers.
            if access is not None and not (access.can("merge") or access.can("edit")):
                raise web.HTTPForbidden(text=f"{access.role} cannot merge: no merge presets.")
            preset = await self._mergePreset(request, name, presetId)
            if preset is None:
                raise web.HTTPNotFound(text="No such preset for this project.")

        def work():
            store = GitRepoStore.open(repoPath)
            try:
                state, result = self._mergeState(store, source, target)
                changes, domains = self._mergeDomains(store, state, result, default)
                broughtBack = self._broughtBack(store, state, result, default, domains)
                catalog = None
                if result is not None and withCatalog:
                    catalog = self._catalog(store, state, result)
                prepared = None
                if preset is not None:
                    customs = self._customsAt(store, store.head(target), store.head(source))
                    prepared = mergepresets.prepare(
                        preset,
                        projectGlyphSets=mergepresets.glyph_set_names(*customs),
                        statusDefinitions=mergepresets.status_definitions(*customs),
                    )
                    # What the target's font (else the branch's) says of
                    # each glyph set to read: its address and options.
                    infos = mergepresets.glyph_set_infos(*customs)
                    prepared["glyphSets"] = {
                        name: infos[name]
                        for name in prepared["glyphSetsToRead"]
                        if name in infos
                    }
            finally:
                store.close()
            return state, changes, domains, broughtBack, catalog, prepared

        try:
            state, changes, domains, broughtBack, catalog, prepared = await self.historyWork.run(
                _person(access),
                (
                    "merge-preview",
                    str(repoPath),
                    source,
                    target,
                    default,
                    withCatalog,
                    presetId or None,
                    preset.get("version") if preset is not None else None,
                ),
                work,
                timeout=MERGE_SECONDS,
                heavy=True,
            )
        except TooLong:
            raise web.HTTPServiceUnavailable(text=PREVIEW_TOO_LONG)
        state = dict(state)
        if prepared is not None:
            state["preset"] = dict(
                mergepresets.summary(preset),
                selection=prepared["selection"],
                inapplicable=prepared["inapplicable"],
                glyphSetsToRead=prepared["glyphSetsToRead"],
                glyphSets=prepared["glyphSets"],
            )
        capability = "merge" if target == default else "edit"
        state["default"] = default
        # What the merge changes beyond the glyph, each change with its
        # domain; and the domains the person may not write.
        state["beyondTheGlyph"] = [
            dict(c.to_json(detail=False), domainLabel=DOMAIN_LABELS[c.domain])
            for c in changes
        ]
        closed = [d for d in domains if access is not None and not access.can(d)]
        state["closedDomains"] = closed
        # A copy of the default branch is not a merge: what the branch took
        # from an earlier state of it comes back (the re-check's RV-3).
        state["broughtBack"] = [
            {"domain": d, "domainLabel": DOMAIN_LABELS[d], "text": brought_back(d, source, target)}
            for d in broughtBack
        ]
        allowed = access is None or access.can(capability)
        kept = None  # another branch this person may not write
        if allowed and target != default:
            try:
                await self._refuseBranchWrite(request, name, repoPath, target, access)
            except web.HTTPForbidden as error:
                kept = error.text
        state["canMerge"] = not self.readOnly and allowed and not closed and not kept
        # Why not, said before the person clicks (None: they can, or the
        # server is read-only).
        state["cannotMerge"] = None
        if not allowed and target == default:
            state["cannotMerge"] = f"Only managers and admins can merge into {target}."
        elif not allowed:
            state["cannotMerge"] = f"{access.role} cannot edit"
        elif kept:
            state["cannotMerge"] = kept
        elif closed:
            state["cannotMerge"] = refusal(closed[0])
        state["partlyMerged"] = bool(state.get("partialMerges"))
        if catalog is None:
            if withCatalog:
                state["left"] = 0
            body = json.dumps(state).encode("utf-8")
        else:
            # The catalog is JSON already (kept so): put in as it is.
            data, state["left"] = catalog
            body = json.dumps(state).encode("utf-8")[:-1] + b',"catalog":' + data + b"}"
        response = web.Response(body=body, content_type="application/json")
        response.enable_compression()
        return response

    def _mergeDomains(self, store: GitRepoStore, state: dict, result, default: str):
        """What a merge changes beyond the glyph in the branch merged into,
        and the write domains it touches (fontdiff.domains_written; what
        the default branch already holds may come along to a branch that
        never changed that domain itself)."""
        if result is None:
            return [], []
        before = self._fontFilesAt(store, state["intoHead"])
        after = {
            path: result.changes[path] if path in result.changes else before[path]
            for path in before
        }
        defaultHead = store.head(default)
        reference = self._fontFilesAt(store, defaultHead) if defaultHead else None
        origins = fontdiff.default_branch_origins(store, state["intoHead"], defaultHead)
        ours = store.folder_files(state["intoHead"], GLYPHS_SOURCE)
        sourceAfter = self._glyphsSourceAfter(ours, result)
        # font-data.json as it goes into the .glyphs (audit G3R-4).
        templates = {
            "before": fontdiff.store_template(store, ours),
            "after": self._templateAfter(store, sourceAfter, result),
            "reference": lambda: fontdiff.template_of_files(
                fontdiff.template_files(store.folder_files(defaultHead, GLYPHS_SOURCE) if defaultHead else {}),
                store.read_blob,
            ),
        }
        changes, domains = fontdiff.domains_written(before, after, reference, origins, templates)
        return self._withGlyphsSource(
            store, state["intoHead"], defaultHead, ours, sourceAfter, changes, domains
        )

    @staticmethod
    def _glyphsSourceAfter(ours: dict, result) -> dict:
        """The Glyphs source (``{path: blob id}``) once ``result`` is
        written over ``ours``."""
        sourceAfter = dict(ours)
        for path, data in result.changes.items():
            if not path.startswith(GLYPHS_SOURCE + "/"):
                continue
            if data is None:
                sourceAfter.pop(path, None)
            else:
                sourceAfter[path] = Blob.from_string(data).id.decode("ascii")
        return sourceAfter

    @staticmethod
    def _templateAfter(store, sourceAfter: dict, result):
        """The loader of the template ``sourceAfter`` names, its files read
        from ``result`` (not written yet) or the store."""
        written = {
            Blob.from_string(data).id.decode("ascii"): data
            for path, data in result.changes.items()
            if path.startswith(GLYPHS_SOURCE + "/") and data is not None
        }
        files = fontdiff.template_files(sourceAfter)

        def read(blob):
            return written[blob] if blob in written else store.read_blob(blob)

        return lambda: fontdiff.template_of_files(files, read)

    @staticmethod
    def _withGlyphsSource(store, intoHead, defaultHead, ours, after, changes, domains):
        """A merge's changes beyond the glyph and its write domains, with
        the Glyphs source (hive/glyphs/: a font setting)."""
        if ours == after:
            return changes, domains
        default = origin = None
        if defaultHead:
            default = store.folder_files(defaultHead, GLYPHS_SOURCE)
            base = fontdiff.merge_base(store, intoHead, defaultHead)
            origin = store.folder_files(base, GLYPHS_SOURCE) if base else {}
        more, touched = fontdiff.glyphs_source_domains(ours, after, default, origin)
        changes = fontdiff.sort_changes([*changes, *more])
        domains = [d for d in WRITE_DOMAINS if d in touched or d in domains]
        return changes, domains

    def _mergeWork(self, repoPath, source, target, default, resolutions, access, choices=None):
        """For :meth:`mergeHandler`, in the history's executor (its own
        store: the font handlers' stay on the event loop). Beyond the glyph,
        on any branch, only the domains the person may write (managers and
        admins have them all): checked on the three files beyond the glyph,
        before the trees are merged, so that a refusal costs little.

        ``choices``: ``{"selection", "resolveAll", "resolveGroups"}``. With
        a selection, a partial merge (:meth:`_partialMergeWork`)."""
        choices = choices or {}
        store = GitRepoStore.open(repoPath)
        try:
            if choices.get("selection") is not None:
                return self._partialMergeWork(
                    store, source, target, default, resolutions, access, choices
                )
            prefer = None
            if choices.get("resolveAll") or choices.get("resolveGroups"):
                prefer = self._groupedResolutions(store, source, target, choices)
            if access is not None:
                _, domains = self._mergeDomainsEarly(
                    store, source, target, default, resolutions, prefer
                )
                closed = [d for d in domains if not access.can(d)]
                if closed:
                    raise web.HTTPForbidden(text=refusal(closed[0]))
            state, result = self._mergeState(
                store, source, target, resolutions, prefer=prefer
            )
            return {"state": state, "result": result}
        finally:
            store.close()

    def _groupedResolutions(self, store, source, target, choices, catalog=None):
        """``prefer(path, kind, glyph)`` for :func:`merge.merge_trees`: the
        side of the first group (``resolveGroups``: ``[{"rule", "side"}]``,
        a rule of mergeselect) the glyph is in, else ``resolveAll``."""
        everything = choices.get("resolveAll")
        groups = []
        font = None
        for group in choices.get("resolveGroups") or []:
            if catalog is None:
                theirs, ours = store.head(source), store.head(target)
                if theirs is None or ours is None:
                    break
                state = {"fromHead": theirs, "intoHead": ours}
                um, kept = partialmerge.unit_merge(
                    store, source, target, theirs, ours, store.merge_base(ours, theirs)
                )
                result = SimpleNamespace(unitMerge=um, partialMerges=kept)
                catalog = json.loads(self._catalogJSON(store, state, result))
            try:
                # The catalog indexed once for all the groups.
                font = font or mergeselect.font_of(catalog)
                names = mergeselect.resolve({"include": [group["rule"]]}, font)["glyphs"]
            except mergeselect.SelectionError as error:
                raise web.HTTPUnprocessableEntity(text=str(error))
            groups.append((set(names), group["side"]))

        def prefer(path, kind, glyph):
            for names, side in groups:
                if glyph is not None and glyph in names:
                    return side
            return everything

        return prefer

    def _partialMergeWork(self, store, source, target, default, resolutions, access, choices):
        """Merging a part of ``source`` (``choices["selection"]``, resolved
        here on the branches' heads): the units taken (with what travels
        with them), the merge of these only, the domains it writes, what
        would not hold together, the commit's message. Nothing written."""
        theirs, ours = store.head(source), store.head(target)
        if source == target:
            raise web.HTTPBadRequest(text="A branch cannot be merged into itself.")
        for branch, head in ((source, theirs), (target, ours)):
            if head is None or branch not in store.branches():
                raise web.HTTPNotFound(text=f"No branch {branch!r}.")
        if self._aheadBehind(store, theirs, ours)[0] == 0:
            raise web.HTTPConflict(
                text=f"Nothing to merge: {target} has everything {source} has."
            )
        base = store.merge_base(ours, theirs)
        um, kept = partialmerge.unit_merge(store, source, target, theirs, ours, base)
        probe = SimpleNamespace(unitMerge=um, partialMerges=kept)
        catalog = json.loads(
            self._catalogJSON(store, {"fromHead": theirs, "intoHead": ours}, probe)
        )
        selection = choices["selection"]
        inapplicable: list = []
        if choices.get("preset") is not None:
            glyphSets, statuses = self._presetFontData(store, ours, theirs)
            try:
                prepared = mergepresets.prepare(
                    choices["preset"],
                    selection=choices.get("browserSelection"),
                    glyphSets=choices.get("glyphSets"),
                    projectGlyphSets=glyphSets,
                    statusDefinitions=statuses,
                    strict=True,
                )
            except mergeselect.SelectionError as error:
                raise web.HTTPUnprocessableEntity(text=str(error))
            selection, inapplicable = prepared["selection"], prepared["inapplicable"]
        try:
            chosen = mergeselect.resolve(selection, catalog)
            needed = mergeselect.dependencies(chosen["units"], catalog)
            words = mergeselect.describe(selection)
        except mergeselect.SelectionError as error:
            raise web.HTTPUnprocessableEntity(text=str(error))
        units = [tuple(u) for u in chosen["units"]] + [tuple(u) for u in needed["added"]]
        prefer = None
        if choices.get("resolveAll") or choices.get("resolveGroups"):
            prefer = self._groupedResolutions(store, source, target, choices, catalog)
        state, result = self._mergeState(
            store,
            source,
            target,
            resolutions,
            units=set(units),
            prefer=prefer,
            prepared=(um, kept),
        )
        plan = {
            "state": state,
            "result": result,
            "selection": selection,
            "units": units,
            "chosen": chosen,
            "dependencies": needed,
            "selectionWords": words,
            "inapplicable": inapplicable,
            "counts": mergeselect.counts(units, catalog),
            "left": len(catalog["units"]),
            "closed": [],
            "blocking": None,
        }
        if result is None or result.conflicts or not units:
            return plan
        changes, domains = self._mergeDomains(store, state, result, default)
        plan["beyondTheGlyph"] = changes
        if access is not None:
            plan["closed"] = [d for d in domains if not access.can(d)]
        plan["blocking"] = partialmerge.blocking(um, result.changes, target, ours, theirs)
        before = {p: um.read_path(um.ours, p) for p in fontdiff.FONT_FILES}
        after = {
            p: result.changes[p] if p in result.changes else before[p]
            for p in fontdiff.FONT_FILES
        }
        changedGlyphs = [
            one_line(fileNameToString(p[len("glyphs/") : -len(".json")]))
            for p in sorted(result.changes)
            if p.startswith("glyphs/") and p.endswith(".json")
        ]
        plan["changedGlyphs"] = changedGlyphs
        oursSource = store.folder_files(ours, GLYPHS_SOURCE)
        plan["message"], _ = partialmerge.commit_message(
            source=source,
            target=target,
            theirs=theirs,
            base=base,
            selection=selection,
            units=units,
            before=before,
            after=after,
            changedGlyphs=changedGlyphs,
            resolved=result.resolved,
            templates=(
                fontdiff.store_template(store, oursSource),
                self._templateAfter(store, self._glyphsSourceAfter(oursSource, result), result),
            ),
        )
        paths: dict[str, list] = {}
        for unit in units:
            paths.setdefault(partialmerge.unit_path(unit), []).append(unit)
        plan["paths"] = paths
        return plan

    def _mergeDomainsEarly(self, store, source, target, default, resolutions, prefer=None):
        """:meth:`_mergeDomains` without merging the whole trees: each path
        merges on its own (merge.merge_trees), so the files beyond the glyph
        merged alone give the same result for them (with the base of the
        units earlier partial merges took)."""
        if source == target:
            return [], []
        theirs, ours = store.head(source), store.head(target)
        if theirs is None or ours is None:
            return [], []  # _mergeState answers 404
        base = fontdiff.merge_base(store, ours, theirs)  # kept: the origins ask too

        def files(sha):
            found = {}
            for path in fontdiff.BEYOND_THE_GLYPH_FILES:
                blob = store.file_sha(sha, path)
                if blob is not None:
                    found[path] = blob
            return found

        kept = partialmerge.applicable(
            store,
            partialmerge.records(store, source, target),
            {source: theirs, target: ours},
            base,
        )
        values = {
            path: v
            for path, v in partialmerge.base_values(store, kept).items()
            if path in fontdiff.BEYOND_THE_GLYPH_FILES
        }
        result = merging.UnitMerge(
            files(base) if base else {}, files(ours), files(theirs), store.read_blob, values
        ).merge(resolutions=resolutions, prefer=prefer)
        changes, domains = self._mergeDomains(store, {"intoHead": ours}, result, default)
        # The Glyphs source, merged file by file.
        oursSource = store.folder_files(ours, GLYPHS_SOURCE)
        after = fontdiff.glyphs_source_after(
            store.folder_files(base, GLYPHS_SOURCE) if base else {},
            oursSource,
            store.folder_files(theirs, GLYPHS_SOURCE),
        )
        return self._withGlyphsSource(
            store, ours, store.head(default), oursSource, after, changes, domains
        )

    @staticmethod
    def _broughtBack(store: GitRepoStore, state: dict, result, default: str, domains):
        """Into the default branch: the domains the merge changes whose state
        on the branch merged is an earlier state of the default branch (not
        its current one). A recipe that copies the default branch does not
        move the merge base: when the default branch then changes back, the
        merge brings the copied state back. Said in the preview."""
        if result is None or state["into"] != default or not domains:
            return []
        older = fontdiff.default_branch_states(
            store, state["intoHead"], state["base"], include_head=False
        )
        held = fontdiff.domains_held(
            fontdiff.files_at(store, state["fromHead"]), older, set(domains)
        )
        return [d for d in WRITE_DOMAINS if d in held]

    # --- merge presets (R2d, session 3) --------------------------------------------

    async def projectMergePresets(self, request: web.Request, name: str) -> list[dict]:
        """The presets of a project and of its organization (hive-api's,
        in :class:`fontra_hive.hivemanager.HiveProjectManager`; here, the
        development file's), each with its files (and their texts)."""
        if self.directory is None:
            return []
        return mergepresets.dev_presets(self.directory.data, name)

    async def projectMergePreset(
        self, request: web.Request, name: str, presetId: str, version: int | None
    ) -> dict | None:
        """One of :meth:`projectMergePresets`, with its files' texts (None:
        not this project's, nor its organization's). Raises
        :class:`fontra_hive.mergepresets.PresetChanged` when ``version`` is
        not its version any more."""
        for preset in await self.projectMergePresets(request, name):
            if preset["id"] == presetId:
                if version is not None and version != preset.get("version"):
                    raise mergepresets.PresetChanged()
                return preset
        return None

    async def _mergePreset(
        self, request: web.Request, name: str, presetId: str, version: int | None = None
    ) -> dict | None:
        """A preset built into Hive, or one of the project's or of its
        organization's."""
        if mergepresets.is_builtin(presetId):
            preset = mergepresets.builtin(presetId)
            if preset is not None and version is not None and version != preset["version"]:
                raise mergepresets.PresetChanged()
            return preset
        try:
            return await self.projectMergePreset(request, name, presetId, version)
        except HiveApiUnavailable as error:
            logger.warning("hive-api unavailable: %s", error)
            raise web.HTTPServiceUnavailable(text="The accounts service does not answer.")

    async def _presetForMerge(self, request: web.Request, name: str, ref) -> dict:
        """``{"id", "version"}`` of a merge's body: the preset at the version
        its preview showed, or 409."""
        if not isinstance(ref, dict) or not isinstance(ref.get("id"), str):
            raise web.HTTPUnprocessableEntity(text='preset: {"id": ..., "version": ...}.')
        version = ref.get("version")
        if not isinstance(version, int) or isinstance(version, bool):
            raise web.HTTPUnprocessableEntity(text="Which version of the preset? Look again.")
        try:
            preset = await self._mergePreset(request, name, ref["id"], version)
        except mergepresets.PresetChanged:
            raise web.HTTPConflict(text=PRESET_CHANGED)
        if preset is None:
            raise web.HTTPConflict(text="This preset is gone since the preview: look again.")
        return preset

    @staticmethod
    def _presetFontData(store: GitRepoStore, *heads) -> tuple[set[str], list[dict]]:
        """The project glyph sets and the status definitions of the fonts at
        these commits (the branches of a merge)."""
        customs = DevHiveProjectManager._customsAt(store, *heads)
        return mergepresets.glyph_set_names(*customs), mergepresets.status_definitions(*customs)

    @staticmethod
    def _customsAt(store: GitRepoStore, *heads) -> list[dict]:
        """The ``customData`` of ``font-data.json`` at these commits."""
        customs = []
        for head in heads:
            if not head:
                continue
            blob = store.file_sha(head, "font-data.json")
            customs.append(mergepresets.font_custom_data(store.read_blob(blob) if blob else None))
        return customs

    async def _presetsAccess(self, request: web.Request, name: str):
        """Who may use merge presets: whoever can merge here (``merge`` or
        ``edit``); a preset gives no right of its own."""
        repoPath, access = await self._project(request, name, "read")
        if access is not None and not (access.can("merge") or access.can("edit")):
            raise web.HTTPForbidden(text=f"{access.role} cannot merge: no merge presets.")
        return repoPath, access

    async def mergePresetsHandler(self, request: web.Request) -> web.Response:
        """The merge presets this person may use on this project: built into
        Hive, the project's, its organization's (for the merge dialog). Each
        with the glyph set rules the default branch cannot apply
        (``inapplicable``); no file's text."""
        name = request.match_info["name"]
        repoPath, access = await self._presetsAccess(request, name)
        default = await self._defaultBranch(request, name)
        presets = mergepresets.BUILTIN + await self._projectPresetsOrUnavailable(request, name)

        def work():
            store = GitRepoStore.open(repoPath)
            try:
                return mergepresets.glyph_set_infos(
                    *self._customsAt(store, store.head(default))
                )
            finally:
                store.close()

        infos = await self.historyWork.run(_person(access), None, work)
        glyphSets = set(infos)
        return web.json_response(
            {
                "presets": [mergepresets.summary(p, glyphSets) for p in presets],
                "default": default,
                "glyphSets": sorted(glyphSets),
                # Their addresses and options, as the default branch's font
                # says: the page of the project, without the font, reads
                # them as Fontra does (never the server).
                "glyphSetInfos": [infos[name] for name in sorted(glyphSets)],
            }
        )

    async def _projectPresetsOrUnavailable(self, request, name) -> list[dict]:
        try:
            return await self.projectMergePresets(request, name)
        except HiveApiUnavailable as error:
            logger.warning("hive-api unavailable: %s", error)
            raise web.HTTPServiceUnavailable(text="The accounts service does not answer.")

    async def mergePresetMatchHandler(self, request: web.Request) -> web.Response:
        """A preset's lists against the glyphs of a branch (the default one
        if not given): their lines, the glyphs they give, what matched
        nothing (the project's page, after an upload: « 3,012 lines, 12
        matched no glyph in this project »)."""
        name = request.match_info["name"]
        repoPath, access = await self._presetsAccess(request, name)
        branch = request.query.get("branch") or await self._defaultBranch(request, name)
        preset = await self._mergePreset(request, name, request.match_info["preset"])
        if preset is None:
            raise web.HTTPNotFound(text="No such preset for this project.")

        def work():
            store = GitRepoStore.open(repoPath)
            try:
                head = store.head(branch)
                if head is None:
                    raise web.HTTPNotFound(text=f"No branch {branch!r}.")
                blob = store.file_sha(head, "glyph-info.csv")
                glyphMap = partialmerge.glyph_map(store.read_blob(blob) if blob else None)
            finally:
                store.close()
            return [
                dict(
                    {k: file.get(k) for k in ("id", "name", "version")},
                    **mergepresets.list_match(file.get("text") or "", glyphMap),
                )
                for file in preset.get("files") or []
            ]

        files = await self.historyWork.run(_person(access), None, work)
        return web.json_response({"preset": preset["id"], "branch": branch, "files": files})

    @staticmethod
    def _fontFilesAt(store: GitRepoStore, sha: str) -> dict[str, bytes | None]:
        files: dict[str, bytes | None] = {}
        for path in fontdiff.BEYOND_THE_GLYPH_FILES:
            blob = store.file_sha(sha, path)
            files[path] = store.read_blob(blob) if blob else None
        return files

    async def mergeHandler(self, request: web.Request) -> web.Response:
        """Merge ``from`` into ``into``: managers and admins into the default
        branch, anyone who can edit into another one (bringing a branch up to
        date, *Take from branch…*). JSON body:

        - ``resolutions``: ``{path: "ours" | "theirs"}`` for the conflicts
          of the preview; ``resolveAll``: one side for every conflict;
          ``resolveGroups``: ``[{"rule": a rule of mergeselect, "side"}]``,
          one side for the glyphs of a group (the first group wins; a path
          in ``resolutions`` wins over both);
        - ``selection``: only a part of the branch (mergeselect): a commit
          with one parent, what was taken kept on ``refs/hive/meta``
          (partialmerge); absent, the whole branch, as always;
        - ``dryRun``: with a selection, say what the merge would take and
          whether it could be done, write nothing.

        ``fromHead`` / ``intoHead``: the heads the preview was made with;
        the merge is refused if either moved.

        Into the default branch, a merge of the whole branch is always a
        merge commit (one line in its history: "Merge X into main"); into
        another branch, a fast-forward when that branch has nothing of its
        own. Pending edits of both are committed first. The commit is made
        by the backend of the font open on ``into``, if any, after what waits
        there (:meth:`_commitMerge`, audit G2-F2): an edit made while the
        merge was prepared goes first, and the merge is prepared again on
        it (409 when it cannot be); the editors reload what the merge
        brings."""
        name = request.match_info["name"]
        repoPath, access = await self._project(request, name, "read")
        if self.readOnly:
            raise web.HTTPForbidden(text="read-only server")
        default = await self._defaultBranch(request, name)
        source = request.query.get("from") or ""
        target = request.query.get("into") or default
        _refuseFollowsRemote(target)
        capability = "merge" if target == default else "edit"
        if access is not None and not access.can(capability):
            raise web.HTTPForbidden(
                text=(
                    f"Only managers and admins can merge into {target}."
                    if target == default
                    else f"{access.role} cannot edit"
                )
            )
        if target != default:
            # Into another branch (Update from main…, Take from branch…):
            # who may write it. Into the default branch, "merge" decides alone.
            await self._refuseBranchWrite(request, name, repoPath, target, access)
        try:
            body = await request.json()
        except Exception:
            body = {}
        body = body if isinstance(body, dict) else {}
        resolutions = body.get("resolutions")
        resolutions = {
            str(path): side
            for path, side in (resolutions if isinstance(resolutions, dict) else {}).items()
            if side in ("ours", "theirs")
        }
        choices = _mergeChoices(body)
        if body.get("preset") is not None:
            # A merge preset (R2d, session 3), at the version the preview
            # showed: resolved on the server like any selection.
            choices["preset"] = await self._presetForMerge(request, name, body["preset"])
            choices["browserSelection"] = choices.get("selection")
            choices["selection"] = choices["preset"].get("selection") or {}
            glyphSets = body.get("glyphSets")
            choices["glyphSets"] = glyphSets if isinstance(glyphSets, dict) else {}
            try:
                mergeselect.check_size(
                    choices["selection"],
                    [g["rule"] for g in choices.get("resolveGroups") or []],
                )
            except mergeselect.SelectionError as error:
                raise web.HTTPUnprocessableEntity(text=str(error))
        partial = choices.get("selection") is not None
        dryRun = partial and bool(body.get("dryRun"))

        person = _person(access)
        author = _author(access, self.author)
        for attempt in range(MERGE_ATTEMPTS):
            if not dryRun:
                for branch in (source, target):
                    backend = await self._openBackend(repoPath, branch)
                    if backend is not None:
                        # What people see is what gets merged: committed in
                        # the backend's commit thread (audit G2-F4).
                        await backend.commit_in_background()
            # Off the event loop, in the history's executor: the domains
            # first (three files: a refusal costs little), then the merge;
            # and its commit, after the checks, by the open target's backend
            # or in a thread (a CJK font's tree of tens of thousands of files
            # is not written on the event loop).
            try:
                plan = await self.historyWork.run(
                    person,
                    None,
                    self._mergeWork,
                    repoPath,
                    source,
                    target,
                    default,
                    resolutions,
                    access,
                    choices,
                    timeout=MERGE_SECONDS,
                    heavy=True,
                )
            except TooLong:
                # Nothing is written while the merge is prepared: only the
                # commit, after the checks, writes (and is not timed).
                raise web.HTTPServiceUnavailable(text=MERGE_TOO_LONG)
            state, result = plan["state"], plan["result"]
            if attempt == 0:
                # The heads the preview showed. Prepared again (below), the
                # target has moved by what waited in its open font.
                for key, stateKey in (("fromHead", "fromHead"), ("intoHead", "intoHead")):
                    expected = request.query.get(key)
                    if expected and expected != state[stateKey]:
                        raise web.HTTPConflict(
                            text="The branches changed since the preview: look again."
                        )
            if result is None:
                raise web.HTTPConflict(
                    text=f"Nothing to merge: {target} has everything {source} has."
                )
            if partial:
                answer = _partialAnswer(plan, source, target)
                if dryRun:
                    return web.json_response(answer)
                if not plan["units"]:
                    raise web.HTTPConflict(
                        text=f"Nothing is selected among the changes of {source}."
                    )
            if result.conflicts:
                raise web.HTTPConflict(
                    text=json.dumps({"conflicts": state["conflicts"]}),
                    content_type="application/json",
                )
            if partial:
                if plan["closed"]:
                    raise web.HTTPForbidden(text=refusal(plan["closed"][0]))
                if plan["blocking"]:
                    raise web.HTTPConflict(
                        text=json.dumps({"blocking": plan["blocking"]}),
                        content_type="application/json",
                    )
            ours, theirs = state["intoHead"], state["fromHead"]
            fastForward = not partial and state["fastForward"] and target != default
            try:
                if partial:
                    head = await self._commitMerge(
                        person,
                        repoPath,
                        target,
                        result.changes,
                        message=plan["message"],
                        author=author,
                        expectedHead=ours,
                    )
                elif fastForward:
                    head = await self._commitMerge(
                        person, repoPath, target, {}, message="", author=author,
                        expectedHead=ours, advanceTo=theirs,
                    )
                    changed = state["changes"]["from"]
                else:
                    message, changed = await self.historyWork.run(
                        person,
                        None,
                        _wholeMergeMessage,
                        state,
                        result,
                        source,
                        target,
                        heavy=True,
                    )
                    head = await self._commitMerge(
                        person,
                        repoPath,
                        target,
                        result.changes,
                        message=message,
                        author=author,
                        expectedHead=ours,
                        mergeParents=(theirs,),
                    )
            except RefMovedError:
                # What waited in the open target went first (or someone
                # committed meanwhile): the merge is prepared again on it.
                continue
            except ValueError as error:  # not a fast-forward any more
                raise web.HTTPConflict(text=str(error))
            break
        else:
            raise web.HTTPConflict(
                text=f"{target} kept changing while the merge was prepared: look again."
            )
        if partial:
            left = await self.historyWork.run(
                person,
                None,
                self._recordPartialMerge,
                repoPath,
                plan,
                head,
                source,
                target,
                default,
                access,
                heavy=True,
            )
            return web.json_response(dict(answer, head=head, left=left, merged=left == 0))
        if target == default:
            await self.historyWork.run(
                person, None, self._recordWholeMerge, repoPath, source, target, access, heavy=True
            )
        return web.json_response(
            {
                "from": source,
                "into": target,
                "head": head,
                "fastForward": fastForward,
                "glyphs": changed,
                "resolved": [dict(c.to_json(), side=c.side) for c in result.resolved],
            }
        )

    async def _openBackend(self, repoPath: pathlib.Path, branch: str):
        """The backend of ``branch`` if a font is open on it now, else None.
        A font that is closing is waited for first (audit G2-V2): its
        ``aclose`` commits what waits in it, so what follows (a commit in a
        thread, a gesture computed on the head) comes after it and sees the
        head it moved, never commits beside it."""
        key = self._handlerKey(repoPath, branch)
        await self._closingEnded(key)
        fontHandler = self.fontHandlers.get(key)
        return fontHandler.backend if fontHandler is not None else None

    async def _closingEnded(self, key: str) -> None:
        """Once no font of ``key`` is closing (audit G2-V2)."""
        while True:
            closing = self._closingFonts.get(key)
            if closing is None:
                return
            await asyncio.shield(closing)

    async def _commitMerge(
        self,
        person: str,
        repoPath,
        target: str,
        changes: dict[str, bytes | None],
        *,
        message: str,
        author: Signature,
        expectedHead: str,
        mergeParents: tuple[str, ...] = (),
        advanceTo: str | None = None,
    ) -> str:
        """The commit of a merge into ``target``, on ``expectedHead`` (the
        head it was prepared on; :class:`RefMovedError`: prepare it again).
        By the backend of the font open on ``target`` when the commit is made
        (:meth:`GitFontraBackend.commit_on_top`: what waits there goes first,
        the editors reload what the merge brings before this returns; audit
        G2-F2), else in the merges' threads with a repository object of its
        own. ``advanceTo``: a fast-forward to that commit."""
        backend = await self._openBackend(repoPath, target)
        if backend is not None:
            return await backend.commit_on_top(
                changes,
                message=message,
                author=author,
                expected_head=expectedHead,
                merge_parents=mergeParents,
                advance_to=advanceTo,
            )
        return await self.historyWork.run(
            person,
            None,
            _commitMergeInAThread,
            repoPath,
            target,
            changes,
            message,
            author,
            expectedHead,
            mergeParents,
            advanceTo,
            heavy=True,
        )

    async def advanceBranch(
        self, repoPath: pathlib.Path, branch: str, base: str, commit: str
    ) -> str | None:
        """A recipe's ``hive-write`` made ``commit`` on ``base``: ``branch``
        moves to it, by the backend of the font open on it, after what waits
        there (audit G2-F2), else in a commit thread. None: done; else the
        head the branch has moved to (``""``: it is gone), nothing moved:
        the recipe writes the font again on it. Its checks are the
        resolver's (:func:`fontra_hive.recipe._advanceBranch`)."""
        backend = await self._openBackend(repoPath, branch)
        try:
            if backend is not None:
                await backend.commit_on_top(
                    {}, message="", author=self.author or SERVER_SIGNATURE,
                    expected_head=base, advance_to=commit,
                )
            else:
                await asyncio.get_running_loop().run_in_executor(
                    COMMIT_THREADS, _advanceInAThread, repoPath, branch, base, commit
                )
        except RefMovedError as error:
            return error.actual or ""
        return None

    def _recordWholeMerge(self, repoPath, source, target, access) -> None:
        """Once a merge of the whole branch into the default branch is
        committed, in the history's executor: the branch is merged
        (``mergedInto``)."""
        author = _author(access, self.author)
        store = GitRepoStore.open(repoPath)
        try:
            merged = dict(
                mergedInto=target,
                mergedAt=int(time.time()),
                mergedBy=access.user.username if access is not None else None,
            )
            # Its own keys only (audit R2D-4): a list of writers changed
            # meanwhile stays.
            actor = (
                {access.user.username: access.user.uid}
                if access is not None and access.user.uid
                else {}
            )
            store.update_branch_info(
                source,
                lambda info: withUids(dict(info or {}, **merged), actor),
                author=author,
                message=f"Merged branch {source}",
            )
        finally:
            store.close()

    def _recordPartialMerge(self, repoPath, plan, head, source, target, default, access):
        """Once a partial merge (one parent) is committed as ``head``, in the
        history's executor: what was taken, on ``refs/hive/meta``
        (``partial-merges/<sha>.json`` and the branch's ``partialMerges``).
        When nothing of the branch is left, it is merged (``mergedInto``).
        The units left."""
        state = plan["state"]
        author = _author(access, self.author)
        store = GitRepoStore.open(repoPath)
        try:
            now = int(time.time())
            by = access.user.username if access is not None else None
            # The writer's account, to complete a branch written before the
            # accounts were kept (audit R2D-8).
            actor = {by: access.user.uid} if access is not None and access.user.uid else {}
            record = partialmerge.record(
                commit=head,
                source=source,
                target=target,
                theirs=state["fromHead"],
                base=state["base"],
                at=now,
                by=by,
                selection=plan["selection"],
                units=plan["units"],
                added=[tuple(u) for u in plan["dependencies"]["added"]],
                paths=plan["paths"],
            )
            # What the branch still has: what it had, less what was taken.
            taken = {tuple(u) for u in plan["units"]}
            left = max(0, plan["left"] - len(taken))
            entry = {
                "commit": head,
                "into": target,
                "head": state["fromHead"],
                "at": now,
                "by": by,
                "units": len(taken),
            }

            def mutate(info):
                # Its own keys only, on the information as it is when
                # written (audit R2D-4): a list of writers changed meanwhile,
                # another partial merge of the branch into another target,
                # stay.
                info = dict(info or {})
                info["partialMerges"] = list(info.get("partialMerges") or []) + [entry]
                if left == 0 and target == default:
                    info.update(mergedInto=target, mergedAt=now, mergedBy=by)
                return withUids(info, actor)

            # The commit is made: what it took is written, whatever the
            # other writers of refs/hive/meta do (RV-R2D-5), never a 500.
            _writeMetaAfterCommit(
                store,
                {source: mutate},
                {partialmerge.record_path(head): record},
                message=f"Partial merge of {source} into {target}",
                author=author,
            )
        finally:
            store.close()
        return left

    async def restoreBranchHandler(self, request: web.Request) -> web.Response:
        """Bring back a deleted branch (``tag``: its ``archive/…`` tag), under
        its name or ``name``. Managers and admins, whoever deleted it, or
        whoever made it. The archive tag goes: the branch holds it again."""
        name = request.match_info["name"]
        tag = request.query.get("tag") or ""
        repoPath, access = await self._project(request, name, "branch")
        if self.readOnly:
            raise web.HTTPForbidden(text="read-only server")
        default = await self._defaultBranch(request, name)
        store = GitRepoStore.open(repoPath)
        try:
            found = [a for a in store.archived_branches() if a.tag == tag]
            if not found:
                raise web.HTTPNotFound(text=f"No deleted branch {tag!r}.")
            archived = found[0]
            if access is not None and not access.can("merge"):
                if not _isDeleter(access, archived) and not isMaker(access, archived.info):
                    raise web.HTTPForbidden(
                        text="Only managers, admins, and whoever made or deleted "
                        "a branch can restore it."
                    )
            branch = (request.query.get("name") or "").strip() or archived.branch
            if branch in store.branches():
                raise web.HTTPConflict(
                    text=f"There is a branch {branch!r} already: choose another name."
                )
            error = store.branch_name_error(branch)
            if error:
                raise web.HTTPBadRequest(text=error)
            store.create_branch(branch, archived.sha)
            info = dict(archived.info)
            info.update(
                {
                    "restored": int(time.time()),
                    "restoredBy": access.user.username if access is not None else None,
                }
            )
            store.set_branch_info(branch, info, author=_author(access, self.author))
            store.delete_tag(tag)
            data = self._branchJSON(store, branch, default, store.branch_info())
        finally:
            store.close()
        return web.json_response({"branch": data})

    async def logHandler(self, request: web.Request) -> web.Response:
        """The history of a branch: of one glyph (``glyph``), or of the whole
        font. The font's history can be filtered: ``kind=glyphs`` (the
        glyphs and their info), ``kind=font`` (what goes beyond the glyph),
        and ``area`` (comma separated, :data:`fontdiff.AREAS`: the changes of
        one panel of Font info). Each commit of the font's history says what
        it changed beyond the glyph (``font``: area, domain, summary)."""
        repoPath, access = await self._project(request, request.match_info["name"], "read")
        branch = request.query.get("branch", DEFAULT_BRANCH)
        path: str | tuple[str, ...] | None = request.query.get("path")
        glyphName = request.query.get("glyph")
        if glyphName and not path:
            path = glyphPath(glyphName)
        kind = request.query.get("kind") if not glyphName else None
        areas = {a for a in request.query.get("area", "").split(",") if a}
        if kind == "glyphs" and not path:
            path = ("glyphs", fontdiff.GLYPH_INFO)
        elif (kind == "font" or areas) and not path:
            path = (
                fontdiff.FONT_FILES
                if "glyphInfo" in areas
                else fontdiff.BEYOND_THE_GLYPH_FILES
            ) + (GLYPHS_SOURCE,)
        limit = min(int(request.query.get("limit", "50")), 500)
        # Reading the history and describing its changes (fontdiff) is
        # done off the event loop, in the history's executor: a large font
        # never stops the server, nor holds up push and pull.
        key = ("log", str(repoPath), branch, path, glyphName, kind, tuple(sorted(areas)), limit)
        return web.json_response(
            await self.historyWork.run(
                _person(access),
                key,
                self._log,
                repoPath,
                branch,
                path,
                glyphName,
                kind,
                areas,
                limit,
            )
        )

    def _log(self, repoPath, branch, path, glyphName, kind, areas, limit) -> dict:
        """The body of :meth:`logHandler`, run in a thread."""
        store = GitRepoStore.open(repoPath)
        try:
            head = store.head(branch)
            if head is None:
                raise web.HTTPNotFound()
            snapshots: list[SnapshotInfo] = []
            # A glyph's own snapshots group its versions; the font's
            # snapshots are then landmarks between them ("order").
            glyphSnapshots = store.glyph_snapshots(glyphName) if glyphName else None
            order: list[tuple[str, str]] = []
            keep = None
            if areas:

                def keep(info):
                    return any(
                        c.area in areas
                        for c in self._fontChanges(store, info.sha, info.parents)
                    )

            elif kind == "font":

                def keep(info):
                    return any(
                        c.domain != fontdiff.EDIT
                        for c in self._fontChanges(store, info.sha, info.parents)
                    )

            commits = [
                dataclasses.asdict(c)
                for c in store.log(
                    branch,
                    path=path,
                    glyph=glyphName,
                    limit=limit,
                    snapshots=snapshots,
                    glyph_snapshots=glyphSnapshots,
                    order=order,
                    keep=keep,
                )
            ]
            if glyphName:
                self._addChangedSources(store, commits, path)
            else:
                self._addChangedSourcesOfFont(store, commits)
                self._addFontChanges(store, commits)
        finally:
            store.close()
        return {
            "branch": branch,
            "head": head,
            "path": path,
            "commits": commits,
            # The snapshots met while walking back to the oldest commit
            # returned, newest first; each commit names its snapshot.
            "snapshots": [_snapshotJSON(s) for s in snapshots],
            "glyphSnapshots": [_snapshotJSON(s) for s in glyphSnapshots or ()],
            "order": [list(entry) for entry in order],
        }

    def _sourcesCache(self) -> "SizedCache":
        # Set once, before any thread reads it (setdefault is atomic).
        return self.__dict__.setdefault(
            "_changedSourcesCache", SizedCache(MAX_CACHE_BYTES, MAX_CACHE_ENTRIES)
        )

    def _fontSources(self, store: GitRepoStore, commits: list[dict]):
        """The font's source names, as of the newest commit listed, and the
        blob they come from (part of the cache keys)."""
        cache = self._sourcesCache()
        fontData = (
            store.file_sha(commits[0]["sha"], "font-data.json") if commits else None
        )
        names = cache.get(("font", fontData))
        if names is None:
            names = font_source_names(store.read_blob(fontData) if fontData else None)
            cache[("font", fontData)] = names
        return fontData, names

    def _sourcesBetween(self, store, old, new, fontData, fontSources) -> list[str]:
        if new is None or old is None or new == old:
            return []
        cache = self._sourcesCache()
        key = (old, new, fontData)
        sources = cache.get(key)
        if sources is None:
            sources = changed_sources(
                store.read_blob(old), store.read_blob(new), fontSources
            )
            cache[key] = sources
        return sources

    def _addChangedSources(self, store: GitRepoStore, commits: list[dict], path: str):
        """Each version of a glyph gets ``sources``: the names of the glyph's
        sources it changed (compared with the version before it). Cached by
        pair of file versions: the list is reloaded at every change."""
        fontData, fontSources = self._fontSources(store, commits)
        blobs = [store.file_sha(c["sha"], path) for c in commits]
        if commits:
            parents = commits[-1]["parents"]
            blobs.append(store.file_sha(parents[0], path) if parents else None)
        for i, commit in enumerate(commits):
            commit["sources"] = self._sourcesBetween(
                store, blobs[i + 1], blobs[i], fontData, fontSources
            )

    def _addChangedSourcesOfFont(self, store: GitRepoStore, commits: list[dict]):
        """The same for the font's history: the sources changed in the glyphs a
        commit lists (``Hive-Glyphs:``; not for imports or large changes)."""
        fontData, fontSources = self._fontSources(store, commits)
        for commit in commits:
            glyphs = hive_glyphs(commit["message"]) or ()
            parents = commit["parents"]
            sources: list[str] = []
            if parents and len(glyphs) <= MAX_GLYPHS_FOR_SOURCES:
                for glyphName in sorted(glyphs):
                    path = glyphPath(glyphName)
                    sources += self._sourcesBetween(
                        store,
                        store.file_sha(parents[0], path),
                        store.file_sha(commit["sha"], path),
                        fontData,
                        fontSources,
                    )
            commit["sources"] = list(dict.fromkeys(sources))

    # --- beyond the glyph: what a commit changed, in words -----------------------

    def _fontChanges(self, store: GitRepoStore, sha: str, parents) -> list:
        """What a commit changed beyond the glyphs (and in the glyph info),
        compared with its first parent; nothing for the first commit (an
        import). Cached by pair of file versions, like the glyphs' sources."""
        if not parents:
            return []
        return self._fontChangesBetween(store, parents[0], sha)

    def _fontChangesBetween(
        self, store: GitRepoStore, old: str | None, new: str, detail: bool = False
    ):
        """Run in a thread, never on the event loop (``detail``: with the
        features' lines, for the detail view)."""
        cache = self._sourcesCache()
        changes = []
        fontData = store.file_sha(new, fontdiff.FONT_DATA)
        # font-data.json as it goes into the .glyphs (audit G3R-4): each
        # version with its Glyphs source, listed and read only if needed.
        def template(sha):
            def load():
                folder = store.folder_files(sha, GLYPHS_SOURCE) if sha else {}
                return fontdiff.template_of_files(fontdiff.template_files(folder), store.read_blob)

            return load

        templates = (template(old), template(new))
        for path in fontdiff.FONT_FILES:
            before = store.file_sha(old, path) if old else None
            after = store.file_sha(new, path)
            if before == after:
                continue
            # The kerning names its sources: from the font data of "new".
            names = fontData if path == fontdiff.KERNING_FILE else None
            withLines = detail and path == fontdiff.FEATURES
            sources = (
                (store.file_sha(old, GLYPHS_SOURCE) if old else None, store.file_sha(new, GLYPHS_SOURCE))
                if path == fontdiff.FONT_DATA
                else None
            )
            key = ("fontdiff", path, before, after, names, withLines, sources)
            described = cache.get(key)
            if described is None:
                sourceNames = None
                if names is not None:
                    sourceNames = cache.get(("names", names))
                    if sourceNames is None:
                        sourceNames = fontdiff.source_names(store.read_blob(names))
                        cache[("names", names)] = sourceNames
                try:
                    described = fontdiff.file_changes(
                        path,
                        store.read_blob(before) if before else None,
                        store.read_blob(after) if after else None,
                        sourceNames,
                        withLines,
                        templates,
                    )
                except Exception:  # one change we cannot describe: not the history
                    logger.exception("could not describe the change of %s", path)
                    described = []
                cache[key] = described
            changes += described
        changes += fontdiff.glyphs_source_changes(
            store.file_sha(old, GLYPHS_SOURCE) if old else None,
            store.file_sha(new, GLYPHS_SOURCE),
        )
        return fontdiff.sort_changes(changes)

    def _addFontChanges(self, store: GitRepoStore, commits: list[dict]) -> None:
        """Each commit of the font's history gets ``font``: what it changed
        beyond the glyph and in the glyph info, one sentence per change. Old
        commits ("Update font-data.json") are described as well as new ones."""
        for commit in commits:
            commit["font"] = [
                c.to_json(detail=False)
                for c in self._fontChanges(store, commit["sha"], commit["parents"])
            ]

    async def fontDiffHandler(self, request: web.Request) -> web.Response:
        """What changed between two versions of the font (``from``, ``to``:
        commit shas, branches or tags; ``to`` defaults to the branch head,
        ``from`` to the first parent of ``to``, ``first``: the first commit
        of its line): every change beyond the
        glyph, field by field (the features as lines), and the glyphs
        changed. For a version, a snapshot, or "Compare with now"."""
        repoPath, access = await self._project(request, request.match_info["name"], "read")
        branch = request.query.get("branch", DEFAULT_BRANCH)
        toRef, fromRef = request.query.get("to"), request.query.get("from")
        try:
            # The time limit counts from the start of the computation:
            # waiting for a thread is never "too long".
            return web.json_response(
                await self.historyWork.run(
                    _person(access),
                    ("font-diff", str(repoPath), branch, toRef, fromRef),
                    self._fontDiff,
                    repoPath,
                    branch,
                    toRef,
                    fromRef,
                    timeout=FONT_DIFF_SECONDS,
                )
            )
        except TooLong:
            raise web.HTTPServiceUnavailable(
                text="This difference takes too long to describe. Try two closer versions."
            )

    def _fontDiff(self, repoPath, branch, toRef, fromRef) -> dict:
        """The body of :meth:`fontDiffHandler`, run in a thread."""
        store = GitRepoStore.open(repoPath)
        try:
            try:
                to = store.resolve_commit(toRef or branch)
                parents = store.commit_info(to).parents
                ref = fromRef
                if ref == "first":
                    # The first commit of the line (the import): what a
                    # first snapshot gathered. The line of a commit never
                    # changes: cached by commit (the branch's head).
                    cache = self._sourcesCache()
                    old = cache.get(("first", repoPath, to))
                    if old is None:
                        old = store.first_commit(to)
                        cache[("first", repoPath, to)] = old
                else:
                    old = (
                        store.resolve_commit(ref)
                        if ref
                        else (parents[0] if parents else None)
                    )
            except (KeyError, ValueError):
                raise web.HTTPNotFound()
            changes = self._fontChangesBetween(store, old, to, detail=True)
            glyphs = []
            for change in store.diff(old, to) if old != to else ():
                p = change.path
                if p.startswith("glyphs/") and p.endswith(".json"):
                    glyphs.append(
                        {
                            "name": fileNameToString(p[len("glyphs/") : -len(".json")]),
                            "kind": {"add": "added", "delete": "removed"}.get(
                                change.kind, "changed"
                            ),
                        }
                    )
            glyphs.sort(key=lambda g: g["name"])
        finally:
            store.close()
        return {
            "branch": branch,
            "from": old,
            "to": to,
            "changes": [c.to_json() for c in changes],
            "glyphs": glyphs[:MAX_DIFF_GLYPHS],
            "glyphsTotal": len(glyphs),
        }

    async def snapshotsHandler(self, request: web.Request) -> web.Response:
        """The snapshots of a branch, newest first, and how many commits were
        made since the latest one (what a new snapshot would group).

        Reading them walks the whole first-parent line: in the history's
        executor (HistoryWork: its limit per person, identical requests
        shared), never on the event loop, and kept by head and snapshot
        tags (the answer for them never changes)."""
        repoPath, access = await self._project(request, request.match_info["name"], "read")
        branch = request.query.get("branch", DEFAULT_BRANCH)
        store = GitRepoStore.open(repoPath)
        try:
            head = store.head(branch)
            if head is None:
                raise web.HTTPNotFound()
            tags = store.snapshot_tag_names()
        finally:
            store.close()
        key = ("snapshots", str(repoPath), head, tags)
        cache = self._snapshotsCacheFor()
        body = cache.get(key)
        if body is None:
            body = await self.historyWork.run(
                _person(access), key, self._snapshots, repoPath, head
            )
            cache[key] = body
        return web.json_response({"branch": branch, **body})

    def _snapshotsCacheFor(self) -> "SizedCache":
        # Made here for a manager built without __init__ too (setdefault is
        # atomic).
        cache = self.__dict__.get("_snapshotsCache")
        if cache is None:
            cache = self.__dict__.setdefault(
                "_snapshotsCache", SizedCache(SNAPSHOTS_BYTES, SNAPSHOTS_ENTRIES)
            )
        return cache

    @staticmethod
    def _snapshots(repoPath, head: str) -> dict:
        """The body of :meth:`snapshotsHandler`, run in a thread."""
        store = GitRepoStore.open(repoPath)
        try:
            snapshots = store.snapshots(head)
            base = snapshots[0].sha if snapshots else None
            pending = store.commits_between(base, head)
        finally:
            store.close()
        return {
            "head": head,
            "snapshots": [_snapshotJSON(s) for s in snapshots],
            "pending": len(pending),
            "pendingAuthors": sorted({c.author for c in pending}),
        }

    async def snapshotHandler(self, request: web.Request) -> web.Response:
        """Name the current state of a branch: groups the commits made since
        the previous snapshot. Adds an empty commit and a ``snapshot/<name>``
        tag; history is never rewritten."""
        name = request.match_info["name"]
        title = (request.query.get("name") or "").strip()
        branch = request.query.get("branch", DEFAULT_BRANCH)
        repoPath, access = await self._project(request, name, "read")
        if not title:
            raise web.HTTPBadRequest(text="name is required")
        if self.readOnly:
            raise web.HTTPForbidden(text="read-only server")
        _refuseFollowsRemote(branch)
        await self._require(request, name, "snapshot")
        # The whole font, its settings included: for the people who may
        # change those (a glyph's snapshot is any designer's).
        access = await self._require(request, name, "fontsettings")
        # It adds a commit to the branch: who may write it.
        await self._refuseBranchWrite(request, name, repoPath, branch, access)

        store = GitRepoStore.open(repoPath)
        try:
            if store.head(branch) is None:
                raise web.HTTPNotFound(text=f"no branch {branch}")
            backend = await self._openBackend(repoPath, branch)
            if backend is not None:
                # The snapshot includes edits not yet committed: committed in
                # the backend's commit thread, after the commit in flight (a
                # gesture's), never on the event loop (audit G2-F4).
                await backend.commit_in_background()
            try:
                snapshot = store.create_snapshot(
                    title,
                    branch=branch,
                    author=_author(access, self.author),
                    expected_head=store.head(branch),
                )
            except (ValueError, RefMovedError) as error:
                raise web.HTTPConflict(text=str(error))
            backend = await self._openBackend(repoPath, branch)
            if backend is not None:
                # The tree did not change: this only moves the backend's head.
                await backend.check_external_changes()
        finally:
            store.close()
        return web.json_response(
            {
                "branch": branch,
                "head": snapshot.sha,
                "snapshot": _snapshotJSON(snapshot),
            }
        )

    async def glyphSnapshotHandler(self, request: web.Request) -> web.Response:
        """Name the current version of one glyph (``glyph``): groups its
        versions made since its previous glyph snapshot. A tag only: the
        branch does not move, and the font's history is not touched."""
        name = request.match_info["name"]
        title = (request.query.get("name") or "").strip()
        glyphName = request.query.get("glyph")
        branch = request.query.get("branch", DEFAULT_BRANCH)
        repoPath, access = await self._project(request, name, "read")
        if not title or not glyphName:
            raise web.HTTPBadRequest(text="glyph and name are required")
        if self.readOnly:
            raise web.HTTPForbidden(text="read-only server")
        access = await self._require(request, name, "snapshot")
        # A tag only, but named on this branch: who may write it.
        await self._refuseBranchWrite(request, name, repoPath, branch, access)

        store = GitRepoStore.open(repoPath)
        try:
            if store.head(branch) is None:
                raise web.HTTPNotFound(text=f"no branch {branch}")
            backend = await self._openBackend(repoPath, branch)
            if backend is not None:
                # The snapshot names the glyph as it is now: committed in the
                # backend's commit thread, never on the event loop (audit
                # G2-F4).
                await backend.commit_in_background()
            head = store.head(branch)
            # Something to name: its newest version is not in a glyph snapshot yet.
            newest = store.log(
                head,
                path=glyphPath(glyphName),
                glyph=glyphName,
                limit=1,
                glyph_snapshots=store.glyph_snapshots(glyphName),
            )
            if not newest:
                raise web.HTTPConflict(text=f"{glyphName} has no history")
            if newest[0].glyph_snapshot is not None:
                raise web.HTTPConflict(
                    text=f"{glyphName} did not change since its last snapshot"
                )
            try:
                snapshot = store.create_glyph_snapshot(
                    title, [glyphName], ref=head, author=_author(access, self.author)
                )
            except ValueError as error:
                raise web.HTTPConflict(text=str(error))
        finally:
            store.close()
        return web.json_response(
            {"branch": branch, "head": head, "glyphSnapshot": _snapshotJSON(snapshot)}
        )

    async def glyphHandler(self, request: web.Request) -> web.Response:
        """The JSON of one glyph at a given ref (commit sha, branch or tag)."""
        glyphName = request.query.get("glyph")
        repoPath, _ = await self._project(request, request.match_info["name"], "read")
        if not glyphName:
            raise web.HTTPNotFound()
        ref = request.query.get("ref", DEFAULT_BRANCH)
        store = GitRepoStore.open(repoPath)
        try:
            try:
                data = store.read_file(store.resolve_commit(ref), glyphPath(glyphName))
            except (KeyError, ValueError):
                raise web.HTTPNotFound()
        finally:
            store.close()
        return web.Response(body=data, content_type="application/json")

    async def fontAxesHandler(self, request: web.Request) -> web.Response:
        """The axes and sources of the font at a ref (``font-data.json``):
        what the browser needs to draw a glyph of that version with the
        axes of that version (client/plugin/versionglyph.js)."""
        repoPath, _ = await self._project(request, request.match_info["name"], "read")
        ref = request.query.get("ref", DEFAULT_BRANCH)
        store = GitRepoStore.open(repoPath)
        try:
            try:
                sha = store.resolve_commit(ref)
            except (KeyError, ValueError):
                raise web.HTTPNotFound()
            data = versionglyph.font_axes(store, sha)
        finally:
            store.close()
        return web.json_response(data)

    async def glyphsFileHandler(self, request: web.Request) -> web.Response:
        """What the GlyphsApp panel of the editor says of a branch's
        ``.glyphs`` (``?branch=``): ``{template, files, instances,
        customParameters}``. ``template``: the version has its Glyphs source
        (the font is written into it, the Download's fonts are built from
        the ``.glyphs``); else the export builds a skeleton, and ``files``
        names its masters and its default master, file by file
        (:func:`fontra_hive.glyphssettings.exported_files`). ``instances``:
        how many the font keeps (None: none kept, one per master);
        ``customParameters``: how many it keeps that Fontra has no field
        for (the font's and its masters'). ``refused`` (only then): the
        discrete axes make more combinations than the export writes files
        (:data:`fontra_hive.export.TOO_MANY_COMBINATIONS`), ``files`` is
        empty.

        Computed in the history's executor (HistoryWork: its limit per
        person, identical requests shared, a time limit), never on the
        event loop (audit G2-1, G2-3). The answer is written there too, as
        bytes, and weighs at most :data:`GLYPHS_FILE_ANSWER_BYTES`: the names
        of the discrete axes in the files' names are cut
        (:func:`fontra_hive.export.axis_in_file`), those of the masters too
        (audit G2-F1), each file's name too, and the axes of one value name
        no file (audit G2-V3); beyond the bound, the first master of each
        file (``mastersCount``), then the first files (``filesCount``). The
        event loop only sends it."""
        from . import export

        name = request.match_info["name"]
        repoPath, access = await self._project(request, name, "read")
        branch = request.query.get("branch", DEFAULT_BRANCH)
        # The branch as committed: a question of the panel commits nothing
        # (audit G2-4).
        store = GitRepoStore.open(repoPath)
        try:
            head = store.head(branch)
        finally:
            store.close()
        if head is None:
            raise web.HTTPNotFound(text=f"No branch {branch!r}.")
        stem = export.safe_stem(
            name.split("/")[-1] + ("" if branch == DEFAULT_BRANCH else f"-{branch}")
        )
        try:
            body = await self.historyWork.run(
                _person(access),
                ("glyphs-file", str(repoPath), head, stem),
                _glyphsFile,
                repoPath,
                head,
                stem,
                timeout=GLYPHS_FILE_SECONDS,
            )
        except TooLong:
            raise web.HTTPServiceUnavailable(text="Reading this font's Glyphs files takes too long.")
        return web.Response(body=body, content_type="application/json")

    async def metricsHandler(self, request: web.Request) -> web.Response:
        """Which glyphs of a branch do not follow their metrics keys, and what
        each would become (``?branch=``): :mod:`fontra_hive.metricskeys`, at
        the head of the branch, as committed (edits not committed yet are
        not seen, and none is committed by the question). ``glyphs``: a
        JSON list of glyph names (at most :data:`metricskeys.MAX_ASKED`), for
        the panel (the selected glyph) and for *Update metrics* of a
        selection; without it, every glyph that has a key (the preview of
        *Update metrics* for the whole font). Nothing is written: whoever can
        read the project sees the same as the glyphs they can open.

        Computed in the history's executor (HistoryWork: its limit per
        person, 429 beyond; identical requests shared; METRICS_SECONDS),
        never in the pool of push, pull, import and Try (audit G2-3). The
        answer is written there too, as bytes, and weighs at most
        :data:`metricskeys.MAX_ANSWER_BYTES`: the event loop only sends it
        (audit G2-R2)."""
        from . import metricskeys

        name = request.match_info["name"]
        repoPath, access = await self._project(request, name, "read")
        branch = request.query.get("branch", DEFAULT_BRANCH)
        asked = None
        if "glyphs" in request.query:
            try:
                asked = json.loads(request.query["glyphs"])
            except ValueError:
                raise web.HTTPBadRequest(text="glyphs is a JSON list of glyph names")
            if not isinstance(asked, list) or not all(isinstance(n, str) for n in asked):
                raise web.HTTPBadRequest(text="glyphs is a JSON list of glyph names")
            if len(asked) > metricskeys.MAX_ASKED:
                raise web.HTTPBadRequest(
                    text=f"At most {metricskeys.MAX_ASKED} glyphs at a time."
                )
        # The branch as committed: a question of the panel, 600 ms after
        # each pause of an edit, commits nothing (audit G2-4).
        store = GitRepoStore.open(repoPath)
        try:
            head = store.head(branch)
        finally:
            store.close()
        if head is None:
            raise web.HTTPNotFound(text=f"No branch {branch!r}.")
        try:
            body = await self.historyWork.run(
                _person(access),
                ("metrics", str(repoPath), branch, head, None if asked is None else tuple(asked)),
                _metricsAnswer,
                repoPath,
                branch,
                head,
                asked,
                timeout=METRICS_SECONDS,
            )
        except TooLong:
            raise web.HTTPServiceUnavailable(text=METRICS_TOO_LONG)
        return web.Response(body=body, content_type="application/json")

    async def metricsUpdateHandler(self, request: web.Request) -> web.Response:
        """*Update metrics* for the whole font (``?branch=``): every glyph
        that has keys gets the side bearings and the width they say, in
        **one commit**, "Update metrics: N glyphs", in the name of the person
        (D14), on top of the branch: the open editors receive it as they
        receive a restoration, and *Restore* in *Font history* brings it
        back (⌘Z does not). For whoever may edit the glyphs of the branch.
        The commit is made against the head it was computed on; if someone
        committed meanwhile, it is computed again. The computation runs in
        the history's executor, as the preview's (audit G2-3); the commit,
        by the open font's backend after what waits, in its commit thread
        (:meth:`_commitGesture`, audit G2-R1, G2-R3): an edit made during
        the computation is committed first, and the gesture computed again
        on top of it when that edit wrote one of the glyphs it writes;
        otherwise it is committed on top as computed (someone drawing
        another glyph meanwhile does not make it fail)."""
        from . import metricskeys

        name = request.match_info["name"]
        branch = request.query.get("branch", DEFAULT_BRANCH)
        repoPath, access = await self._project(request, name, "read")
        if self.readOnly:
            raise web.HTTPForbidden(text="read-only server")
        _refuseFollowsRemote(branch)
        access = await self._require(request, name, "edit")
        await self._refuseBranchWrite(request, name, repoPath, branch, access)

        # Its own repository object: the open font may close meanwhile, and
        # its backend is looked for at each step (audit G2-F3).
        store = GitRepoStore.open(repoPath)

        try:
            for attempt in range(3):
                backend = await self._openBackend(repoPath, branch)
                if backend is not None:
                    # Pending edits first, so nothing is lost: committed in
                    # the backend's commit thread, not on the event loop
                    # (audit G2-4).
                    await backend.commit_in_background()
                head = store.head(branch)
                if head is None:
                    raise web.HTTPNotFound(text=f"No branch {branch!r}.")
                try:
                    changes, report, reads = await self.historyWork.run(
                        _person(access),
                        ("metrics-update", str(repoPath), head),
                        _metricsChanges,
                        repoPath,
                        head,
                        timeout=METRICS_SECONDS,
                    )
                except TooLong:
                    raise web.HTTPServiceUnavailable(text=METRICS_TOO_LONG)
                if not changes:
                    return web.json_response(
                        {
                            "branch": branch,
                            "head": head,
                            "changed": False,
                            "glyphs": 0,
                            "problems": len(report.problems),
                            "result": metricskeys.result_sentence(0, report),
                        }
                    )
                names = sorted(report.glyphs)
                message = metricskeys.commit_message(names, report)
                try:
                    newHead = await self._commitGesture(
                        repoPath,
                        branch,
                        changes,
                        message=message,
                        author=_author(access, self.author),
                        expectedHead=head,
                        # What went first and wrote none of its glyphs, nor
                        # any it read: on top of it as computed (the final
                        # verification's note, audit G2-V1).
                        unlessTouched=True,
                        reads=reads,
                    )
                    break
                except RefMovedError:
                    continue  # someone committed meanwhile: compute it again
            else:
                raise web.HTTPConflict(text="The branch kept moving. Try again.")
        finally:
            store.close()
        return web.json_response(
            {
                "branch": branch,
                "head": newHead,
                "changed": True,
                "glyphs": len(names),
                "title": message.split("\n", 1)[0],
                "problems": len(report.problems),
                "result": metricskeys.result_sentence(len(names), report),
            }
        )

    async def _commitGesture(
        self,
        repoPath,
        branch: str,
        changes: dict[str, bytes | None],
        *,
        message: str,
        author: Signature,
        expectedHead: str,
        unlessTouched: bool = False,
        reads: frozenset[str] = frozenset(),
    ) -> str:
        """The commit of *Update metrics*, *Restore* or *Restore font*,
        against ``expectedHead`` (the head the changes were computed on;
        :class:`RefMovedError`: compute again). Never on the event loop
        (audit G2-R1, G2-R3): by the open font's backend
        (:meth:`GitFontraBackend.commit_on_top`: after what waits, in its
        commit thread, the editors reloaded before it returns), else in a
        commit thread with a repository object of its own. The open font is
        the one open **now**, not when the route began: one closed and
        opened again, or opened, while the gesture was computed is the one
        whose waiting edits go first (audit G2-F3); a backend closed
        meanwhile refuses (:class:`RefMovedError`: compute again).
        ``unlessTouched`` (*Update metrics*): a branch that moved without
        touching any file of ``changes``, nor any of ``reads`` (what they
        were computed from, audit G2-V1), takes them on its new head, not
        computed again."""
        backend = await self._openBackend(repoPath, branch)
        if backend is not None:
            return await backend.commit_on_top(
                changes,
                message=message,
                author=author,
                expected_head=expectedHead,
                unless_touched=unlessTouched,
                reads=reads,
            )
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            COMMIT_THREADS,
            _commitInAThread,
            repoPath,
            branch,
            changes,
            message,
            author,
            expectedHead,
            unlessTouched,
            reads,
        )

    async def glyphOutlineHandler(self, request: web.Request) -> web.Response:
        """One glyph at a ref, drawn by Fontra's own instancer, components
        decomposed at their locations (:mod:`fontra_hive.versionglyph`): for
        the pages without Fontra's client. ``layer``: that layer as it is;
        else ``location``, a JSON object of source coordinates."""
        repoPath, access = await self._project(request, request.match_info["name"], "read")
        glyphName = request.query.get("glyph")
        if not glyphName:
            raise web.HTTPNotFound()
        ref = request.query.get("ref", DEFAULT_BRANCH)
        layerName = request.query.get("layer") or None
        location = None
        if request.query.get("location"):
            try:
                location = json.loads(request.query["location"])
                if not isinstance(location, dict) or not all(
                    isinstance(k, str)
                    and isinstance(v, (int, float))
                    and not isinstance(v, bool)
                    for k, v in location.items()
                ):
                    raise ValueError
            except ValueError:
                raise web.HTTPUnprocessableEntity(
                    text="location: a JSON object of axis names and numbers"
                )
        try:
            result = await self.historyWork.run(
                _person(access),
                (
                    "glyph-outline",
                    str(repoPath),
                    ref,
                    glyphName,
                    layerName,
                    json.dumps(location, sort_keys=True),
                ),
                self._glyphOutline,
                repoPath,
                ref,
                glyphName,
                layerName,
                location,
                timeout=GLYPH_OUTLINE_SECONDS,
            )
        except TooLong:
            raise web.HTTPServiceUnavailable(text="This glyph takes too long to draw.")
        if result is None:
            raise web.HTTPNotFound()
        return web.json_response(result)

    def _glyphOutline(self, repoPath, ref, glyphName, layerName, location):
        """The body of :meth:`glyphOutlineHandler`, run in a thread."""
        store = GitRepoStore.open(repoPath)
        try:
            try:
                sha = store.resolve_commit(ref)
            except (KeyError, ValueError):
                return None
            return versionglyph.glyph_outline(store, sha, glyphName, layerName, location)
        finally:
            store.close()

    async def getMetaInfo(
        self, projectIdentifier: str, authorizationToken: str
    ) -> dict[str, Any]:
        name, branch = splitProjectIdentifier(projectIdentifier)
        return {
            "projectName": name if branch == DEFAULT_BRANCH else f"{name} · {branch}",
            "projectIdentifier": projectIdentifier,
            "branch": branch,
        }

    async def putMetaInfo(
        self, projectIdentifier: str, metaInfo: dict[str, Any], authorizationToken: str
    ) -> None:
        pass


CLIENT_CONTENT_TYPES = {
    "js": "text/javascript",
    "json": "application/json",
    "svg": "image/svg+xml",
    "css": "text/css",
    "html": "text/html",
    "png": "image/png",
    "jpg": "image/jpeg",
    "webp": "image/webp",
    "txt": "text/plain",
    "ico": "image/x-icon",
    "webmanifest": "application/manifest+json",
}


# The glyphs a font-diff lists (an import changes them all).
MAX_DIFF_GLYPHS = 2000
# How long a font-diff may take before the answer says so (the features'
# detail is bounded by fontdiff.MAX_DIFF_CELLS: this is the safety net).
FONT_DIFF_SECONDS = 20
# How long drawing a glyph for a page without Fontra may take (route
# glyph-outline): the drawing has a budget of its own
# (versionglyph.MAX_COMPONENT_DEPTH, MAX_CONTOURS, MAX_POINTS), this is the
# safety net.
GLYPH_OUTLINE_SECONDS = 20
# How long what the GlyphsApp panel says of a branch's .glyphs may take
# (route glyphs-file, audit G2-1): the files are bounded by
# export.MAX_COMBINATIONS, this is the safety net.
GLYPHS_FILE_SECONDS = 20
# The most the glyphs-file route answers, in bytes of JSON (audit G2-F1). The
# names of the files are bounded (export.axis_in_file), and so are those of
# the masters (_nameInAnswer); beyond this, each file gives its first master
# only (what the panel says) and how many it has; beyond again, the first
# files only, and how many (audit G2-V3: a hard bound).
GLYPHS_FILE_ANSWER_BYTES = 64_000
# How long computing the metrics keys of a branch may take (routes metrics
# and metrics/update, audit G2-3), in the history's places: the preview of
# Update metrics for a whole font reads every glyph that has a key.
METRICS_SECONDS = 60
METRICS_TOO_LONG = (
    "Computing the metrics keys of this font takes too long. Try again in a moment."
)
# How long a merge preview, or preparing a merge (dryRun or not), may take
# (audit R2D-2): a selection has a budget of its own (mergeselect.check_size),
# this is the safety net. The commit after it is not timed: it writes.
MERGE_SECONDS = 60
# How many times a merge into an open branch is prepared again when what
# waited there went first (audit G2-F2), before 409.
MERGE_ATTEMPTS = 3
PREVIEW_TOO_LONG = (
    "This preview takes too long to compute. Try again in a moment,"
    " or compare closer branches."
)
MERGE_TOO_LONG = (
    "This merge takes too long to prepare. Choose a smaller part,"
    " or try again in a moment."
)
# What the history keeps in memory between requests (descriptions of
# changes, source names): in bytes (an estimate), and in entries.
MAX_CACHE_BYTES = 64 * 1024 * 1024
MAX_CACHE_ENTRIES = 20000
# The branches panel's "ahead, behind" per pair of commits.
AHEAD_BEHIND_ENTRIES = 5000
# The snapshots of a branch (snapshotsHandler), by head and snapshot tags.
SNAPSHOTS_BYTES = 8 * 1024 * 1024
SNAPSHOTS_ENTRIES = 256
AHEAD_BEHIND_BYTES = 4 * 1024 * 1024
# The catalogs of the merge previews (each unit a branch would bring), kept
# as JSON per pair of heads: a CJK branch's is a few MB.
CATALOG_BYTES = 64 * 1024 * 1024
CATALOG_ENTRIES = 64


def _isDeleter(access, archived) -> bool:
    """Whoever deleted an archived branch: the same username, and the same
    account (RV-R2D-4): the one the archive keeps, else, for an archive made
    before, the one the branch's information knew behind that username;
    the username alone only when neither knows."""
    username = archived.deletedByUsername
    if access is None or not username or access.user.username != username:
        return False
    known = archived.deletedByUid or uidOf(archived.info, username)
    return known is None or known == getattr(access.user, "uid", "")


def _partlyMergedInto(meta, target: str) -> bool:
    """Whether a branch's information lists a partial merge into ``target``."""
    return isinstance(meta, dict) and any(
        isinstance(r, dict) and r.get("into") == target
        for r in meta.get("partialMerges") or []
    )


PRESET_CHANGED = "This preset changed since the preview: look again."

# Writing what a partial merge took, once its commit is made (RV-R2D-5).
META_AFTER_COMMIT_ROUNDS = 20


def _writeMetaAfterCommit(store, branches, files, *, message, author) -> None:
    """``store.update_meta`` once a commit is made: tried again while
    another process writes ``refs/hive/meta`` (this process's writers wait
    their turn); if it still cannot, said in the log, never an error for a
    merge that is done."""
    for _ in range(META_AFTER_COMMIT_ROUNDS):
        try:
            store.update_meta(branches, files, message=message, author=author)
            return
        except RefMovedError:
            time.sleep(0.05 + random.random() * 0.1)
    logger.error("%s: written in git, not on refs/hive/meta (it kept moving)", message)


def _mergeChoices(body: dict) -> dict:
    """The choices of a merge's body beyond ``resolutions`` (422 when they
    cannot be read): ``selection``, ``resolveAll``, ``resolveGroups``."""
    choices: dict = {}
    selection = body.get("selection")
    if selection is not None:
        if not isinstance(selection, dict):
            raise web.HTTPUnprocessableEntity(text="A selection is an object.")
        choices["selection"] = selection
    side = body.get("resolveAll")
    if side is not None:
        if side not in ("ours", "theirs"):
            raise web.HTTPUnprocessableEntity(text='resolveAll: "ours" or "theirs".')
        choices["resolveAll"] = side
    groups = body.get("resolveGroups")
    if groups is not None:
        if not isinstance(groups, list) or not all(
            isinstance(g, dict)
            and isinstance(g.get("rule"), dict)
            and g.get("side") in ("ours", "theirs")
            for g in groups
        ):
            raise web.HTTPUnprocessableEntity(
                text='resolveGroups: [{"rule": {...}, "side": "ours" | "theirs"}].'
            )
        choices["resolveGroups"] = groups
    # The budget of a selection (audit R2D-2): counted on the text, before
    # anything is computed.
    try:
        mergeselect.check_size(
            choices.get("selection"), [g["rule"] for g in choices.get("resolveGroups") or []]
        )
    except mergeselect.SelectionError as error:
        raise web.HTTPUnprocessableEntity(text=str(error))
    return choices


def _partialAnswer(plan: dict, source: str, target: str) -> dict:
    """What a partial merge takes, or would take (``dryRun``)."""
    state, result = plan["state"], plan["result"]
    needed = plan["dependencies"]
    closed = plan["closed"]
    return {
        "from": source,
        "into": target,
        "partial": True,
        "fromHead": state["fromHead"],
        "intoHead": state["intoHead"],
        "units": len(plan["units"]),
        "counts": plan["counts"],
        "selection": plan["selectionWords"],
        "added": needed["added"],
        "signalled": needed["signalled"],
        "unmatched": plan["chosen"]["unmatched"],
        # A preset's rules this project cannot apply (a glyph set it does
        # not have), and which preset.
        "inapplicable": plan.get("inapplicable", []),
        "preset": (
            plan["selection"].get("preset") if isinstance(plan["selection"], dict) else None
        ),
        "conflicts": state["conflicts"],
        "resolved": [dict(c.to_json(), side=c.side) for c in result.resolved]
        if result is not None
        else [],
        "closedDomains": closed,
        "cannotMerge": refusal(closed[0]) if closed else None,
        "blocking": plan["blocking"],
        "glyphs": plan.get("changedGlyphs", []),
        "title": plan["message"].split("\n", 1)[0] if plan.get("message") else None,
        "left": plan["left"],
    }


def _branchesOf(repoPath) -> list[str]:
    store = GitRepoStore.open(repoPath)
    try:
        return list(store.branches())
    finally:
        store.close()


def _glyphsCompatibleAt(repoPath, branch: str) -> bool | None:
    """The option GlyphsApp-compatible at the head of ``branch`` (None: no
    such branch). For a thread."""
    store = GitRepoStore.open(repoPath)
    try:
        return glyphscompat.on_at_branch(store, branch)
    finally:
        store.close()


def _fontDataAtHead(repoPath, branch: str):
    """``(head, font-data.json)`` of ``branch`` (None: no such branch, or
    no font). For a thread."""
    store = GitRepoStore.open(repoPath)
    try:
        head = store.head(branch)
        if head is None:
            return None
        try:
            return head, store.read_file(head, glyphscompat.FONT_DATA)
        except KeyError:
            return None
    finally:
        store.close()


def _stampGlyphsCompatible(store, default: str, author) -> None:
    """The option GlyphsApp-compatible set once in a project that keeps none,
    as one of its branches is first loaded (lot g3-s5): on when its default
    branch has the Glyphs source of an import, off otherwise; written into
    every branch that keeps none (but those that follow the remote
    repository), so that the branches never differ by it (a merge would
    show it). One commit per branch, by the server; a branch that moved
    meanwhile is left for the next loading."""
    try:
        branches = [b for b in store.branches() if not follows_remote(b)]
        heads = {b: store.head(b) for b in branches}
        missing = [b for b in branches if heads[b] is not None and _keptGlyphsCompatible(store, heads[b]) is None]
        if not missing:
            return
        source = default if store.head(default) is not None else missing[0]
        on = bool(glyphscompat.on_at_branch(store, source))
        message = f"GlyphsApp-compatible: {glyphscompat.words(on)}\n\n" + (
            "Set once: the project comes from a .glyphs."
            if on
            else "Set once: the project does not come from a .glyphs."
        )
        for branch in missing:
            try:
                data = store.read_file(heads[branch], glyphscompat.FONT_DATA)
            except KeyError:
                continue
            try:
                store.commit(
                    {glyphscompat.FONT_DATA: glyphscompat.font_data_with(data, on)},
                    branch=branch,
                    message=message,
                    author=author or SERVER_SIGNATURE,
                    expected_head=heads[branch],
                )
            except RefMovedError:
                pass
    except Exception:
        logger.exception("GlyphsApp-compatible: could not set it")


def _keptGlyphsCompatible(store, head):
    """The option as a commit keeps it (False when unreadable: nothing set)."""
    try:
        return glyphscompat.kept_at(store, head)
    except Exception:
        return False  # unreadable: nothing set


def _refuseFollowsRemote(branch: str) -> None:
    """403 for a write to a branch that follows the remote repository."""
    if follows_remote(branch):
        raise web.HTTPForbidden(text=FOLLOWS_REMOTE)


def _person(access: Access | None) -> str:
    """Who a request is for, for the limit per person (no accounts: one
    person)."""
    return access.user.username if access is not None else ""


def _fontDataAt(repoPath, head: str) -> dict:
    """The ``font-data.json`` of a commit ({} without one). For a thread."""
    store = GitRepoStore.open(repoPath)
    try:
        try:
            fontData = json.loads(store.read_file(head, versionglyph.FONT_DATA))
        except KeyError:
            fontData = {}
    finally:
        store.close()
    return fontData if isinstance(fontData, dict) else {}


def _combinationsRefusal(repoPath, head: str) -> str | None:
    """:data:`fontra_hive.export.TOO_MANY_COMBINATIONS` when the font at
    ``head`` cannot be written to Glyphs, one file per combination of the
    values of its discrete axes (audit G2-1). For a thread."""
    from . import export

    return export.combinations_refusal(_fontDataAt(repoPath, head))


def _metricsAnswer(repoPath, branch: str, head: str, asked: list[str] | None) -> bytes:
    """The body of :meth:`DevHiveProjectManager.metricsHandler`, run in a
    thread (the history's executor): the report of ``asked`` (None: every
    glyph that has a key) at ``head``, as the JSON the route sends (bounded:
    :data:`metricskeys.MAX_ANSWER_BYTES`; audit G2-R2)."""
    from . import metricskeys

    store = GitRepoStore.open(repoPath)
    try:
        report, _ = metricskeys.compute(store, head, asked)
    finally:
        store.close()
    return json.dumps({"branch": branch, "head": head, **report.as_json()}).encode("utf-8")


def _commitInAThread(
    repoPath, branch, changes, message, author, expectedHead, unlessTouched=False,
    reads=frozenset(),
) -> str:
    """A gesture's commit when no font is open on the branch: in a commit
    thread, with a repository object of its own (dulwich's are not shared
    between threads). ``unlessTouched``: on a head that moved without
    touching ``changes`` nor ``reads`` (what they were computed from, audit
    G2-V1), committed there (:func:`backend_git.untouched`)."""
    store = GitRepoStore.open(repoPath)
    try:
        expected = expectedHead
        for attempt in range(3):
            try:
                return store.commit(
                    changes, branch=branch, message=message, author=author, expected_head=expected
                )
            except RefMovedError as error:
                if not (
                    unlessTouched and untouched(store, expected, error.actual, changes, reads)
                ):
                    raise
                expected = error.actual
        raise RefMovedError(branch, expected, store.head(branch))
    finally:
        store.close()


def _wholeMergeMessage(state, result, source: str, target: str) -> tuple[str, list[str]]:
    """The message of a merge commit of the whole branch, and the glyphs it
    changes; in a thread (a CJK font: tens of thousands of paths)."""
    theirs = state["fromHead"]
    changed = [
        one_line(fileNameToString(p[len("glyphs/") : -len(".json")]))
        for p in sorted(result.changes)
        if p.startswith("glyphs/") and p.endswith(".json")
    ]
    resolvedNote = ""
    if result.resolved:
        resolvedNote = "\nConflicts resolved: " + ", ".join(
            one_line(f"{c.glyph or c.path} ({c.side})") for c in result.resolved
        )
    message = (
        f"Merge {one_line(source)} into {one_line(target)}\n\n"
        f"{state['ahead']} commits of {one_line(source)}; "
        f"{len(changed)} glyphs changed in {one_line(target)}.{resolvedNote}\n\n"
        f"Hive-Merge: {one_line(source)}\n"
        f"Hive-Merge-Base: {state['base'] or ''}\n"
        f"Hive-Merge-Head: {theirs}\n"
        + "".join(f"{line}\n" for line in [glyphs_trailer(changed)] if line)
    )
    return message, changed


def _advanceInAThread(repoPath, branch, base, commit) -> str:
    """:meth:`DevHiveProjectManager.advanceBranch` when no font is open on
    the branch: with a repository object of its own."""
    store = GitRepoStore.open(repoPath)
    try:
        return store.fast_forward(branch, commit, expected_head=base)
    finally:
        store.close()


def _commitMergeInAThread(
    repoPath, target, changes, message, author, expectedHead, mergeParents, advanceTo
) -> str:
    """A merge's commit when no font is open on its target: with a
    repository object of its own. ``advanceTo``: a fast-forward."""
    store = GitRepoStore.open(repoPath)
    try:
        if advanceTo is not None:
            return store.fast_forward(target, advanceTo, expected_head=expectedHead)
        return store.commit(
            changes,
            branch=target,
            message=message,
            author=author,
            expected_head=expectedHead,
            merge_parents=mergeParents,
        )
    finally:
        store.close()


def _metricsChanges(repoPath, head: str):
    """What *Update metrics* writes at ``head``, ``(changes, report,
    reads)``, ``reads`` the files it was computed from (audit G2-V1); run
    in a thread (the history's executor)."""
    from . import metricskeys

    store = GitRepoStore.open(repoPath)
    try:
        report, provider = metricskeys.compute(store, head)
        changes = metricskeys.glyph_changes(provider, report)
        return changes, report, provider.read_paths(report)
    finally:
        store.close()


def _nameInAnswer(name):
    """A master's name as the glyphs-file route gives it: whole up to 40
    characters, else cut as an axis' name is (audit G2-F1)."""
    from . import export

    if name is None:
        return None
    return export.axis_in_file(name if isinstance(name, str) else json.dumps(name))


def _glyphsFile(repoPath, head: str, stem: str) -> bytes:
    """The body of :meth:`DevHiveProjectManager.glyphsFileHandler`, run in a
    thread (the history's executor), as the JSON the route sends: at most
    :data:`GLYPHS_FILE_ANSWER_BYTES` (audit G2-F1)."""
    from . import export, glyphssettings as gs

    store = GitRepoStore.open(repoPath)
    try:
        template = bool(store.glyphs_template(head))
    finally:
        store.close()
    fontData = _fontDataAt(repoPath, head)
    customData = fontData.get("customData") or {}
    instances = customData.get(gs.INSTANCES)
    parameters = len(customData.get(gs.CUSTOM_PARAMETERS) or [])
    for source in (fontData.get("sources") or {}).values():
        if isinstance(source, dict):
            parameters += len((source.get("customData") or {}).get(gs.CUSTOM_PARAMETERS) or [])
    body = {
        "template": template,
        "files": [],
        "instances": len(instances) if isinstance(instances, list) else None,
        "customParameters": parameters,
    }
    if not template:
        try:
            files = gs.exported_files(fontData, stem)
        except export.TooManyCombinations as error:
            body["refused"] = str(error)
        else:
            body["files"] = [
                {
                    "file": f["file"],
                    "masters": [_nameInAnswer(m) for m in f["masters"]],
                    "default": _nameInAnswer(f["default"]),
                }
                for f in files
            ]
    answer = json.dumps(body).encode("utf-8")
    if len(answer) > GLYPHS_FILE_ANSWER_BYTES:
        # Too many masters: each file gives its first (the panel compares it
        # with the default) and how many it has.
        for f in body["files"]:
            f["mastersCount"] = len(f["masters"])
            f["masters"] = f["masters"][:1]
        answer = json.dumps(body).encode("utf-8")
    if len(answer) > GLYPHS_FILE_ANSWER_BYTES:
        # Still too heavy: the first files only, and how many there are
        # (audit G2-V3: the bound is a bound).
        files = body["files"]
        body["filesCount"] = len(files)
        body["files"] = []
        room = GLYPHS_FILE_ANSWER_BYTES - len(json.dumps(body).encode("utf-8"))
        for f in files:
            size = len(json.dumps(f).encode("utf-8")) + 2
            if size > room:
                break
            room -= size
            body["files"].append(f)
        answer = json.dumps(body).encode("utf-8")
    return answer


def brought_back(domain: str, source: str, target: str) -> str:
    """The preview's sentence for a domain a merge brings back from an
    earlier state of the default branch."""
    label = DOMAIN_LABELS[domain]
    if domain == FONTSETTINGS:
        return f"{label} on {source} are as {target} had them before: merging brings them back."
    return f"{label} on {source} is as {target} had it before: merging brings it back."


def _snapshotJSON(snapshot: SnapshotInfo | GlyphSnapshotInfo) -> dict[str, Any]:
    data = dataclasses.asdict(snapshot)
    data["glyphs"] = list(snapshot.glyphs)
    return data


def _author(access: Access | None, fallback: Signature | None) -> Signature:
    if access is not None:
        return access.user.signature
    return fallback or SERVER_SIGNATURE


def _sameOrigin(request) -> bool:
    """Refuse cross-site requests (a page on another site opening our
    websocket or posting to our routes with the user's cookies). Requests
    without an Origin header (same-origin GETs, tools) are accepted."""
    origin = getattr(request, "headers", {}).get("Origin")
    if not origin or origin == "null":
        return True
    host = origin.split("://", 1)[-1].rstrip("/")
    return host == getattr(request, "host", host)


def _devLoginPage(directory: DevDirectory, ref: str = "/") -> str:
    """A minimal login page for local development: pick who you are."""
    from html import escape

    buttons = "\n".join(
        f'<button name="user" value="{escape(u.username)}">'
        f"<b>{escape(u.name)}</b><small>{escape(u.username)} · {escape(u.email)}</small>"
        "</button>"
        for u in directory.users()
    )
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Fontra Hive — sign in (development)</title>
<link rel="stylesheet" href="/css/core.css">
<style>
  body {{ display: flex; flex-direction: column; align-items: center;
          font-family: fontra-ui-regular; }}
  img {{ width: 84px; margin-top: 56px; }}
  h1 {{ font-size: 1.5em; margin: 0.5em 0 0.2em; }}
  p {{ opacity: 0.6; margin: 0 0 1.5em; }}
  form {{ display: flex; flex-direction: column; gap: 0.5em; width: 22em; }}
  button {{ font: inherit; text-align: left; border: none; border-radius: 0.5em;
            padding: 0.7em 1em; background: var(--ui-element-background-color);
            color: var(--ui-element-foreground-color);
            box-shadow: 1px 2px 6px #0002; cursor: pointer; }}
  button:hover {{ outline: 2px solid #46f; }}
  small {{ display: block; opacity: 0.6; }}
</style></head>
<body>
  <img src="/images/fontra-icon.svg" alt="">
  <h1>Fontra Hive</h1>
  <p>Development server: choose who you are (no password).</p>
  <form method="post" action="/hive/dev-login">
    <input type="hidden" name="ref" value="{escape(_safeRef(ref))}">{buttons}</form>
</body></html>
"""


async def _sendFile(request: web.Request, path: pathlib.Path) -> web.StreamResponse:
    response = web.StreamResponse(
        headers={
            "Content-Type": (
                "application/zip"
                if path.suffix == ".zip"
                else "application/octet-stream"
            ),
            "Content-Disposition": f'attachment; filename="{path.name}"',
            "Content-Length": str(path.stat().st_size),
            "Cache-Control": "no-store",
        }
    )
    await response.prepare(request)
    with path.open("rb") as file:
        while chunk := file.read(1 << 20):
            await response.write(chunk)
    await response.write_eof()
    return response


class HiveExportManager:
    """Fontra's ExportManager protocol: the formats "File › Export as" lists.
    The download itself goes through exportHandler (a browser needs a URL,
    not a file written on the server)."""

    def __init__(self, backend=None):
        self.backend = backend

    def getSupportedExportFormats(self) -> list[str]:
        """Asked each time an editor opens the font: the formats of the
        server, and Glyphs for a font of a project when the server can
        write Glyphs files (written into its Glyphs source, or into a
        skeleton for a font born in Hive)."""
        from .export import can_export_glyphs, supported_formats

        formats = supported_formats()
        if self.backend is not None and can_export_glyphs():
            formats = [*formats, "glyphs"]
        return formats

    async def exportAs(self, projectIdentifier: str, options: dict) -> None:
        raise NotImplementedError("Hive exports through /api/hive/projects/<id>/export")


HIVE_HEAD_SCRIPT = '<script src="/hive/views/register.js"></script>'
# Hive's icon in the browser tab, on a phone's home screen, as an app. Also
# written by hand in the account pages (client/account/*.html).
HIVE_ICON_LINKS = (
    '<link rel="icon" href="/hive/icons/hive-icon.png" type="image/png">'
    '<link rel="icon" href="/favicon.ico" sizes="48x48">'
    '<link rel="apple-touch-icon" href="/hive/icons/apple-touch-icon.png">'
    '<link rel="manifest" href="/hive/icons/site.webmanifest">'
)
HIVE_BODY_SCRIPT = '<script type="module" src="/hive/views/hive-views.js"></script>'


def injectHiveScripts(html: str) -> str:
    """Add Hive's scripts to one of Fontra's pages: a small classic script at
    the start of <head> (it must run before Fontra's modules: it registers
    the history plug-in before the editor reads its plug-in list), and the
    Hive UI module at the end of <body>; and Hive's icon links."""
    lower = html.lower()
    head = lower.find("<head>")
    if head != -1:
        cut = head + len("<head>")
        html = html[:cut] + HIVE_HEAD_SCRIPT + HIVE_ICON_LINKS + html[cut:]
    else:
        html = HIVE_HEAD_SCRIPT + HIVE_ICON_LINKS + html
    lower = html.lower()
    body = lower.rfind("</body>")
    if body != -1:
        html = html[:body] + HIVE_BODY_SCRIPT + html[body:]
    else:
        html = html + HIVE_BODY_SCRIPT
    return html


# "Try Fontra" (client/try): the demo project's identifier, and the prefix of
# fonts kept in the visitor's browser ("local:<id>"); never a Hive project
# (those are "owner/name") nor a project of the dev server.
TRY_PROJECT = "demo:MutatorSans"
TRY_LOCAL_PREFIX = "local:"
# A font kept in the browser, on a branch or not ("local:<id>@<branch>").
TRY_LOCAL_PATTERN = re.escape(TRY_LOCAL_PREFIX) + r"[0-9a-f]{12}(@[^/@]+)?"
TRY_VIEWS = ("editor", "fontoverview", "fontinfo", "applicationsettings")
# Pages of Fontra about no font: Fontra's menu opens them without a project
# ("/applicationsettings.html#theme-settings-panel").
TRY_FONTLESS_VIEWS = ("applicationsettings",)
# The start page: the font last kept in the browser, else the example.
TRY_START = "/try"
# The example with nothing kept, Fontra alone, in JavaScript: where the
# start page falls back to when the browser cannot keep files.
TRY_DEMO_PAGE = (
    "/editor.html?project="
    + quote(TRY_PROJECT, safe="")
    + "&text=%22HAMBURGEFONSTIV%22"
)
TRY_HEAD_SCRIPT = (
    '<script src="/hive/try/fontra-format.js"></script>'
    '<script src="/hive/try/try-store.js"></script>'
    '<script src="/hive/try/try-engine.js"></script>'
)
TRY_BODY_SCRIPT = '<script type="module" src="/hive/try/try-banner.js"></script>'


# Pyodide (Python in the browser) for "Try Fontra": hosted here when
# $HIVE_PYODIDE_DIR is set, else $HIVE_PYODIDE_URL, else the page's default
# (the jsDelivr CDN, see try-engine.js).
PYODIDE_CONTENT_TYPES = {
    ".mjs": "text/javascript",
    ".js": "text/javascript",
    ".wasm": "application/wasm",
    ".zip": "application/zip",
    ".json": "application/json",
    ".whl": "application/zip",  # pyclipper, for path operations
}


def tryURL() -> str | None:
    """Try Fontra's own site ($HIVE_TRY_URL, e.g. https://try.fontrahive.com),
    or None: then it is served here, at /try."""
    return os.environ.get("HIVE_TRY_URL", "").rstrip("/") or None


def _onTryHost(request) -> bool:
    url = tryURL()
    if not url:
        return False
    host = (getattr(request, "host", "") or "").split(":")[0].lower()
    return host == (urlsplit(url).hostname or "").lower()


def _pathQs(request, view: str) -> str:
    return str(getattr(request, "path_qs", None) or f"/{view}.html")


@functools.lru_cache(maxsize=1)
def tryVersion() -> str:
    """A digest of Try Fontra's code (client/try): the page names its shared
    Python worker after it, so that tabs opened after an update do not talk
    to a worker still running the old code in a tab left open."""
    digest = hashlib.sha256()
    root = pathlib.Path(__file__).parent / "client" / "try"
    for path in sorted(root.rglob("*")):
        if (
            path.is_file()
            and path.suffix in (".js", ".py", ".html")
            and "__pycache__" not in path.parts
        ):
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def fontcURL() -> str | None:
    """Where the page finds fontc for the browser: here ($HIVE_FONTC_WASM),
    elsewhere ($HIVE_FONTC_URL), or nowhere (no compiled exports)."""
    path = os.environ.get("HIVE_FONTC_WASM")
    if path and pathlib.Path(path).is_file():
        return "/hive/try/fontc.wasm"
    return os.environ.get("HIVE_FONTC_URL") or None


def pyodideURL() -> str | None:
    if os.environ.get("HIVE_PYODIDE_DIR"):
        return "/hive/pyodide/"
    return os.environ.get("HIVE_PYODIDE_URL") or None


def _isTryProject(project: str) -> bool:
    return project == TRY_PROJECT or re.fullmatch(TRY_LOCAL_PATTERN, project) is not None


def _isTryRequest(request, view: str) -> bool:
    """A page of Try Fontra: one of TRY_VIEWS on the demo or a font kept in
    the browser. Settings, which is about no font, is Try's on Try's own
    site, or when it is opened from a page of Try (its project in the
    address, or in the Referer: Fontra's menu opens it without one)."""
    if view not in TRY_VIEWS:
        return False
    query = getattr(request, "query", None) or {}
    if _isTryProject(query.get("project") or ""):
        return True
    if view not in TRY_FONTLESS_VIEWS:
        return False
    if _onTryHost(request):
        return True
    headers = getattr(request, "headers", None) or {}
    referer = urlsplit(headers.get("Referer") or "")
    host = (getattr(request, "host", "") or "").lower()
    if referer.netloc and referer.netloc.lower() != host:
        return False
    refererProject = parse_qs(referer.query).get("project", [""])[0]
    return _isTryProject(refererProject)


def injectTryScripts(
    html: str,
    pyodide: str | None = None,
    fontc: str | None = None,
    version: str | None = None,
    plugins: list[str] | None = None,
) -> str:
    """Fontra's page for "Try Fontra": the demo engine first in <head> (it
    must replace the WebSocket before Fontra's modules run), Hive's icons,
    and the notice at the end of <body>. None of Hive's own scripts.
    ``pyodide``: where the page loads Pyodide from, if not its default;
    ``fontc``: fontc for the browser, if this server has it (compiled
    exports); ``version``: of Try Fontra's code (tryVersion); ``plugins``:
    the editor plug-ins this server serves (hivePlugins), which try-engine.js
    gives the editor (the Hive plug-in on a font kept in the browser only)."""
    html = injectTryMeta(
        html,
        pyodide,
        fontc,
        version,
        TRY_HEAD_SCRIPT + HIVE_ICON_LINKS,
        plugins=plugins,
    )
    body = html.lower().rfind("</body>")
    if body == -1:
        return html + TRY_BODY_SCRIPT
    return html[:body] + TRY_BODY_SCRIPT + html[body:]


def injectTryMeta(
    html: str,
    pyodide: str | None = None,
    fontc: str | None = None,
    version: str | None = None,
    after: str = "",
    plugins: list[str] | None = None,
) -> str:
    """The <meta> tags Try's pages read (where Pyodide and fontc are, the
    version of Try's code, the editor plug-ins), and ``after`` them, at the
    start of <head>."""
    lower = html.lower()
    head = lower.find("<head>")
    cut = head + len("<head>") if head != -1 else 0
    meta = "".join(
        f'<meta name="{name}" content="{html_escape(value, quote=True)}">'
        for name, value in (
            ("hive-pyodide", pyodide),
            ("hive-fontc", fontc),
            ("hive-try-version", version),
            ("hive-plugins", json.dumps(plugins) if plugins is not None else None),
        )
        if value
    )
    return html[:cut] + meta + after + html[cut:]


# Editor plug-ins entirely in the browser that Hive serves from a folder of
# their own in $HIVE_PLUGINS_DIR (fontra-hive.service; a checkout of each
# public repository at the tag hive-api pins, deploy/<name>-version), each at
# /<name>/. U+Marks now; U+Derive the same way.
FOLDER_PLUGINS = ("umarks",)
# What a plug-in folder may serve: its manifest, its modules, styles, icons,
# its guide and the guide's pictures.
FOLDER_PLUGIN_CONTENT_TYPES = {
    "json": "application/json",
    "js": "text/javascript",
    "css": "text/css",
    "svg": "image/svg+xml",
    "html": "text/html",
    "png": "image/png",
}
# The Hive plug-in itself (history, snapshots, comments), always served.
HIVE_PLUGIN = "/hive/plugin"


def folderPluginPath(name: str) -> pathlib.Path | None:
    """The folder of one of FOLDER_PLUGINS, if this server has it: in
    $HIVE_PLUGINS_DIR, with its plugin.json (a missing or half-fetched
    checkout is no plug-in)."""
    root = os.environ.get("HIVE_PLUGINS_DIR")
    if not root or name not in FOLDER_PLUGINS:
        return None
    folder = pathlib.Path(root) / name
    try:
        return folder if (folder / "plugin.json").is_file() else None
    except OSError:
        return None


def hivePlugins() -> list[str]:
    """The addresses of the editor plug-ins Hive gives everyone, as Fontra's
    Settings › Plugins writes them (a path ending with "/" is read on this
    site, never on jsDelivr): the Hive plug-in, then each folder plug-in
    that is there. Looked up at each page, so that one removed on the server
    (hive-api: an empty deploy/umarks-version) is gone from the next page."""
    return [HIVE_PLUGIN] + [
        f"/{name}/" for name in FOLDER_PLUGINS if folderPluginPath(name) is not None
    ]


# The line of client/views/register.js the server writes the list into.
REGISTER_PLUGINS_LINE = re.compile(
    r"^(  var PLUGINS = )\[[^\n]*\];( // written by the server.*)$", re.M
)


def renderRegisterScript(source: str, plugins: list[str]) -> str:
    """register.js with ``plugins`` as its list (its own default otherwise:
    the Hive plug-in alone)."""
    return REGISTER_PLUGINS_LINE.sub(
        lambda m: m.group(1) + json.dumps(plugins) + ";" + m.group(2),
        source,
        count=1,
    )


# The folder of the Hive editor plug-in, in client/ (HIVE_PLUGIN).
PLUGIN_FOLDER = "plugin"
# A module of the plug-in importing another one beside it, as its files
# write it: ``from "./x.js"``, ``import("./x.js")``, ``import "./x.js"``.
_PLUGIN_IMPORT = re.compile(
    r"""(\bfrom\s*|\bimport\s*\(\s*|\bimport\s+)(["'])(\./[A-Za-z0-9_.-]+\.js)\2"""
)
_pluginVersionCache: dict[tuple, str] = {}


def pluginVersion() -> str:
    """The version of the Hive plug-in's files: 12 hexadecimal digits of a
    hash of every file of ``client/plugin`` (a deployment that changes one
    changes it). Kept while the files' sizes and times stay the same."""
    folder = resources.files("fontra_hive").joinpath("client", PLUGIN_FOLDER)
    files = sorted((f for f in folder.iterdir() if f.is_file()), key=lambda f: f.name)
    try:
        key = tuple(
            (f.name, os.stat(f).st_mtime_ns, os.stat(f).st_size) for f in files  # type: ignore[arg-type]
        )
    except TypeError:  # not on a disk (a zip): no cache
        key = None
    if key is not None and key in _pluginVersionCache:
        return _pluginVersionCache[key]
    digest = hashlib.sha256()
    for f in files:
        digest.update(f.name.encode("utf-8") + b"\0" + f.read_bytes() + b"\0")
    version = digest.hexdigest()[:12]
    if key is not None:
        _pluginVersionCache.clear()
        _pluginVersionCache[key] = version
    return version


def versionedImports(data: bytes, version: str) -> bytes:
    """A module of the plug-in whose imports of its neighbours carry
    ``?v=<version>``."""
    text = data.decode("utf-8")
    return _PLUGIN_IMPORT.sub(
        lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}?v={version}{m.group(2)}", text
    ).encode("utf-8")


# A page script (client/views, client/merge, client/account…) naming a
# module of the plug-in: ``"../plugin/x.js"``, in an import or a new URL().
_PAGE_PLUGIN_IMPORT = re.compile(r"""(["'])(\.\./plugin/[A-Za-z0-9_.-]+\.js)\1""")


def versionedPluginImports(data: bytes, version: str) -> bytes:
    """A page script whose addresses of the plug-in's modules carry
    ``?v=<version>``, the address the plug-in's own imports use
    (:func:`versionedImports`): the editor holds one instance of each module
    (comments.js, fonthistory.js, versionglyph.js…), not two (note of the
    audit of G3)."""
    text = data.decode("utf-8")
    return _PAGE_PLUGIN_IMPORT.sub(
        lambda m: f"{m.group(1)}{m.group(2)}?v={version}{m.group(1)}", text
    ).encode("utf-8")


def _pluginModuleResponse(request, data: bytes) -> web.Response:
    """A module of the Hive plug-in (``client/plugin/*.js``). The editor
    imports ``init.js`` by its plain address (Fontra's plug-in list):
    revalidated each time (``no-cache``), as every file Hive serves. Each
    module it imports, and that they import, is asked for at an address
    that carries the plug-in's version (``?v=``, written into the imports
    as the module is served): the whole graph of one page is of one
    version, never an old module with a new ``init.js`` after a deployment
    (Safari, 8 Dec 2026), and an address of the current version is the same
    file for ever (``immutable``). An address of another version (a page
    that loaded during a deployment) is refused, 404: a reload brings the
    new graph whole, rather than a mix."""
    version = pluginVersion()
    data = versionedImports(data, version)
    asked = request.query.get("v")
    if asked is None:
        return _revalidatedResponse(request, data, "text/javascript")
    if asked != version:
        raise web.HTTPNotFound(
            text="This module belongs to another version of the Hive plug-in: reload the page.",
            headers={"Cache-Control": "no-store"},
        )
    return web.Response(
        body=data,
        content_type="text/javascript",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


def _revalidatedResponse(request, data: bytes, contentType: str) -> web.Response:
    """A file the browser must ask for again each time (``no-cache``),
    answered by a 304 while its ETag is the same."""
    etag = '"' + hashlib.sha1(data).hexdigest()[:20] + '"'
    headers = {"Cache-Control": "no-cache", "ETag": etag}
    if request.headers.get("If-None-Match") == etag:
        raise web.HTTPNotModified(headers=headers)
    return web.Response(body=data, content_type=contentType, headers=headers)


NO_ACCESS = "You don't have access to this project"
NO_ACCESS_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Fontra Hive</title>
<style>
  body { font-family: system-ui, -apple-system, sans-serif; margin: 0; display: grid;
         place-items: center; min-height: 100vh; color: #222; background: #f6f6f4; }
  main { max-width: 32em; padding: 2em; text-align: center; }
  h1 { font-size: 1.3em; font-weight: 600; }
  p { color: #555; line-height: 1.5; }
  a { color: inherit; }
  @media (prefers-color-scheme: dark) {
    body { color: #eee; background: #1d1d1b; } p { color: #bbb; }
  }
</style>
</head>
<body>
<main>
<h1>""" + NO_ACCESS + """</h1>
<p>Ask an admin of the project to add you, or check the link.</p>
<p><a href="/">Your projects</a></p>
</main>
</body>
</html>
"""


def _noAccessResponse() -> web.Response:
    """The page of a project the person may not read (or that does not
    exist): 403, the same words whatever the reason."""
    response = _htmlResponse(NO_ACCESS_PAGE)
    response.set_status(403)
    return response


def _htmlResponse(text: str) -> web.Response:
    # Every page Hive serves: a test deployment says so (environment.py).
    return web.Response(
        text=markEnvironment(text),
        content_type="text/html",
        headers={"Cache-Control": "no-cache"},
    )


# A slash, then anything but a second slash or a backslash: browsers read a
# backslash as a slash and drop tabs and newlines, so a slash then a
# backslash would lead to another site like "//host".
_SAFE_REF_RE = re.compile(r"/(?:[^/\\][^\\]*)?")


def _safeRef(ref) -> str:
    """Where to go after signing in: a path on this site, never elsewhere
    (no backslash anywhere, encoded or not, and no control character)."""
    if (
        isinstance(ref, str)
        and _SAFE_REF_RE.fullmatch(ref)
        and "%5c" not in ref.lower()
        and not any(ord(c) < 0x20 or ord(c) == 0x7F for c in ref)
    ):
        return ref
    return "/"
