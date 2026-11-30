"""A FontHandler that knows who is on each connection.

Fontra keeps one ``FontHandler`` per open project, shared by every connection
to it: that is what makes live collaboration work. Two things are therefore
per *connection*, not per handler, and this subclass adds them without
changing Fontra:

- **attribution**: each write is wrapped so that the git backend commits it
  under the author of the connection it came from
  (:data:`fontra_hive.backend_git.current_author`);
- **roles**: a connection whose role cannot edit gets ``isReadOnly() == True``
  (Fontra then locks its UI) and its edits are refused before they are
  written or broadcast to anyone else;
- **beyond the glyph**: each change is read path by path
  (:func:`fontra_hive.writedomains.changeDomains`) and refused as a whole if
  one part falls in a domain (font settings, kerning, plug-in data) the
  person may not write. The check is in ``editIncremental`` and
  ``editFinal``, not in ``scheduleDataWrite``: by then Fontra has already
  applied the change in memory and sent it to the others;
- **names**: a name with a control character or a line break (a glyph, a
  source, an axis, a kerning group, a key of the custom data) is refused
  there too (:func:`fontra_hive.writedomains.nameWithControlCharacter`);
- **the shape of a change**: before both, a change that does not have the
  shape Fontra gives its changes (a path that is a list, arguments that are
  a list, known change functions, no other key, at every level) is refused
  (:func:`fontra_hive.writedomains.changeShapeError`): the guards read
  changes as Fontra makes them;
- **a branch that follows the remote repository** (``upstream/…``) is read
  only for everyone: only the pull writes it;
- **the default branch, and a branch kept to some people**
  (:mod:`fontra_hive.branchaccess`): a person who may not write the branch
  open gets ``isReadOnly() == True``, and their edits are refused with the
  sentence that says why. Asked again at each edit: a setting changed while
  the branch is open counts at the next edit.

Who is on a connection comes from ``connection.authorizationToken``, the
value the project manager's ``authorize()`` returned for that websocket.

If Fontra gains a backend hook for this (``WritableBaseBackend.userInfo()``,
proposed by Just van Rossum on 29 Sep 2026), the attribution part moves there
and ``scheduleDataWrite`` stops being overridden.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable

from fontra.core.fonthandler import FontHandler, funcName, remoteMethod

from .access import Access, splitReadOnlyMark
from .backend_git import current_author
from .gitstore import FOLLOWS_REMOTE
from .writedomains import (
    EDIT,
    NAME_REFUSAL,
    SHAPE_REFUSAL,
    WRITE_DOMAINS,
    changeDomains,
    changeShapeError,
    nameWithControlCharacter,
    refusal,
)

import fontra.core.changes as _fontraChanges  # noqa: E402

# Every function Fontra applies a change with (fontra.core.changes).
CHANGE_FUNCTIONS = frozenset(
    getattr(_fontraChanges, "changeFunctions", None)
    or getattr(_fontraChanges, "baseChangeFunctions", None)
    or ("=", "d", "-", "+", ":")
)

logger = logging.getLogger(__name__)


class ReadOnlyError(PermissionError):
    pass


class InvalidNameError(ValueError):
    """A name with a control character or a line break, or a change that
    does not have the shape Fontra gives a change (where a name could hide):
    refused at the guard, before it is written or sent to anyone (one_line
    keeps commit messages safe anyway; this keeps such names out of the
    font)."""


@dataclass(kw_only=True)
class HiveFontHandler(FontHandler):
    # token -> Access for this project (None: no access). Called often: must
    # be cheap (the project manager caches).
    accessForToken: Callable[[str | None], Access | None] | None = None
    # A branch that mirrors the remote repository (upstream/…): read only
    # for everyone, only the pull writes it.
    followsRemote: bool = False
    # Access -> why that person may not write this branch (None: they may):
    # the default branch without "editdefault", a branch kept to some people
    # (fontra_hive.branchaccess). Called at each edit: must be cheap.
    branchRefusalFor: Callable[[Access], str | None] | None = None

    def branchRefusal(self, access: Access | None) -> str | None:
        if access is None or self.branchRefusalFor is None:
            return None
        return self.branchRefusalFor(access)

    def accessFor(self, connection) -> Access | None:
        if connection is None or self.accessForToken is None:
            return None
        token, _ = splitReadOnlyMark(getattr(connection, "authorizationToken", None))
        return self.accessForToken(token)

    @staticmethod
    def _openedReadOnly(connection) -> bool:
        """A connection opened with Fontra's ``read-only=true`` (Hive's Font
        info for a person without "fontsettings")."""
        return splitReadOnlyMark(getattr(connection, "authorizationToken", None))[1]

    def _checkCanEdit(self, connection, *changes) -> None:
        """Refuse unless the connection may edit, and may write every domain
        the ``changes`` touch."""
        if self.followsRemote:
            raise ReadOnlyError(FOLLOWS_REMOTE)
        if self._openedReadOnly(connection):
            raise ReadOnlyError("read-only (opened read-only)")
        if self.accessForToken is None:
            return  # no directory: everyone may edit (development default)
        access = self.accessFor(connection)
        if access is None or not access.can("edit"):
            role = access.role if access else "no access"
            raise ReadOnlyError(f"read-only ({role})")
        kept = self.branchRefusal(access)
        if kept:
            raise ReadOnlyError(kept)
        touched = set()
        for change in changes:
            if change is not None:
                touched |= changeDomains(change)
        for domain in (EDIT, *WRITE_DOMAINS):
            if domain in touched and not access.can(domain):
                raise ReadOnlyError(refusal(domain))

    # --- read-only per connection ----------------------------------------------

    @remoteMethod
    async def isReadOnly(self, *, connection=None) -> bool:
        if self.followsRemote or await super().isReadOnly(connection=connection):
            return True
        if self._openedReadOnly(connection):
            return True
        if self.accessForToken is None:
            return False
        access = self.accessFor(connection)
        return access is None or access.read_only or bool(self.branchRefusal(access))

    @staticmethod
    def _checkShape(*changes) -> None:
        for change in changes:
            if change is None:
                continue
            error = changeShapeError(change, CHANGE_FUNCTIONS)
            if error:
                logger.warning("change refused at the guard: %s", error)
                raise InvalidNameError(SHAPE_REFUSAL)

    @staticmethod
    def _checkNames(change) -> None:
        name = nameWithControlCharacter(change)
        if name is not None:
            raise InvalidNameError(f"{NAME_REFUSAL}: {name!r}.")

    @remoteMethod
    async def editIncremental(self, liveChange, *, connection) -> None:
        self._checkShape(liveChange)
        self._checkCanEdit(connection, liveChange)
        self._checkNames(liveChange)
        await super().editIncremental(liveChange, connection=connection)

    @remoteMethod
    async def editFinal(
        self, finalChange, rollbackChange, editLabel, broadcast=False, *, connection
    ) -> None:
        # The rollback is checked too: the client sends it back as an edit
        # to undo.
        self._checkShape(finalChange, rollbackChange)
        self._checkCanEdit(connection, finalChange, rollbackChange)
        # The new names only: the rollback may hold an old name being fixed.
        self._checkNames(finalChange)
        await super().editFinal(
            finalChange, rollbackChange, editLabel, broadcast, connection=connection
        )

    @remoteMethod
    async def putBackgroundImage(self, imageIdentifier, data, *, connection) -> None:
        # A background image belongs to a glyph's layer: "edit".
        self._checkCanEdit(connection)
        await super().putBackgroundImage(imageIdentifier, data, connection=connection)

    # --- attribution -----------------------------------------------------------

    async def scheduleDataWrite(
        self, writeKey, writeFunc, connection, reloadPattern=None
    ):
        access = self.accessFor(connection)
        if access is not None:
            author = access.user.signature
            original = writeFunc

            async def writeFunc():
                token = current_author.set(author)
                try:
                    await original()
                finally:
                    current_author.reset(token)

            # Keep Fontra's log line readable (it logs the function's name).
            writeFunc.__name__ = writeFunc.__qualname__ = funcName(original, "write")
        await super().scheduleDataWrite(writeKey, writeFunc, connection, reloadPattern)
