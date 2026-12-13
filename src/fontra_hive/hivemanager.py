"""The Hive project manager: git-backed projects, people from hive-api.

Usage::

    fontra hive /path/to/repos --api http://127.0.0.1:8001 --service-key …

- Projects are ``owner/name`` (an organization's or a person's), as in
  hive-api; ``owner/name@branch`` opens a branch. Their repositories are
  ``<root>/<uid>.git``, named after hive-api's stable project id, so renaming
  or transferring a project moves nothing. A project opened for the first
  time gets its repository, with an empty font.
- Who is signed in comes from the ``hive_access`` cookie that hive-api sets;
  roles come from hive-api (see :mod:`fontra_hive.hiveapi`).
- With ``--proxy`` (the default), this server also relays ``/api/*`` (except
  its own ``/api/hive/*``) to hive-api: one address for the browser, as in
  production behind the reverse proxy, and the cookies just work.
- Sign-in, invitation and password pages are served here (``client/account``).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import pathlib
import re
import shutil
import tempfile
from importlib import resources
from types import SimpleNamespace

import aiohttp
from aiohttp import web
from fontra.core.fonthandler import FontHandler
from multidict import CIMultiDict

from . import glyphscompat
from . import importer
from . import remote as git_remote
from .access import CAPABILITIES, Access, markReadOnlyConnection, splitReadOnlyMark
from .gitstore import (
    DEFAULT_BRANCH,
    SERVER_SIGNATURE,
    GitRepoStore,
    RefMovedError,
    directory_files,
    one_line,
)
from .hiveapi import (
    ACCESS_COOKIE,
    HiveApi,
    HiveApiUnavailable,
    ProjectAccess,
    token_for_uid,
)
from .runner import HiveApiRunRegistry
from .remotesync import NoRemote, RemoteNotUsable, RemoteSync
from .projectmanager import (
    DevHiveProjectManager,
    _htmlResponse,
    _sameOrigin,
    addCommitMaxIntervalArgument,
)
from .writedomains import WRITE_DOMAINS, refusal

logger = logging.getLogger(__name__)

# Conversions of imported fonts running at once on the server (each one in a
# thread, up to 1 GB unpacked): the others wait their turn (audit L-1).
IMPORTS_AT_ONCE = 2


async def noFraming(request: web.Request, response: web.StreamResponse) -> None:
    """No page of Hive may be shown inside another site's frame (security
    review, S-3: a page asking for a password, or the editor, under a
    transparent frame of a page that steers the clicks). Caddy sets the same
    headers in production; these cover a server reached without it."""
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")


def minFreeDisk() -> int:
    """Below this many free bytes on the disk of the repositories, imports
    are refused (``HIVE_MIN_FREE_DISK_GB``, 5 by default): an import can
    take a few GB while it is converted, and edits must still be saved."""
    try:
        gigabytes = float(os.environ.get("HIVE_MIN_FREE_DISK_GB", "5"))
    except ValueError:
        gigabytes = 5.0
    return int(gigabytes * 1024**3)

ACCOUNT_PAGES = {
    "/invitation": "invitation.html",
    "/forgot-password": "forgot-password.html",
    "/reset-password": "reset-password.html",
}

# Fontra's own POST /api/<function> (fontra.core.serverutils, 81fd957), as
# hive-api's Caddyfile lists them.
FONTRA_API_FUNCTIONS = ("unionPath", "subtractPath", "intersectPath", "excludePath", "parseClipboard")


def relayedApiPath() -> str:
    """The route of the relay to hive-api: every /api/* path but Fontra's own
    functions (``POST /api/unionPath``… of fontra.core.serverutils, Remove
    overlaps and the other path operations, and pasting from another app),
    which then reach the Fontra server's route, registered after this one.
    The same split as hive-api's Caddyfile in production (R-14, 16 Nov. 2026);
    without it they went to hive-api and answered 404."""
    try:
        from fontra.core.serverutils import apiFunctions
    except ImportError:  # skia-pathops missing: Fontra's own list, as the Caddyfile has it
        apiFunctions = FONTRA_API_FUNCTIONS
    names = "|".join(sorted(re.escape(name) for name in apiFunctions))
    return "/api/{path:" + (f"(?!(?:{names})$)" if names else "") + ".*}"


RELAYED_API_PATH = relayedApiPath()

# Not relayed: hop-by-hop headers, and what the relay recomputes.
_SKIP_REQUEST_HEADERS = {
    "host",
    "connection",
    "keep-alive",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
    "content-length",
    "x-forwarded-for",
    "x-forwarded-host",
    "x-forwarded-proto",
}
_SKIP_RESPONSE_HEADERS = {
    "connection",
    "keep-alive",
    "transfer-encoding",
    "content-length",
    "content-encoding",  # the client session already decoded the body
    "server",
    "date",
}


# The refusal of an import into a new branch for a project that follows a
# Git repository (the route; the settings and the menu do not offer it).
FOLLOWS_REPOSITORY = (
    "This project follows a Git repository: a font cannot be imported into a new "
    "branch of it. Pull from the repository instead."
)


def _newBranchOf(request) -> str | None:
    """``?branch=`` of an import: the new branch to import into, or None."""
    query = getattr(request, "query", None)
    return query.get("branch") if query is not None else None


def _statusDefinitionsOf(path, branch: str) -> list | None:
    """The status definitions of the font at the head of ``branch``
    (``fontra.sourceStatusFieldDefinitions`` of its custom data), or None.
    Blocking: run in a thread."""
    from .glyphsimport import STATUS_DEFINITIONS

    store = GitRepoStore.open(path)
    try:
        head = store.head(branch)
        if head is None:
            return None
        data = json.loads(store.read_file(head, "font-data.json"))
    except Exception:
        logger.warning("could not read the status definitions of %s", branch, exc_info=True)
        return None
    finally:
        store.close()
    definitions = (data.get("customData") or {}).get(STATUS_DEFINITIONS) if isinstance(data, dict) else None
    return definitions if isinstance(definitions, list) and definitions else None


# How many times an import into the default branch is laid again on a head
# that moved under it (an edit of the open font) before it gives up.
IMPORT_ATTEMPTS = 5


def _importChanges(path, branch: str, files: dict[str, bytes]):
    """``(head, changes)``: what makes the tree of the head of ``branch``
    the imported ``files``; in a thread."""
    store = GitRepoStore.open(path)
    try:
        head = store.head(branch)
        return head, store.import_changes(files, head)
    finally:
        store.close()


def _glyphsCompatibleKeptBy(path, branch: str) -> bool | None:
    """The option GlyphsApp-compatible as the font of ``branch`` keeps it
    (None: it keeps none, or no such branch). For a thread."""
    store = GitRepoStore.open(path)
    try:
        head = store.head(branch)
        return None if head is None else glyphscompat.kept_at(store, head)
    finally:
        store.close()


def _importCommit(path, font, branch: str, message: str, author, attempts: int = IMPORT_ATTEMPTS) -> str:
    """The commit of an import (the whole package), with a repository
    object of its own: blocking, run in a thread. An editor's commit that
    moves the branch meanwhile makes it start again on the new head (the
    import replaces every file anyway)."""
    store = GitRepoStore.open(path)
    try:
        for attempt in range(attempts):
            try:
                return store.import_directory(
                    font, branch=branch, message=message, author=author
                )
            except RefMovedError:
                if attempt == attempts - 1:
                    raise
    finally:
        store.close()


def _cannotChange(access: Access) -> str:
    """Why this font cannot be changed: the accounts service's words if it
    gave some."""
    if access.notice:
        return access.notice["text"]
    return f"{access.role} cannot change this font"


def _refusal(access: Access, capability: str) -> str:
    """The role's own limit, or the accounts service's reason when the role
    would allow it."""
    if access.notice and capability in CAPABILITIES.get(access.role, ()):
        return access.notice["text"]
    if capability in WRITE_DOMAINS and access.can("edit"):
        return refusal(capability)  # the project keeps it to some people
    return f"{access.role} cannot {capability}"


class HiveProjectManagerFactory:
    @staticmethod
    def addArguments(parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "root", type=pathlib.Path, help="Folder of the projects' repositories"
        )
        parser.add_argument(
            "--api",
            default=os.environ.get("HIVE_API_URL", "http://127.0.0.1:8001"),
            help="hive-api's address (default: $HIVE_API_URL or http://127.0.0.1:8001)",
        )
        parser.add_argument(
            "--service-key",
            default=os.environ.get("HIVE_SERVICE_KEY", "dev-service-key"),
            help="shared with hive-api (default: $HIVE_SERVICE_KEY, or hive-api's "
            "development key)",
        )
        parser.add_argument(
            "--issuer",
            default=os.environ.get("HIVE_PUBLIC_URL"),
            help="expected issuer of the access tokens: hive-api's HIVE_PUBLIC_URL",
        )
        parser.add_argument(
            "--no-proxy",
            action="store_true",
            help="do not relay /api/* to hive-api (a reverse proxy does it)",
        )
        parser.add_argument("--commit-delay", type=float, default=2.0, help="seconds")
        addCommitMaxIntervalArgument(parser)

    @staticmethod
    def getProjectManager(arguments: SimpleNamespace) -> HiveProjectManager:
        root = arguments.root.resolve()
        root.mkdir(parents=True, exist_ok=True)
        logger.info("Hive: projects in %s, accounts from %s", root, arguments.api)
        return HiveProjectManager(
            rootPath=root,
            api=HiveApi(arguments.api, arguments.service_key, issuer=arguments.issuer),
            commitDelay=arguments.commit_delay,
            commitMaxInterval=arguments.commit_max_interval,
            proxy=not arguments.no_proxy,
        )


SWEEP_INTERVAL = 15 * 60  # seconds
# How often to ask hive-api which remotes GitHub says moved (webhooks).
REMOTE_POLL_INTERVAL = 60  # seconds


def _isRepoName(repo: str) -> bool:
    return (
        repo.endswith(".git")
        and len(repo) > 4
        and "/" not in repo
        and "\\" not in repo
        and not repo.startswith(".")
    )


def splitIdentifier(identifier: str) -> tuple[str, str | None]:
    """``owner/name@branch`` -> ("owner/name", "branch"); no @: branch None."""
    name, at, branch = identifier.partition("@")
    return name, (branch or None) if at else None


class HiveProjectManager(DevHiveProjectManager):
    def __init__(
        self,
        rootPath: pathlib.Path,
        *,
        api: HiveApi,
        commitDelay: float = 2.0,
        commitMaxInterval: float = 0.0,
        proxy: bool = True,
        remoteAllowLocal: bool = False,
    ):
        super().__init__(
            rootPath,
            commitDelay=commitDelay,
            commitMaxInterval=commitMaxInterval,
            author=SERVER_SIGNATURE,
        )
        self.api = api
        self.directory = api  # accounts are on (the base class checks this)
        self.proxy = proxy
        self._proxySession: aiohttp.ClientSession | None = None
        self._notifying: set[asyncio.Task] = set()
        self._sweepLock = asyncio.Lock()
        self._sweepTask: asyncio.Task | None = None
        # Imports (audit L-1): one at a time per project, a few conversions
        # at once on the whole server, none when the disk runs short.
        self._importing: set[str] = set()
        self._conversions = asyncio.Semaphore(IMPORTS_AT_ONCE)
        self._remoteTask: asyncio.Task | None = None
        # Remote git repositories (GitHub…): credentials from hive-api.
        self.remoteSync = RemoteSync(
            api,
            allowLocal=remoteAllowLocal,
            beforeWrite=self._flushBranch,
            afterWrite=self._branchChangedOnDisk,
            # The first pull of a fresh project moves its default branch
            # through the font open on it (the final reverification's note).
            advance=self.advanceBranch,
        )

    async def aclose(self) -> None:
        if self._sweepTask is not None:
            self._sweepTask.cancel()
        if self._remoteTask is not None:
            self._remoteTask.cancel()
        await super().aclose()
        await self.api.aclose()
        if self._proxySession is not None:
            await self._proxySession.close()

    @property
    def recipeRuns(self) -> HiveApiRunRegistry:
        return HiveApiRunRegistry(self.api)

    # --- identity and roles ---------------------------------------------------

    async def authorize(self, request: web.Request) -> str | None:
        if not _sameOrigin(request):
            return None
        try:
            user = await self.api.userFromAccessToken(
                request.cookies.get(ACCESS_COOKIE)
            )
        except HiveApiUnavailable as error:
            logger.warning("hive-api unavailable: %s", error)
            return None
        token = token_for_uid(user.uid) if user is not None else None
        return markReadOnlyConnection(token, request)

    def accessFor(self, token: str | None, projectName: str) -> Access | None:
        return self.api.cachedAccess(token, projectName)

    async def _accessForView(self, request: web.Request, name: str) -> Access | None:
        try:
            return (await self._projectAccess(request, name)).access
        except web.HTTPException:
            return None

    async def _mayOpen(self, request: web.Request, name: str) -> bool:
        """Whether the requester may read a project, for its pages; the
        accounts service down is said as such (503), not as a refusal."""
        try:
            await self._projectAccess(request, name)
        except web.HTTPNotFound:
            return False
        return True

    async def _projectAccess(self, request: web.Request, name: str) -> ProjectAccess:
        token = await self.authorize(request)
        try:
            projectAccess = await self.api.access(token, name)
        except HiveApiUnavailable as error:
            logger.warning("hive-api unavailable: %s", error)
            raise web.HTTPServiceUnavailable(
                text="The accounts service does not answer."
            )
        if projectAccess is None or not projectAccess.access.can("read"):
            raise web.HTTPNotFound()  # not a member: looks absent
        return projectAccess

    async def _require(
        self, request: web.Request, projectName: str, capability: str
    ) -> Access:
        access = (await self._projectAccess(request, projectName)).access
        if not access.can(capability):
            raise web.HTTPForbidden(text=_refusal(access, capability))
        return access

    async def _defaultBranch(self, request: web.Request, name: str) -> str:
        return (await self._projectAccess(request, name)).defaultBranch

    async def _project(self, request: web.Request, name: str, capability: str):
        projectAccess = await self._projectAccess(request, name)
        if not projectAccess.access.can(capability):
            raise web.HTTPForbidden(text=_refusal(projectAccess.access, capability))
        return self._ensureRepo(projectAccess), projectAccess.access

    # --- repositories -----------------------------------------------------------

    def _repoPathFor(self, projectAccess: ProjectAccess) -> pathlib.Path:
        repo = projectAccess.repo
        if not _isRepoName(repo):
            raise web.HTTPInternalServerError(text="unexpected repository name")
        return self.rootPath / repo

    def _ensureRepo(
        self,
        projectAccess: ProjectAccess,
        font: pathlib.Path | None = None,
        message: str | None = None,
    ) -> pathlib.Path:
        """The project's repository, created the first time with ``font``
        (a .fontra package), or a new font (a source and a glyph set to
        draw, see :func:`importer.newFont`). Built aside, then moved in
        place: never half-made."""
        path = self._repoPathFor(projectAccess)
        if path.is_dir():
            return path
        with tempfile.TemporaryDirectory(dir=self.rootPath, prefix=".new-") as tmp:
            if font is None:
                font = pathlib.Path(tmp) / "font.fontra"
                importer.newFont(font)
                # A font born in Hive keeps no option GlyphsApp-compatible:
                # off by the rule of the fallback (no Glyphs source), and
                # written only by an admin's PUT or by the import that
                # makes a project (lot g3-s5b).
            building = pathlib.Path(tmp) / projectAccess.repo
            store = GitRepoStore.create(building)
            try:
                store.import_directory(
                    font,
                    branch=projectAccess.defaultBranch,
                    message=one_line(message or f"New project {projectAccess.projectId}"),
                    author=projectAccess.access.user.signature,
                )
            finally:
                store.close()
            try:
                building.rename(path)
                logger.info("created %s for %s", path, projectAccess.projectId)
            except OSError:
                if not path.is_dir():  # not just someone faster than us
                    raise
                shutil.rmtree(building, ignore_errors=True)
        return path

    # A project deleted for good in hive-api (from the trash) leaves its
    # repository here: hive-api lists those, and we remove them, at start,
    # every SWEEP_INTERVAL, and when the home page asks (right after a
    # deletion). A repository still open (someone in the editor) waits for
    # the next sweep. The nightly backups keep them for their retention time.

    async def sweepDeletedRepositories(self) -> list[str]:
        async with self._sweepLock:
            try:
                repos = await self.api.deletedRepositories()
            except HiveApiUnavailable as error:
                logger.warning("hive-api unavailable: %s", error)
                return []
            removed = []
            for repo in repos:
                if not isinstance(repo, str) or not _isRepoName(repo):
                    logger.warning("not removing unexpected repository %r", repo)
                    continue
                path = self.rootPath / repo
                if not path.is_dir():
                    continue
                if any(key.startswith(repo + "@") for key in self.fontHandlers):
                    continue  # open: next time
                trash = self.rootPath / f".deleted-{repo[:-4]}"
                shutil.rmtree(trash, ignore_errors=True)
                path.rename(trash)  # gone at once, even if the removal takes time
                await asyncio.to_thread(shutil.rmtree, trash, ignore_errors=True)
                logger.info("removed %s (project deleted)", path)
                removed.append(repo)
            return removed

    async def _sweepPeriodically(self) -> None:
        while True:
            try:
                await self.sweepDeletedRepositories()
            except Exception:  # never stop sweeping
                logger.exception("sweeping deleted repositories")
            await asyncio.sleep(SWEEP_INTERVAL)

    def setupWebRoutes(self, server) -> None:
        super().setupWebRoutes(server)

        async def startSweeping(app):
            self._sweepTask = asyncio.create_task(self._sweepPeriodically())
            self._remoteTask = asyncio.create_task(self._pullMovedPeriodically())

        server.httpApp.on_startup.append(startSweeping)
        server.httpApp.on_response_prepare.append(noFraming)

    # --- remote git repositories ------------------------------------------------
    # The remote and its credentials come from hive-api (/api/internal/remote);
    # the git work is fontra_hive.remote's, run by RemoteSync.

    async def _flushBranch(self, repoPath: pathlib.Path, branch: str) -> None:
        # A font that is closing has committed what waited first (G2-V2).
        backend = await self._openBackend(repoPath, branch)
        if backend is not None:
            backend.flush()  # pending edits go out with the push

    async def _branchChangedOnDisk(self, repoPath: pathlib.Path, branch: str) -> None:
        backend = await self._openBackend(repoPath, branch)
        if backend is not None:
            await backend.check_external_changes()

    async def _pullMovedPeriodically(self) -> None:
        while True:
            await asyncio.sleep(REMOTE_POLL_INTERVAL)
            try:
                await self.remoteSync.pullMoved(
                    lambda repo: self.rootPath / repo if _isRepoName(repo) else None
                )
            except HiveApiUnavailable as error:
                logger.warning("hive-api unavailable: %s", error)
            except Exception:  # never stop
                logger.exception("pulling remotes that moved")

    async def _remoteCall(self, coroutine):
        """Run a RemoteSync call, its refusals as HTTP answers."""
        try:
            return web.json_response(await coroutine)
        except NoRemote:
            raise web.HTTPNotFound(text="This project has no remote repository.")
        except RemoteNotUsable as error:
            return web.json_response(
                {"error": "remote-not-usable", "message": str(error)}, status=409
            )
        except git_remote.RemoteMovedError as error:
            return web.json_response(
                {"error": "remote-moved", "message": str(error)}, status=409
            )
        except git_remote.NotMergedError as error:
            return web.json_response(
                {"error": "not-merged", "message": str(error)}, status=409
            )
        except git_remote.RemoteError as error:
            return web.json_response(
                {"error": "remote", "message": str(error)}, status=502
            )
        except HiveApiUnavailable as error:
            logger.warning("hive-api unavailable: %s", error)
            raise web.HTTPServiceUnavailable(
                text="The accounts service does not answer."
            )

    async def remoteStatusHandler(self, request: web.Request) -> web.Response:
        """Where a branch (``?branch=``, default: the default branch) stands
        against the project's remote: ahead (``pending``), behind
        (``remoteMoved``), last pull not merged (``unmerged``)."""
        projectAccess = await self._projectAccess(request, request.match_info["name"])
        repoPath = self._ensureRepo(projectAccess)
        branch = request.query.get("branch") or projectAccess.defaultBranch
        return await self._remoteCall(
            self.remoteSync.status(repoPath, projectAccess.projectId, branch)
        )

    async def remotePullHandler(self, request: web.Request) -> web.Response:
        """Fetch the remote branch into ``upstream/<branch>`` (designers and
        up: it only adds a branch to merge)."""
        projectAccess = await self._projectAccess(request, request.match_info["name"])
        access = projectAccess.access
        if self.readOnly or not access.can("branch"):
            raise web.HTTPForbidden(text=f"{access.role} cannot pull")
        repoPath = self._ensureRepo(projectAccess)
        return await self._remoteCall(
            self.remoteSync.pull(
                repoPath,
                projectAccess.projectId,
                projectAccess.defaultBranch,
                author=access.user.signature,
                # An empty project takes the repository's font as its own
                # default branch: for who may write it.
                adopt=access.can("editdefault"),
            )
        )

    async def remotePushHandler(self, request: web.Request) -> web.Response:
        """Send the default branch's changes since the last sync as one
        commit (JSON ``{message?}``; default: the latest snapshot's title).
        Managers and admins. Other branches: pull requests, later."""
        projectAccess = await self._projectAccess(request, request.match_info["name"])
        access = projectAccess.access
        if self.readOnly or not access.can("merge"):
            raise web.HTTPForbidden(text=f"{access.role} cannot push")
        text = await request.text()
        try:
            body = json.loads(text) if text.strip() else {}
        except ValueError:
            raise web.HTTPBadRequest(text="Not JSON.")
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(text="Expected a JSON object.")
        branch = (body or {}).get("branch") or projectAccess.defaultBranch
        if branch != projectAccess.defaultBranch:
            raise web.HTTPUnprocessableEntity(
                text="Only the default branch can be pushed for now."
            )
        message = str((body or {}).get("message") or "").strip()[:5000] or None
        repoPath = self._ensureRepo(projectAccess)
        return await self._remoteCall(
            self.remoteSync.push(
                repoPath,
                projectAccess.projectId,
                branch,
                author=access.user.signature,
                message=message,
            )
        )

    async def sweepHandler(self, request: web.Request) -> web.Response:
        if await self.authorize(request) is None:
            raise web.HTTPUnauthorized()
        return web.json_response({"removed": await self.sweepDeletedRepositories()})

    async def repositoryHandler(self, request: web.Request) -> web.Response:
        """Whether the project has its repository yet, without creating it
        (every other route creates it, with an empty font, when missing): a
        project made "from a font" whose import failed has none, and the
        home page offers to import again or start empty rather than letting
        it open on an empty font."""
        projectAccess = await self._projectAccess(request, request.match_info["name"])
        exists = self._repoPathFor(projectAccess).is_dir()
        return web.json_response({"exists": exists})

    async def _projectIfExists(self, request: web.Request, name: str):
        projectAccess = await self._projectAccess(request, name)
        path = self._repoPathFor(projectAccess)
        return (path if path.is_dir() else None), projectAccess.access

    async def importHandler(self, request: web.Request) -> web.Response:
        """Replace a project's font with an uploaded one (multipart field
        ``file``), converted from any format Fontra reads. A new commit:
        the history before it stays. Admins who may change the font.

        ``?branch=<name>``: into a new branch of that name instead, started
        at the head of the default branch (Branches › *Import into a new
        branch…*): the way a ``.glyphs`` comes back from production, to be
        merged in part. The default branch does not change."""
        projectAccess = await self._importAccess(request)
        branch = _newBranchOf(request)
        if branch is not None:
            await self._checkNotFollowingRepository(projectAccess)
            self._checkNewBranch(projectAccess, branch)
        key = projectAccess.repo  # the repository: a rename keeps it
        self._importing.add(key)  # before any await: two requests at once
        try:
            await self._countImport(projectAccess, check=False)
            return await self._import(request, projectAccess)
        finally:
            self._importing.discard(key)

    async def importCheckHandler(self, request: web.Request) -> web.Response:
        """Would an import go now? Asked by the page before it sends the file:
        a refusal sent while hundreds of MB are still on their way often
        reaches the browser as a broken connection, without its text."""
        projectAccess = await self._importAccess(request)
        if _newBranchOf(request) is not None:
            await self._checkNotFollowingRepository(projectAccess)
        await self._countImport(projectAccess, check=True)
        return web.json_response({"ok": True})

    async def _mayImport(self, request: web.Request, access: Access | None) -> bool:
        """The Branches menu's *Import into a new branch…*: admins who may
        edit, on a project that does not follow a Git repository (as the
        project's settings, which do not offer it there). Unknown (hive-api
        down): not offered."""
        if access is None or self.readOnly or not access.can("administer") or not access.can("edit"):
            return False
        projectAccess = await self._projectAccess(request, request.match_info["name"])
        try:
            return not await self._followsRepository(projectAccess)
        except HiveApiUnavailable as error:
            logger.warning("hive-api unavailable: %s", error)
            return False

    async def _followsRepository(self, projectAccess: ProjectAccess) -> bool:
        """Whether the project is connected to a Git repository (one that
        cannot be used now counts: it is still the project's)."""
        remote = getattr(self.api, "remote", None)
        if remote is None:  # an accounts service without repositories
            return False
        try:
            return await remote(projectAccess.projectId) is not None
        except RemoteNotUsable:
            return True

    async def _checkNotFollowingRepository(self, projectAccess: ProjectAccess) -> None:
        """An import into a new branch is refused for a project that follows
        a Git repository: the project's settings and the Branches menu do
        not offer it, the route says why (D10 of the Glyphs export, G2)."""
        try:
            follows = await self._followsRepository(projectAccess)
        except HiveApiUnavailable as error:
            logger.warning("hive-api unavailable: %s", error)
            raise web.HTTPServiceUnavailable(text="The accounts service does not answer.")
        if follows:
            raise web.HTTPForbidden(text=FOLLOWS_REPOSITORY)

    def _checkNewBranch(self, projectAccess: ProjectAccess, branch: str) -> None:
        """Before an upload into a new branch is read: the project has a
        font, the name is free and acceptable."""
        if self.readOnly:
            raise web.HTTPForbidden(text="read-only server")
        path = self._repoPathFor(projectAccess)
        if not path.is_dir():
            raise web.HTTPNotFound(text="This project has no font yet: import it first.")
        branch = branch.strip()
        store = GitRepoStore.open(path)
        try:
            if branch in store.branches():
                raise web.HTTPConflict(text=f"There is already a branch {branch!r}.")
            error = store.branch_name_error(branch)
        finally:
            store.close()
        if error:
            raise web.HTTPBadRequest(text=error)

    async def _importAccess(self, request: web.Request) -> ProjectAccess:
        """Who may import now, and where: refusals before the upload is read
        (audit L-1: one import at a time per project, disk kept free)."""
        projectAccess = await self._projectAccess(request, request.match_info["name"])
        if not projectAccess.access.can("administer"):
            raise web.HTTPForbidden(
                text="Only the admins of a project can import a font."
            )
        if not projectAccess.access.can("edit"):
            raise web.HTTPForbidden(text=_cannotChange(projectAccess.access))
        if projectAccess.repo in self._importing:
            raise web.HTTPConflict(
                text="An import is already running for this project: wait for it."
            )
        if shutil.disk_usage(self.rootPath).free < minFreeDisk():
            logger.error("import refused: %s is short of space", self.rootPath)
            raise web.HTTPInsufficientStorage(
                text="The server is short of space for now: try again later."
            )
        return projectAccess

    async def _countImport(self, projectAccess: ProjectAccess, *, check: bool) -> None:
        """The account's imports a day, counted by hive-api (``check``: only
        asked, not counted)."""
        user = projectAccess.access.user
        if not user.uid:
            return
        try:
            refused = await self.api.importStarted(
                user.uid, projectAccess.projectId, check=check
            )
        except HiveApiUnavailable:
            raise web.HTTPServiceUnavailable(text="Hive is not answering: try again.")
        if refused:
            status, text = refused
            if status == 429:
                raise web.HTTPTooManyRequests(text=text)
            raise web.HTTPForbidden(text=text)

    async def _import(self, request: web.Request, projectAccess) -> web.Response:
        reader = await request.multipart()
        part = await reader.next()
        while part is not None and part.name != "file":
            part = await reader.next()
        if part is None or not part.filename:
            raise web.HTTPBadRequest(text="Choose a font file.")
        filename = pathlib.PurePath(part.filename).name
        with tempfile.TemporaryDirectory(dir=self.rootPath, prefix=".import-") as tmp:
            work = pathlib.Path(tmp)
            upload = work / "upload"
            size = 0
            with open(upload, "wb") as out:
                while chunk := await part.read_chunk(1 << 20):
                    size += len(chunk)
                    if size > importer.MAX_UPLOAD:
                        raise web.HTTPRequestEntityTooLarge(
                            max_size=importer.MAX_UPLOAD, actual_size=size
                        )
                    out.write(chunk)
            # What the person is told besides (the font imported, not all of
            # it: the pass of a Glyphs import that did not go through…).
            warnings: list[str] = []
            # The status definitions the project has (its default branch, its
            # pending edits committed first): a Glyphs import keeps them as
            # they are, so a merge of it does not change what the statuses
            # of the project's glyphs mean.
            extra = {}
            path = self._repoPathFor(projectAccess)
            if path.is_dir():
                await self.flushBranch(path, projectAccess.defaultBranch)
                definitions = await asyncio.to_thread(
                    _statusDefinitionsOf, path, projectAccess.defaultBranch
                )
                if definitions:
                    extra["statusDefinitions"] = definitions
            try:
                async with self._conversions:
                    font = await asyncio.to_thread(
                        importer.convertToFontra, upload, filename, work, warnings, **extra
                    )
            except importer.ImportError_ as error:
                raise web.HTTPUnprocessableEntity(text=str(error))
            told = {"warnings": warnings} if warnings else {}
            message = one_line(f"Import {filename}")
            author = projectAccess.access.user.signature
            path = self._repoPathFor(projectAccess)
            branch = _newBranchOf(request)
            # GlyphsApp-compatible (lot g3-s5, g3-s5b): a project made by
            # the import of a .glyphs has it; an import into a project (a
            # new branch, the default branch) keeps the project's as its
            # default branch keeps it, and writes nothing for a project
            # that keeps none (the rule of the fallback reads it).
            if path.is_dir():
                on = await asyncio.to_thread(
                    _glyphsCompatibleKeptBy, path, projectAccess.defaultBranch
                )
            else:
                on = await asyncio.to_thread(glyphscompat.package_on, font)
            await asyncio.to_thread(glyphscompat.stamp_package, font, on)
            if branch is not None:
                if not path.is_dir():
                    raise web.HTTPNotFound(
                        text="This project has no font yet: import it first."
                    )
                # The commit off the event loop (audit G1-6): a large font
                # and its Glyphs source take seconds to read, hash and
                # compress, and every editor of the server would wait.
                await self.flushBranch(path, projectAccess.defaultBranch)
                done = await asyncio.to_thread(
                    self.importIntoNewBranch,
                    path,
                    projectAccess.access,
                    projectAccess.defaultBranch,
                    branch,
                    font,
                    filename=filename,
                )
                return web.json_response({**done, **told})
            if not path.is_dir():
                await asyncio.to_thread(self._ensureRepo, projectAccess, font, message)
                store = GitRepoStore.open(path)
                try:
                    head = store.head(projectAccess.defaultBranch)
                finally:
                    store.close()
                return web.json_response({"head": head, "created": True, **told})
            head = await self._importIntoTheDefaultBranch(
                path, projectAccess.defaultBranch, font, message, author
            )
        return web.json_response({"head": head, "created": False, **told})

    async def _importIntoTheDefaultBranch(self, path, branch, font, message, author) -> str:
        """The commit of an import into the default branch. With the font
        open on it: by its backend (:meth:`GitFontraBackend.commit_on_top`),
        after what waits there (pending edits first: they stay in the
        history), on the head the import was laid on; an edit made during
        the import is committed first, and the import laid again on top of
        it, never undone by it (the final reverification's note). Else in a
        thread (audit G1-6), with a repository object of its own."""
        files = None
        for attempt in range(IMPORT_ATTEMPTS):
            backend = await self._openBackend(path, branch)
            if backend is None:
                return await asyncio.to_thread(
                    _importCommit, path, font, branch, message, author
                )
            await backend.commit_in_background()
            if files is None:
                files = await asyncio.to_thread(directory_files, font)
            head, changes = await asyncio.to_thread(_importChanges, path, branch, files)
            try:
                return await backend.commit_on_top(
                    changes, message=message, author=author, expected_head=head
                )
            except RefMovedError:
                continue  # an edit went first: laid again on the new head
        raise web.HTTPConflict(text="The branch kept moving. Try again.")

    # --- Fontra's project manager protocol --------------------------------------

    async def projectAvailable(self, projectIdentifier: str, token: str) -> bool:
        name, branch = splitIdentifier(projectIdentifier)
        token, _ = splitReadOnlyMark(token)  # the connection keeps its mark
        try:
            projectAccess = await self.api.access(token, name)
        except HiveApiUnavailable:
            return False
        if projectAccess is None:
            return False
        repoPath = self._ensureRepo(projectAccess)
        store = GitRepoStore.open(repoPath)
        try:
            return store.head(branch or projectAccess.defaultBranch) is not None
        finally:
            store.close()

    async def getProjectList(self, token: str) -> list[str]:
        try:
            projects = await self.api.projects(token)
        except HiveApiUnavailable as error:
            logger.warning("hive-api unavailable: %s", error)
            return []
        result = []
        for project in projects:
            result.append(project["id"])
            repoPath = self.rootPath / project["repo"]
            if not repoPath.is_dir():
                continue  # created when first opened
            store = GitRepoStore.open(repoPath)
            try:
                default = project.get("defaultBranch", DEFAULT_BRANCH)
                result.extend(
                    f"{project['id']}@{b}" for b in store.branches() if b != default
                )
            finally:
                store.close()
        return result

    async def getRemoteSubject(
        self, projectIdentifier: str, token: str, readOnly: bool = False
    ) -> FontHandler | None:
        name, branch = splitIdentifier(projectIdentifier)
        token, _ = splitReadOnlyMark(token)  # the connection keeps its mark
        try:
            projectAccess = await self.api.access(token, name)
        except HiveApiUnavailable as error:
            logger.warning("hive-api unavailable: %s", error)
            return None
        if projectAccess is None:
            return None  # not a member: the connection is refused
        branch = branch or projectAccess.defaultBranch
        projectId = projectAccess.projectId
        return await self._openFontHandler(
            self._ensureRepo(projectAccess),
            branch,
            identifier=f"{projectId}@{branch}",
            accessForToken=lambda token: self.api.cachedAccess(token, projectId),
            readOnly=readOnly,
            defaultBranch=projectAccess.defaultBranch,
        )

    # --- pages ---------------------------------------------------------------------

    def webRoutes(self) -> list:
        routes = [
            web.get("/hive/logout", self.logoutPageHandler),
            *(web.get(path, self.accountPageHandler) for path in ACCOUNT_PAGES),
            web.post("/api/hive/projects/{name}/import", self.importHandler),
            web.get("/api/hive/projects/{name}/import/check", self.importCheckHandler),
            web.get("/api/hive/projects/{name}/repository", self.repositoryHandler),
            web.post("/api/hive/sweep-deleted", self.sweepHandler),
            web.get("/api/hive/projects/{name}/remote", self.remoteStatusHandler),
            web.post("/api/hive/projects/{name}/remote/pull", self.remotePullHandler),
            web.post("/api/hive/projects/{name}/remote/push", self.remotePushHandler),
            *self.projectRoutes(),
        ]
        if self.proxy:
            routes.append(web.route("*", RELAYED_API_PATH, self.apiProxyHandler))
        return routes

    def accountFile(self, name: str) -> str:
        return (
            resources.files("fontra_hive")
            .joinpath("client", "account", name)
            .read_text(encoding="utf-8")
        )

    def landingPage(self) -> str:
        """The page of a visitor who is not signed in: the deployment's own
        landing when $HIVE_LANDING_FILE names one (fontrahive.com's is in
        hive-api, deploy/site/landing.html, with the same sign-in and waiting
        list elements), otherwise the plug-in's plain sign-in page."""
        landing = os.environ.get("HIVE_LANDING_FILE", "")
        if landing:
            try:
                return pathlib.Path(landing).read_text(encoding="utf-8")
            except OSError as error:
                logger.warning(
                    "HIVE_LANDING_FILE unreadable, sign-in page instead: %s", error
                )
        return self.accountFile("login.html")

    async def rootDocumentHandler(self, request: web.Request) -> web.Response:
        """Signed in: Hive's home (projects, organizations, profile);
        otherwise the landing or the sign-in page."""
        if await self.authorize(request) is None:
            return _htmlResponse(self.landingPage())
        return _htmlResponse(self.accountFile("home.html"))

    async def accountPageHandler(self, request: web.Request) -> web.Response:
        return _htmlResponse(self.accountFile(ACCOUNT_PAGES[request.path]))

    async def logoutPageHandler(self, request: web.Request) -> web.Response:
        return _htmlResponse(self.accountFile("logout.html"))

    async def meHandler(self, request: web.Request) -> web.Response:
        user = self.api.user(await self.authorize(request))
        if user is None:
            raise web.HTTPUnauthorized()
        return web.json_response(
            {
                "user": {"username": user.username, "name": user.name, "email": ""},
                "accounts": True,
                # The Share dialog and the account pages talk to hive-api.
                "source": "hive-api",
            }
        )

    async def membersHandler(self, request: web.Request) -> web.Response:
        raise web.HTTPNotFound(text="members are managed by hive-api: /api/projects/…")

    # --- merge presets: kept by hive-api -------------------------------------------

    async def projectMergePresets(self, request: web.Request, name: str) -> list[dict]:
        projectId = (await self._projectAccess(request, name)).projectId
        return await self.api.mergePresets(projectId)

    async def projectMergePreset(
        self, request: web.Request, name: str, presetId: str, version: int | None
    ) -> dict | None:
        projectId = (await self._projectAccess(request, name)).projectId
        return await self.api.mergePreset(projectId, presetId, version)

    async def projectMembers(self, name: str) -> list[dict]:
        try:
            return await self.api.members(name)
        except HiveApiUnavailable as error:
            logger.warning("hive-api unavailable: %s", error)
            return []

    def sendNotifications(self, name: str, events: list[dict]) -> None:
        """Without waiting: the comment is in git, whatever hive-api says.
        If it is away, the notification is lost, not the comment."""
        if not events:
            return

        async def send() -> None:
            try:
                await self.api.notify(name, events)
            except (HiveApiUnavailable, asyncio.TimeoutError) as error:
                logger.warning("notifications of %s not sent: %s", name, error)

        task = asyncio.create_task(send())
        self._notifying.add(task)  # the event loop keeps only a weak reference
        task.add_done_callback(self._notifying.discard)

    async def setMemberHandler(self, request: web.Request) -> web.Response:
        raise web.HTTPNotFound(text="members are managed by hive-api: /api/projects/…")

    # --- relay to hive-api ----------------------------------------------------------

    async def apiProxyHandler(self, request: web.Request) -> web.StreamResponse:
        path = request.match_info["path"]
        first = path.split("/", 1)[0]
        if first in ("hive", "internal"):
            # Ours (a route that did not match), or hive-api's internal
            # routes, which are for this server only.
            raise web.HTTPNotFound()
        if self._proxySession is None:
            self._proxySession = aiohttp.ClientSession(
                # Never keep cookies between requests: they are each browser's.
                cookie_jar=aiohttp.DummyCookieJar(),
                auto_decompress=True,
                timeout=aiohttp.ClientTimeout(total=60),
            )
        headers = {
            k: v
            for k, v in request.headers.items()
            if k.lower() not in _SKIP_REQUEST_HEADERS
        }
        headers["Host"] = request.host
        headers["X-Forwarded-Host"] = request.host
        headers["X-Forwarded-Proto"] = request.scheme
        forwarded = request.headers.get("X-Forwarded-For")
        remote = request.remote or ""
        headers["X-Forwarded-For"] = f"{forwarded}, {remote}" if forwarded else remote
        url = self.api.url + request.rel_url.raw_path_qs
        try:
            async with self._proxySession.request(
                request.method,
                url,
                headers=headers,
                data=await request.read() if request.body_exists else None,
                allow_redirects=False,
            ) as upstream:
                body = await upstream.read()
                responseHeaders = CIMultiDict(
                    (k, v)
                    for k, v in upstream.headers.items()
                    if k.lower() not in _SKIP_RESPONSE_HEADERS
                )
                return web.Response(
                    status=upstream.status, body=body, headers=responseHeaders
                )
        except aiohttp.ClientError as error:
            logger.warning("hive-api unavailable: %s", error)
            raise web.HTTPBadGateway(text="The accounts service does not answer.")
