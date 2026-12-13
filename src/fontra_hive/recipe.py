"""Recipe actions that read and write Hive projects, ``hive-read`` and
``hive-write``, and deliver files, ``hive-artifact``.

They are ``fontra-workflow`` actions like any other (registered through the
``fontra.workflow.actions`` entry point), but they need to know who runs the
recipe and where the projects are. A runner provides that with
:func:`hiveRecipeContext`, after checking the recipe's access::

    context = HiveRecipeContext(
        resolver=projectResolverFor(projectManager, token), recipe="build-latin"
    )
    await requireRecipeAccess(config, context)  # every cited project, first
    with hiveRecipeContext(context):
        async with Workflow(config=config).endPoints() as endPoints:
            for output in endPoints.outputs:
                await output.process(workDir)
    context.reads, context.writes  # repository uid and commit of each

* ``project`` names a Hive project with a :class:`HiveProjectRef`:
  ``owner/name``, ``owner/name@ref``, or the uid of its repository
  (``<uid>`` or ``<uid>@ref``, what survives a rename); ``name`` alone on a
  development server. Its JSON schema has ``"format": "hive-project"``, so
  that tools tell it from any string.
* ``hive-read`` (input): ``project`` and ``ref`` (a branch, tag or full
  commit id; the default branch when not given). It resolves the ref to a
  commit, exposes it (``commit``, ``repository``) and yields a read-only
  :class:`GitFontraBackend` on it. The person must be able to read the
  project. Several ``hive-read`` steps on several projects are the normal
  case; each project is checked on its own.
* ``hive-write`` (output): ``project``, ``branch`` (``workflow/<recipe>`` by
  default), ``message``. It commits the whole font to that branch,
  attributed to the person, with a ``Hive-Recipe: <recipe>`` trailer. It
  never writes to the project's default branch: the result is merged from
  the branches panel. It knows nothing of remote repositories: the branch is
  a local branch like any other, which the existing synchronisation takes
  up once merged. The person needs ``edit``, and ``branch`` when the branch
  does not exist yet.
* ``hive-artifact`` (output): ``format`` (``ttf``, ``woff2``, ``otf``,
  ``fontra``, ``designspace``, ``glyphs`` for a project read whole whose
  version has its Glyphs source) and ``name``, which is not a path: it is made
  safe, and the runner chooses the place (``output.process(artifactsDir)``).
  Fonts are built by :mod:`fontra_hive.export`, the Download panel's code.
  The artifact belongs to the run: name, format, size and SHA-256 are in
  ``context.artifacts``.

Who may do what is decided where the Hive routes decide it: the project
manager's directory in development, hive-api in production
(``/api/internal/access``; a repository uid is looked up among the person's
projects, ``/api/internal/projects``). :func:`checkRecipeAccess` asks it for
every project a recipe cites, and checks every ref, before anything is read;
the actions refuse to run in a context that was not checked, and ask again
when they run.

:func:`hivePolicy` is what a recipe run on a Hive server may not do: no
``fontra-read`` nor ``fontra-write`` (no files of the server), no
``compile-*`` output (they write where they are told: fonts are built with
``hive-artifact``), no absolute path nor ``..``, every placeholder declared, and no literal project in a
recipe marked shareable. :func:`validateHiveRecipe` applies it (it needs the
``fontra-workflow-ui`` package).
"""

from __future__ import annotations

import contextvars
import hashlib
import logging
import pathlib
import re
import shutil
import tempfile
import time
from collections.abc import Callable, Mapping
from contextlib import aclosing, asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator, Iterator, Literal, Protocol

from fontra.backends.copy import copyFont
from fontra.backends.fontra import FontraBackend
from fontra.backends.null import NullBackend
from fontra.core.protocols import ReadableFontBackend
from fontra.workflow.actions import (
    ActionError,
    OutputProcessorProtocol,
    registerInputAction,
    registerOutputAction,
)

from . import fontdiff
from .access import Access
from .branchaccess import branchRefusal, isDefaultBranch
from .backend_git import GitFontraBackend
from .gitstore import (
    DEFAULT_BRANCH,
    FOLLOWS_REMOTE,
    SERVER_SIGNATURE,
    GitRepoStore,
    Signature,
    follows_remote,
    glyphs_trailer,
    one_line,
)
from .writedomains import refusal, too_far_behind

logger = logging.getLogger(__name__)

HIVE_RECIPE_TRAILER = "Hive-Recipe"
RECIPE_BRANCH_PREFIX = "workflow/"
# Commits touching more glyphs than this carry no Hive-Glyphs trailer (the
# history then finds the glyphs by comparing trees).
MAX_GLYPHS_IN_TRAILER = 200

HIVE_DENIED_ACTIONS = frozenset(
    {
        "fontra-read",
        "fontra-write",
        "compile-fontc",
        "compile-fontmake",
        "compile-varc",
    }
)
HIVE_PROJECT_FORMAT = "hive-project"


# --- naming a project -----------------------------------------------------------

_UID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_NAME_PART = re.compile(r"^[^/@\s]+$")
_DEV_NAME = re.compile(r"^[^/@]+$")  # a folder on a development server


class HiveProjectRef(str):
    """A Hive project, as a recipe names it: ``owner/name``, the uid of its
    repository, or ``name`` alone (development server), each optionally
    followed by ``@ref``. The string is kept as written; the parts are
    attributes."""

    __json_schema__ = {
        "type": "string",
        "format": HIVE_PROJECT_FORMAT,
        "pattern": r"^[^/@\s]+(/[^/@\s]+)?(@\S+)?$",
    }

    kind: str  # "path" (owner/name), "uid" or "name"
    project: str  # the part before "@"
    ref: str | None

    def __new__(cls, value):
        if isinstance(value, HiveProjectRef):
            return value
        if not isinstance(value, str):
            raise ActionError(f"a project is a string, got {value!r}")
        self = super().__new__(cls, value)
        base, at, ref = value.strip().partition("@")
        if at and not ref:
            raise ActionError(f"no ref after '@' in {value!r}")
        parts = base.split("/")
        if len(parts) == 1:
            valid = _DEV_NAME.match(base) is not None
        else:
            valid = len(parts) == 2 and all(_NAME_PART.match(part) for part in parts)
        if not valid:
            raise ActionError(
                f"not a project: {value!r} (owner/name, a repository uid, "
                "or name on a development server)"
            )
        if len(parts) == 2:
            self.kind = "path"
        elif _UID.match(base):
            self.kind = "uid"
            base = base.lower()
        else:
            self.kind = "name"
        self.project = base
        self.ref = ref or None
        return self

    def withRef(self, ref: str | None) -> str | None:
        """The ref to read: ``ref`` (the step's argument) or the one after
        ``@``; both, only if they agree."""
        if ref is not None and self.ref is not None and ref != self.ref:
            raise ActionError(f"two refs for {self.project}: {self.ref!r} and {ref!r}")
        return ref if ref is not None else self.ref


# --- who runs the recipe, and where the projects are ---------------------------


@dataclass(frozen=True)
class HiveProject:
    repository: str  # the repository's uid ("<uid>" of "<uid>.git"; the name in dev)
    path: str  # "owner/name" (Hive) or "name" (development), for messages
    repoPath: pathlib.Path
    defaultBranch: str
    access: Access | None  # None: a development server without accounts

    def can(self, capability: str) -> bool:
        return self.access is None or self.access.can(capability)

    @property
    def role(self) -> str:
        return self.access.role if self.access is not None else "admin"

    def author(self, fallback: Signature) -> Signature:
        return self.access.user.signature if self.access is not None else fallback


class ProjectResolver(Protocol):
    async def resolve(self, ref: HiveProjectRef) -> HiveProject | None:
        """The project and the person's access to it; None when it does not
        exist or the person cannot read it (both look the same)."""

    async def advance(
        self, ref: HiveProjectRef, branch: str, base: str, commit: str
    ) -> str | None:
        """Move ``branch`` of the project from ``base`` to ``commit`` (made
        on ``base`` by ``hive-write``), through the font open on it, after
        what waits there (audit G2-F2). None: done; else the head the branch
        has moved to (nothing moved: write again on it)."""


async def _advanceBranch(
    resolver, manager, ref: HiveProjectRef, branch: str, base: str, commit: str
) -> str | None:
    """:meth:`ProjectResolver.advance` on the server: the checks of
    ``hive-write`` again (the person may edit, the branch is not the
    default one, not kept from them), then the manager moves the branch."""
    project = await resolver.resolve(ref)
    if project is None:
        raise ActionError(f"hive-write: no project {ref.project!r}")
    if not project.can("edit"):
        raise ActionError(f"hive-write: {project.role} cannot edit {ref.project!r}")
    # Whatever its case, as the rest of Hive (the final reverification's
    # note: ``Main`` is the file of ``main`` on a disk that ignores case).
    if follows_remote(branch) or isDefaultBranch(branch, project.defaultBranch):
        raise ActionError(f"hive-write: never writes to {branch!r}")
    store = GitRepoStore.open(project.repoPath)
    try:
        kept = _branchKept(store, project, branch)
    finally:
        store.close()
    if kept:
        raise ActionError(f"hive-write: {kept}")
    return await manager.advanceBranch(project.repoPath, branch, base, commit)


def _repositoryUid(repoPath: pathlib.Path) -> str:
    name = repoPath.name
    return name[: -len(".git")] if name.endswith(".git") else name


class DevProjectResolver:
    """``fontra hive-dev``: the manager's repositories (``Name.git``, whose
    uid is the name) and its directory of users, as for its routes."""

    def __init__(self, manager, token: str | None):
        self.manager = manager
        self.token = token

    async def resolve(self, ref: HiveProjectRef) -> HiveProject | None:
        if ref.kind == "path":
            return None  # no owners in development
        name = ref.project
        repoPath = self.manager._repoPath(name)
        if repoPath is None:
            return None
        access = None
        if self.manager.directory is not None:
            access = self.manager.accessFor(self.token, name)
            if access is None or not access.can("read"):
                return None
        return HiveProject(
            _repositoryUid(repoPath), name, repoPath, DEFAULT_BRANCH, access
        )

    async def advance(self, ref, branch, base, commit) -> str | None:
        return await _advanceBranch(self, self.manager, ref, branch, base, commit)


class HiveApiProjectResolver:
    """``fontra hive``: roles and repositories from hive-api, fresh
    (``/api/internal/access``), as for the Hive routes."""

    def __init__(self, manager, token: str | None):
        self.manager = manager
        self.token = token

    async def resolve(self, ref: HiveProjectRef) -> HiveProject | None:
        api = self.manager.api
        try:
            path = ref.project if ref.kind == "path" else None
            if ref.kind == "uid":
                # Only the person's own projects can be found by uid.
                for entry in await api.projects(self.token):
                    if str(entry.get("uid", "")).lower() == ref.project:
                        path = entry.get("id")
                        break
            if not path:
                return None
            projectAccess = await api.access(self.token, path)
        except ActionError:
            raise
        except Exception as error:  # HiveApiUnavailable, or the network
            raise ActionError(
                f"cannot check access to {ref.project}: {error}"
            ) from error
        if projectAccess is None or not projectAccess.access.can("read"):
            return None
        repoPath = self.manager._ensureRepo(projectAccess)
        if ref.kind == "uid" and _repositoryUid(repoPath).lower() != ref.project:
            return None
        return HiveProject(
            _repositoryUid(repoPath),
            projectAccess.projectId,
            repoPath,
            projectAccess.defaultBranch,
            projectAccess.access,
        )

    async def advance(self, ref, branch, base, commit) -> str | None:
        return await _advanceBranch(self, self.manager, ref, branch, base, commit)


def projectResolverFor(manager, token: str | None) -> ProjectResolver:
    if getattr(manager, "api", None) is not None:
        return HiveApiProjectResolver(manager, token)
    return DevProjectResolver(manager, token)


@dataclass(frozen=True)
class ReadRecord:
    repository: str  # the repository's uid: what identifies the input
    commit: str  # the commit read
    ref: str  # as the recipe gave it (or the default branch)
    project: str  # owner/name at the time, for people


@dataclass(frozen=True)
class WriteRecord:
    repository: str
    branch: str
    commit: str | None  # None: nothing changed, no commit
    created: bool  # the branch was created
    project: str
    size: int = 0  # bytes committed


@dataclass(frozen=True)
class ArtifactRecord:
    name: str  # the file's name, what identifies it in the run
    format: str
    size: int
    sha256: str


class OutputLimitExceeded(ActionError):
    """The run's outputs together are larger than the run may produce."""


@dataclass
class HiveRecipeContext:
    resolver: ProjectResolver
    recipe: str  # the recipe's name: default branch, trailer, messages
    fallbackAuthor: Signature = SERVER_SIGNATURE
    # Set by checkRecipeAccess() when every cited project and ref is fine.
    checked: bool = False
    # Provenance: what this run read and wrote, in order.
    reads: list[ReadRecord] = field(default_factory=list)
    writes: list[WriteRecord] = field(default_factory=list)
    artifacts: list[ArtifactRecord] = field(default_factory=list)
    # Measured for every run; bounded when the runner gives a limit.
    outputBytes: int = 0
    outputLimit: int | None = None
    # hive-read refuses a project whose feature code includes files from
    # elsewhere: the filters of a recipe would follow those includes.
    checkFeatures: bool = True
    # The runner's way to tell the server what a build is doing (export.build).
    notify: Callable[[dict], None] | None = None

    def addOutput(self, size: int) -> None:
        """Count ``size`` bytes of outputs, before they are kept."""
        self.outputBytes += size
        if self.outputLimit is not None and self.outputBytes > self.outputLimit:
            raise OutputLimitExceeded(
                f"the outputs are larger than the {self.outputLimit} bytes "
                "this run may produce"
            )


_context: contextvars.ContextVar[HiveRecipeContext | None] = contextvars.ContextVar(
    "fontra_hive_recipe_context", default=None
)


@contextmanager
def hiveRecipeContext(context: HiveRecipeContext) -> Iterator[HiveRecipeContext]:
    token = _context.set(context)
    try:
        yield context
    finally:
        _context.reset(token)


def currentContext(actionName: str) -> HiveRecipeContext:
    context = _context.get()
    if context is None:
        raise ActionError(
            f"{actionName}: only available in recipes run by a Fontra Hive server"
        )
    if not context.checked:
        raise ActionError(
            f"{actionName}: the recipe's access was not checked before running"
        )
    return context


async def _resolve(context, actionName, ref: HiveProjectRef, capability) -> HiveProject:
    hiveProject = await context.resolver.resolve(ref)
    if hiveProject is None:
        raise ActionError(f"{actionName}: no project {ref.project!r}")
    if not hiveProject.can(capability):
        raise ActionError(
            f"{actionName}: {hiveProject.role} cannot {capability} {ref.project!r}"
        )
    return hiveProject


def _resolveCommit(store: GitRepoStore, ref: str, project: str) -> str:
    try:
        sha = store.resolve_commit(ref)
    except Exception:
        raise ActionError(
            f"hive-read: nothing called {ref!r} in {project!r} "
            "(a branch, a tag or a full commit id)"
        )
    return sha


# --- hive-read -------------------------------------------------------------------


@registerInputAction("hive-read")
@dataclass(kw_only=True)
class HiveRead:
    """Read a Hive project, as it is at a branch, a tag or a commit.

    Arguments:
        project: The project: owner/name, or the uid of its repository (name
          alone on a development server); "@ref" after it is short for ref.
        ref: A branch, a tag or a full commit id; the project's default
          branch when not given.
    """

    project: HiveProjectRef
    ref: str | None = None
    # Once read: the repository's uid and the commit the ref resolved to.
    repository: str | None = field(init=False, default=None)
    commit: str | None = field(init=False, default=None)

    def __post_init__(self):
        self.project = HiveProjectRef(self.project)
        self.project.withRef(self.ref)  # refuse two different refs now

    async def resolveCommit(
        self, context: HiveRecipeContext
    ) -> tuple[HiveProject, str, str]:
        """(project, ref, commit), with the person's read access checked."""
        hiveProject = await _resolve(context, "hive-read", self.project, "read")
        ref = self.project.withRef(self.ref) or hiveProject.defaultBranch
        store = GitRepoStore.open(hiveProject.repoPath)
        try:
            return hiveProject, ref, _resolveCommit(store, ref, hiveProject.path)
        finally:
            store.close()

    @asynccontextmanager
    async def prepare(self) -> AsyncGenerator[ReadableFontBackend, None]:
        context = currentContext("hive-read")
        hiveProject, ref, sha = await self.resolveCommit(context)
        self.repository, self.commit = hiveProject.repository, sha
        store = GitRepoStore.open(hiveProject.repoPath)
        try:
            backend = GitFontraBackend(store, hiveProject.defaultBranch, commit=sha)
            if context.checkFeatures:
                from .export import check_feature_includes

                try:
                    check_feature_includes((await backend.getFeatures()).text)
                except BaseException:
                    await backend.aclose()
                    raise
            context.reads.append(
                ReadRecord(hiveProject.repository, sha, ref, hiveProject.path)
            )
            try:
                yield backend
            finally:
                await backend.aclose()
        finally:
            store.close()


# --- hive-write ------------------------------------------------------------------


# How many times hive-write writes the font again on a branch that moved
# (what waited in its open font went first; audit G2-F2).
WRITE_ATTEMPTS = 3


@registerOutputAction("hive-write")
@dataclass(kw_only=True)
class HiveWrite:
    """Commit the font to a branch of a Hive project, never its default
    branch: the result is merged from the branches panel.

    Arguments:
        project: The project: owner/name, or the uid of its repository (name
          alone on a development server).
        branch: The branch to write to, created from the default branch when
          it does not exist; workflow/<recipe name> when not given. A
          branch kept to some people is written only by them, its maker,
          managers and admins.
        message: The commit message; "Recipe <recipe name>" when not given.

    Beyond the glyph, it writes only what the person may write: what the
    default branch already holds excepted. When what goes beyond the glyph
    has changed 200 times or more on the default branch since the branch
    last copied it, the copy counts as a write (font settings, kerning or
    plug-in data): ask a manager.
    """

    project: HiveProjectRef
    branch: str | None = None
    message: str | None = None
    input: ReadableFontBackend = field(init=False, default=NullBackend())
    # Once written: the repository's uid and the new commit (None: no change).
    repository: str | None = field(init=False, default=None)
    commit: str | None = field(init=False, default=None)

    def __post_init__(self):
        self.project = HiveProjectRef(self.project)
        if self.project.ref is not None:
            raise ActionError("hive-write: give the branch with 'branch', not '@'")

    def branchFor(self, recipe: str) -> str:
        return self.branch or RECIPE_BRANCH_PREFIX + recipe

    @asynccontextmanager
    async def connect(
        self, input: ReadableFontBackend
    ) -> AsyncGenerator[OutputProcessorProtocol, None]:
        self.input = input
        try:
            yield self
        finally:
            self.input = NullBackend()
            await input.aclose()

    async def process(
        self, outputDir: Any = None, *, continueOnError: bool = False
    ) -> None:
        context = currentContext("hive-write")
        hiveProject = await _resolve(context, "hive-write", self.project, "edit")
        branch = self.branchFor(context.recipe)
        if follows_remote(branch):
            raise ActionError(f"hive-write: {FOLLOWS_REMOTE}")
        if isDefaultBranch(branch, hiveProject.defaultBranch):
            raise ActionError(
                f"hive-write: never writes to the default branch ({branch}); "
                "write to another branch and merge it from the branches panel"
            )

        files = await self._fontFiles(continueOnError)

        store = GitRepoStore.open(hiveProject.repoPath)
        try:
            head = store.head(branch)
            created = head is None
            kept = _branchKept(store, hiveProject, branch) if not created else None
            if kept:
                raise ActionError(f"hive-write: {kept}")
            if created:
                error = store.branch_name_error(branch)
                if error:
                    raise ActionError(f"hive-write: branch {branch!r}: {error}")
                if not hiveProject.can("branch"):
                    raise ActionError(
                        f"hive-write: {hiveProject.role} cannot create branches "
                        f"in {hiveProject.path!r}"
                    )
                base = store.head(hiveProject.defaultBranch)
                if base is None:
                    raise ActionError(f"hive-write: {hiveProject.path!r} is empty")
            else:
                base = head

            changes = self._checkedChanges(store, hiveProject, base, files)
            size = sum(len(data) for data in changes.values() if data is not None)
            context.addOutput(size)
            author = hiveProject.author(context.fallbackAuthor)
            message = self._commitMessage(context.recipe, changes)
            if created:
                store.create_branch(branch, base)
                user = hiveProject.access.user if hiveProject.access else None
                info = {
                    "createdBy": user.username if user else None,
                    "createdByName": user.name if user else None,
                    "created": int(time.time()),
                    "from": hiveProject.defaultBranch,
                    "base": base,
                    "recipe": context.recipe,
                }
                if user is not None and user.uid:
                    # The maker's account, beside the username (audit R2D-8).
                    info["uids"] = {user.username: user.uid}
                store.set_branch_info(branch, info, author=author)
            sha = await self._write(
                context, hiveProject, store, branch, base, files, changes, message, author
            )
            self.repository, self.commit = hiveProject.repository, sha
            context.writes.append(
                WriteRecord(
                    hiveProject.repository, branch, sha, created, hiveProject.path, size
                )
            )
        finally:
            store.close()

    async def _write(
        self, context, hiveProject, store, branch, base, files, changes, message, author
    ) -> str | None:
        """The commit of the font on ``base``, made here; the server moves
        the branch to it, through the font open on the branch, after what
        waits there (audit G2-F2). When that moved the branch, the font is
        written again on the new head (the recipe's font replaces the
        branch's, as on ``base``). The new commit (None: nothing changed)."""
        advance = getattr(context.resolver, "advance", None)
        for attempt in range(WRITE_ATTEMPTS):
            if not changes:
                return None
            if advance is None:  # a resolver without a server (tests)
                return store.commit(
                    changes, branch=branch, message=message, author=author,
                    expected_head=base,
                )
            commit = store.make_commit(
                changes, parent=base, message=message, author=author
            )
            moved = await advance(self.project, branch, base, commit)
            if moved is None:
                return commit
            if not moved:
                raise ActionError(f"hive-write: branch {branch!r} is gone")
            base = moved
            changes = self._checkedChanges(store, hiveProject, base, files)
            message = self._commitMessage(context.recipe, changes)
        raise ActionError(
            f"hive-write: branch {branch!r} kept moving while the font was written; "
            "run the recipe again"
        )

    @classmethod
    def _checkedChanges(cls, store, hiveProject, base: str, files) -> dict:
        """What to commit on ``base``, once the person may: the domains are
        those of the recipe's font as it is, the option GlyphsApp-compatible
        of its custom data included (a font that carries another one is a
        change of *Font settings*, as before); what is committed keeps the
        option as ``base`` has it (audit G3R4-1, :func:`_branchChanges`)."""
        cls._checkDomains(store, hiveProject, base, _changes(store.list_tree(base), files))
        return _branchChanges(store, base, files)

    @staticmethod
    def _checkDomains(store, hiveProject, base: str, changes) -> None:
        """Beyond the glyph, a recipe writes only the domains the person may
        write, on any branch (font settings, kerning, plug-in data): the
        domains of what changes between the base and the result. What the
        default branch already holds may come along to a branch that never
        changed that domain itself (fontdiff.domains_written)."""
        if hiveProject.access is None:
            return
        before = _fontFilesAt(store, base)
        after = {
            path: changes[path] if path in changes else before[path]
            for path in before
        }
        default = store.head(hiveProject.defaultBranch)
        reference = _fontFilesAt(store, default) if default else None
        origins = fontdiff.default_branch_origins(store, base, default)
        # font-data.json as it goes into the .glyphs (audit G3R-4); a recipe
        # does not write the Glyphs source: the base's before and after.
        def template(sha):
            def load():
                files = store.folder_files(sha, fontdiff.GLYPHS_SOURCE_FOLDER) if sha else {}
                return fontdiff.template_of_files(fontdiff.template_files(files), store.read_blob)

            return load

        templates = {"before": template(base), "after": template(base), "reference": template(default)}
        _, domains = fontdiff.domains_written(before, after, reference, origins, templates)
        closed = [d for d in domains if not hiveProject.can(d)]
        if closed:
            if origins.cut and closed[0] in fontdiff.copies_reference(after, reference):
                # A copy of the default branch, which has changed too much
                # since the branch last copied it to tell (VF-4).
                raise ActionError(
                    f"hive-write: {too_far_behind(closed[0], hiveProject.defaultBranch)}"
                )
            raise ActionError(f"hive-write: {refusal(closed[0])}")

    async def _fontFiles(self, continueOnError: bool) -> dict[str, bytes]:
        """The font in Fontra's format, as files: exactly what the Fontra
        backend writes, the format Hive stores."""
        with tempfile.TemporaryDirectory(prefix="hive-write-") as tmp:
            path = pathlib.Path(tmp) / "font.fontra"
            output = FontraBackend.createFromPath(path)
            async with aclosing(output):
                await copyFont(self.input, output, continueOnError=continueOnError)
            return {
                p.relative_to(path).as_posix(): p.read_bytes()
                for p in sorted(path.rglob("*"))
                if p.is_file()
            }

    def _commitMessage(self, recipe: str, changes: Mapping[str, Any]) -> str:
        from fontra.backends.filenames import fileNameToString

        title = one_line(self.message or f"Recipe {recipe}").strip()
        trailers = [f"{HIVE_RECIPE_TRAILER}: {one_line(recipe)}"]
        glyphs = sorted(
            one_line(fileNameToString(p[len("glyphs/") : -len(".json")]))
            for p in changes
            if p.startswith("glyphs/") and p.endswith(".json")
        )
        if glyphs and len(glyphs) <= MAX_GLYPHS_IN_TRAILER:
            if (line := glyphs_trailer(glyphs)) is not None:
                trailers.insert(0, line)
        return title + "\n\n" + "\n".join(trailers) + "\n"


# --- hive-artifact ---------------------------------------------------------------


@registerOutputAction("hive-artifact")
@dataclass(kw_only=True)
class HiveArtifact:
    """Deliver the font as a file of the run: a font, or its sources zipped.

    Arguments:
        format: ttf, woff2 or otf (when the server can build fonts); fontra
          (the package, zipped) or designspace (designspace and UFOs, zipped);
          glyphs (the font written into the Glyphs source it was imported
          from, kept by Hive: a project read whole, not filtered).
        name: The file's name, without extension; the recipe's name when not
          given. It is not a path: anything else than letters, digits, ".",
          "_" and "-" is replaced.
    """

    format: Literal["ttf", "woff2", "otf", "fontra", "designspace", "glyphs"]
    name: str | None = None
    input: ReadableFontBackend = field(init=False, default=NullBackend())
    # Once built: the file's name in the run.
    fileName: str | None = field(init=False, default=None)

    def __post_init__(self):
        from . import export

        if self.format not in export.all_formats():
            raise ActionError(f"hive-artifact: no format {self.format!r}")

    def fileNameFor(self, recipe: str) -> str:
        from . import export

        return export.download_name(export.safe_stem(self.name or recipe), self.format)

    def checkBuildable(self) -> None:
        from . import export

        if self.format == "glyphs":
            if not export.can_export_glyphs():
                raise ActionError("hive-artifact: this server cannot write Glyphs files")
            return
        if self.format not in export.supported_formats():
            raise ActionError(
                f"hive-artifact: this server cannot build {self.format} fonts"
            )

    @asynccontextmanager
    async def connect(
        self, input: ReadableFontBackend
    ) -> AsyncGenerator[OutputProcessorProtocol, None]:
        self.input = input
        try:
            yield self
        finally:
            self.input = NullBackend()
            await input.aclose()

    async def process(
        self, outputDir: Any = None, *, continueOnError: bool = False
    ) -> None:
        from . import export

        context = currentContext("hive-artifact")
        if outputDir is None:
            raise ActionError("hive-artifact: only a runner chooses where files go")
        self.checkBuildable()
        fileName = self.fileNameFor(context.recipe)
        if any(artifact.name == fileName for artifact in context.artifacts):
            raise ActionError(f"hive-artifact: two artifacts called {fileName!r}")

        stem = export.safe_stem(self.name or context.recipe)
        target = pathlib.Path(outputDir) / fileName
        with tempfile.TemporaryDirectory(prefix="hive-artifact-") as tmp:
            work = pathlib.Path(tmp)
            source = work / "source" / f"{stem}.fontra"
            await self._writeSource(source, continueOnError)
            result = await export.build(
                source,
                work,
                stem,
                self.format,
                context.notify,
                compatibleFallback=_compatibleFallback(self.input),
            )
            # The sources of a font without axes are its UFO alone, named so.
            if result.name != fileName:
                fileName = result.name
                if any(artifact.name == fileName for artifact in context.artifacts):
                    raise ActionError(f"hive-artifact: two artifacts called {fileName!r}")
                target = pathlib.Path(outputDir) / fileName
            size = result.stat().st_size
            context.addOutput(size)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(result, target)
        self.fileName = fileName
        context.artifacts.append(
            ArtifactRecord(fileName, self.format, size, _sha256(target))
        )

    async def _writeSource(self, path: pathlib.Path, continueOnError: bool) -> None:
        """The font as a ``.fontra`` folder. A project read and not changed
        is the package as stored in git, every file of it."""
        stored = _storedBackend(self.input)
        if stored is not None:
            stored.store.export(stored.fixed_commit, path)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        output = FontraBackend.createFromPath(path)
        async with aclosing(output):
            await copyFont(self.input, output, continueOnError=continueOnError)


def _compatibleFallback(backend: ReadableFontBackend) -> bool | None:
    """The rule of the fallback of the option GlyphsApp-compatible for a
    project read by ``hive-read`` alone (lots g3-s5b, g3-corr7): whether the
    first commit of the project's default branch has the Glyphs source of an
    import. None for anything
    else (the export reads the font's own)."""
    from . import glyphscompat

    stored = _storedBackend(backend)
    if stored is None:
        return None
    return glyphscompat.project_template(stored.store, stored.branch, stored.fixed_commit)


def _storedBackend(backend: ReadableFontBackend) -> GitFontraBackend | None:
    """The ``hive-read`` behind ``backend`` when nothing else is: no other
    input, no filter."""
    from fontra.workflow.merger import FontBackendMerger

    while isinstance(backend, FontBackendMerger) and isinstance(
        backend.inputA, NullBackend
    ):
        backend = backend.inputB
    if isinstance(backend, GitFontraBackend) and backend.fixed_commit:
        return backend
    return None


def _sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _isFontFile(path: str) -> bool:
    """A file of the font package (what hive-write replaces); anything else
    in the repository (recipes, notes) is left as it is."""
    top = path.split("/", 1)[0]
    return top in (
        FontraBackend.glyphsDirName,
        FontraBackend.backgroundImagesDirName,
    ) or path in (
        FontraBackend.fontDataFileName,
        FontraBackend.glyphInfoFileName,
        FontraBackend.kerningFileName,
        FontraBackend.featureTextFileName,
    )


def _branchKept(store, hiveProject: HiveProject, branch: str) -> str | None:
    """Why the person may not write ``branch``, kept to some people
    (fontra_hive.branchaccess); None: they may."""
    return branchRefusal(
        hiveProject.access,
        branch,
        hiveProject.defaultBranch,
        store.branch_info().get(branch),
    )


def _fontFilesAt(store, sha: str) -> dict[str, bytes | None]:
    """The files beyond the glyph of a commit (None: absent)."""
    files: dict[str, bytes | None] = {}
    for path in fontdiff.BEYOND_THE_GLYPH_FILES:
        blob = store.file_sha(sha, path)
        files[path] = store.read_blob(blob) if blob else None
    return files


def _branchChanges(store, base: str, files: Mapping[str, bytes]) -> dict[str, bytes | None]:
    """What to commit on ``base`` for its tree to hold ``files`` as the
    font, the option GlyphsApp-compatible kept as ``base`` has it, presence
    included: a recipe's font never turns it on or off, only the project's
    admins do, in Project settings (audit G3R4-1)."""
    from . import glyphscompat

    changes = _changes(store.list_tree(base), files)
    if glyphscompat.FONT_DATA not in changes:
        return changes
    try:
        headData = store.read_file(base, glyphscompat.FONT_DATA)
    except KeyError:
        headData = None
    return glyphscompat.kept_as_head(changes, headData)


def _changes(
    current: Mapping[str, str], files: Mapping[str, bytes]
) -> dict[str, bytes | None]:
    """What to commit for the tree to hold ``files`` as the font: changed
    and new files, and font files that are no longer there."""
    from dulwich.objects import Blob

    changes: dict[str, bytes | None] = {}
    for path, data in files.items():
        if current.get(path) != Blob.from_string(data).id.decode():
            changes[path] = data
    for path in current:
        if path not in files and _isFontFile(path):
            changes[path] = None
    return changes


# --- before running --------------------------------------------------------------


def _hiveSteps(steps, path="steps"):
    """(path, action, step) of every Hive step."""
    if not isinstance(steps, list):
        return
    for index, step in enumerate(steps):
        if not isinstance(step, Mapping):
            continue
        stepPath = f"{path}[{index}]"
        if step.get("input") == "hive-read":
            yield stepPath, "hive-read", step
        elif step.get("output") in ("hive-write", "hive-artifact"):
            yield stepPath, step["output"], step
        yield from _hiveSteps(step.get("steps"), f"{stepPath}.steps")


def _arguments(step: Mapping, action: str) -> dict:
    return {
        k: v for k, v in step.items() if k not in ("input", "output", "steps", action)
    }


async def checkRecipeAccess(config: Mapping, context: HiveRecipeContext) -> list[str]:
    """Problems with the projects a recipe cites, for the person running it,
    found before anything is read: every ``hive-read`` project must be
    readable and its ref must exist; every ``hive-write`` project needs
    ``edit`` (and ``branch`` for a new branch), must not be written on its
    default branch, nor on a branch kept to other people; every ``hive-artifact`` must be something this server
    can build, under a name of its own. ``config`` is what ``Workflow`` gets (substitutions
    applied). Each project is checked on its own. When there is no problem,
    the context is marked checked and the actions may run."""
    problems = []
    context.checked = False
    fileNames: set[str] = set()
    for path, action, step in _hiveSteps(config.get("steps")):
        try:
            if action == "hive-read":
                await HiveRead(**_arguments(step, action)).resolveCommit(context)
                continue
            if action == "hive-artifact":
                artifact = HiveArtifact(**_arguments(step, action))
                artifact.checkBuildable()
                fileName = artifact.fileNameFor(context.recipe)
                if fileName in fileNames:
                    raise ActionError(f"two artifacts called {fileName!r}")
                fileNames.add(fileName)
                continue
            write = HiveWrite(**_arguments(step, action))
            hiveProject = await _resolve(context, action, write.project, "edit")
            branch = write.branchFor(context.recipe)
            if isDefaultBranch(branch, hiveProject.defaultBranch):
                raise ActionError("never writes to the default branch")
            store = GitRepoStore.open(hiveProject.repoPath)
            try:
                exists = store.head(branch) is not None
                kept = _branchKept(store, hiveProject, branch) if exists else None
            finally:
                store.close()
            if kept:
                raise ActionError(kept)
            if not exists and not hiveProject.can("branch"):
                raise ActionError(f"{hiveProject.role} cannot create branches")
        except (ActionError, TypeError) as error:
            message = str(error)
            prefix = f"{action}: "
            if message.startswith(prefix):
                message = message[len(prefix) :]
            problems.append(f"{path} ({action}): {message}")
    context.checked = not problems
    return problems


class RecipeAccessDenied(ActionError):
    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("\n".join(problems))


async def requireRecipeAccess(config: Mapping, context: HiveRecipeContext) -> None:
    problems = await checkRecipeAccess(config, context)
    if problems:
        raise RecipeAccessDenied(problems)


# --- validation (fontra-workflow-ui) -----------------------------------------------


def hivePolicy():
    """The :class:`fontra_workflow_ui.validate.RecipePolicy` of Hive."""
    from fontra_workflow_ui.validate import RecipePolicy

    return RecipePolicy(
        deniedActions=HIVE_DENIED_ACTIONS,
        rejectUnsafePaths=True,
        requireDeclaredPlaceholders=True,
        shareableForbiddenArguments=frozenset({"project"}),
        shareableForbiddenFormats=frozenset({HIVE_PROJECT_FORMAT}),
        reason="recipes on Fontra Hive read and write projects with hive-read "
        "and hive-write, not files of the server",
    )


def validateHiveRecipe(config, *, catalog=None, substitutions=None):
    """Check a recipe as a Hive server will run it."""
    from fontra_workflow_ui.validate import validateRecipe

    return validateRecipe(
        config, catalog=catalog, policy=hivePolicy(), substitutions=substitutions
    )
