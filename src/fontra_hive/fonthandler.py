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
- **brackets** (audit G3-1, Jérémie's decisions of 9 December 2026): the
  rules of conditional substitution are drawing (``edit``), the rule
  processing stays *Font settings*, read on what a change writes
  (:func:`fontra_hive.bracketsync.substitutions_domains`); every pair a
  change writes is a bracket, and a rule GlyphsApp cannot write as one is
  refused with a sentence (:func:`fontra_hive.bracketsync.rules_refusal`);
  after each change accepted, the other side of the brackets is brought in
  line (:func:`fontra_hive.bracketsync.derive`): written in the person's
  name, in the same commit, sent to every page (the sender's too), never
  counted against the person's domains; a bracket goes with rvrn, as in
  GlyphsApp (Jérémie's decision of 11 December 2026, g3-corr4): placed in
  a font whose rule processing is another, it sets rvrn with it for
  someone with *Font settings* (and says so), and is refused for anyone
  else: the server never writes the rule processing in their name (G3R-5);
  a rule processing other than rvrn written into a font with brackets is
  refused with a warning (how many brackets, what changes) until the
  person confirms it (``hiveEditFinalConfirmed``: Hive's page asks);
- **the option GlyphsApp-compatible** (lot g3-s5, Jérémie's decisions of
  13 December 2026): what is said of brackets above is the projects' that
  have it (:mod:`fontra_hive.glyphscompat`). Without it, the behaviour
  before G3: the conditional substitutions are *Font settings*, a rule
  stays a rule (nothing derived, no guard of GlyphsApp's), the rule
  processing is free; *Make it a bracket* is refused. The option itself is
  changed by the project's admins in Project settings only: a change of the
  font that writes it is refused for everyone;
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

import asyncio
import copy
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncGenerator, Callable

from fontra.core.changes import (
    applyChange,
    collectChangePaths,
    filterChangePattern,
    patternFromPath,
    patternIntersect,
)
from fontra.core.classes import unstructure
from fontra.core.fonthandler import DictSetDelTracker, FontHandler, funcName, popFirstItem, remoteMethod

from . import bracketsync, glyphscompat

from .access import Access, splitReadOnlyMark
from .backend_git import current_author
from .gitstore import FOLLOWS_REMOTE
from .writedomains import (
    EDIT,
    FONTSETTINGS,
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

# How long a call to a page (a reload, a message) may stay unanswered before
# the server notes in its log that the page is late (G3R2-1, G3R3-1). It is
# never awaited inside the font's section, and the call is not cancelled
# then: Fontra keeps the future of the answer, and an answer that comes to a
# cancelled future closes the page's connection (InvalidStateError). A call
# still pending is let go when its page leaves ``connections``
# (:meth:`HiveFontHandler.useConnection`): nothing is left behind for ever.
PAGE_CALL_SECONDS = 30.0


class ReadOnlyError(PermissionError):
    pass


class InvalidNameError(ValueError):
    """A name with a control character or a line break, or a change that
    does not have the shape Fontra gives a change (where a name could hide):
    refused at the guard, before it is written or sent to anyone (one_line
    keeps commit messages safe anyway; this keeps such names out of the
    font)."""


def _nonEmpty(change):
    """None for a change that does nothing (no function, no child)."""
    if not change or ("f" not in change and not change.get("c")):
        return None
    return change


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
    # The rule of the fallback of the option GlyphsApp-compatible (lot
    # g3-s5b): whether the project's default branch has the Glyphs source
    # of an import. None: the version the backend holds is read (a font
    # alone: tools, tests).
    projectTemplate: Callable[[], bool] | None = None

    def _editSection(self) -> asyncio.Lock:
        """One critical section per font (audit G3R-3): a final edit is
        read (its domains, the rules before and after), guarded, applied and
        its brackets brought in line with nobody else's final edit in
        between. Without it, a guard that reads a glyph from the disk lets
        the loop run another person's edit: the rules read before were no
        longer those the change applied to, and ``derive`` looked for the
        rule touched at an index that named nothing (or another rule); the
        refusal of a pair whose bracket another glyph uses could miss a
        component added at the same moment (§ 2.6). Live edits
        (``editIncremental``) are not held: they write nothing."""
        lock = self.__dict__.get("_hiveEditLock")
        if lock is None:
            lock = self.__dict__["_hiveEditLock"] = asyncio.Lock()
        return lock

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

    def _checkCanEdit(self, connection, *changes, touched=None) -> None:
        """Refuse unless the connection may edit, and may write every domain
        the ``changes`` touch (``touched``: those domains, when the caller
        has read them already: :meth:`_domainsOf`)."""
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
        if touched is None:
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

    # --- the rules of brackets (audit G3-1) --------------------------------------

    async def _rulesNow(self) -> dict:
        return unstructure(await self.getData("conditionalSubstitutions")) or {}

    @staticmethod
    def _rulesAfter(rules: dict, change) -> dict:
        """The conditional substitutions once the part of ``change`` that
        writes them is applied (to a copy)."""
        root = {"conditionalSubstitutions": copy.deepcopy(rules)}
        applyChange(root, change)
        after = root["conditionalSubstitutions"]
        return unstructure(after) if not isinstance(after, dict) else after

    async def _glyphsCompatible(self) -> bool:
        """The project's option GlyphsApp-compatible (lot g3-s5): as the
        font keeps it, else the rule of the fallback, whether the first
        commit of the project's default branch has the Glyphs source of an
        import (lots g3-s5b, g3-corr7; read once per project and kept:
        :func:`fontra_hive.glyphscompat.project_template`). Nothing is
        written."""
        customData = await self.getData("customData") or {}
        fallback = self.projectTemplate or (
            lambda: glyphscompat.backend_has_template(self.backend)
        )
        return glyphscompat.is_on(dict(customData), fallback)

    async def _checkOption(self, change) -> None:
        """The option is changed in Project settings, by the project's
        admins, by a route the server checks: a change of the font that
        writes it is refused, whoever sends it."""
        if change is None:
            return
        if glyphscompat.written(change, dict(await self.getData("customData") or {})):
            raise ReadOnlyError(glyphscompat.REFUSED)

    async def _domainsOf(self, change, rules: dict | None = None, compat: bool = True):
        """``(domains, rules before, rules after)``: the domains ``change``
        touches, its part in the conditional substitutions read on what it
        writes (the rules: ``edit``, every pair being a bracket; the rule
        processing and anything else there: *Font settings*). ``rules``: the
        state it applies to (now, if None). ``compat``: the project is
        GlyphsApp-compatible; without the option, the conditional
        substitutions are *Font settings*, as before G3 (lot g3-s5)."""
        if change is None:
            return set(), None, None
        pattern = {"conditionalSubstitutions": None}
        part = _nonEmpty(filterChangePattern(change, pattern))
        rest = _nonEmpty(filterChangePattern(change, pattern, inverse=True))
        domains = set(changeDomains(rest)) if rest is not None else set()
        if part is None:
            return domains, None, None
        before = rules if rules is not None else await self._rulesNow()
        try:
            after = self._rulesAfter(before, part)
        except Exception:
            domains.add(FONTSETTINGS)  # not a change of rules this reads: the strict domain
            return domains, before, None
        changed = bracketsync.substitutions_domains(before, after)
        domains |= changed if compat else ({FONTSETTINGS} if changed else set())
        return domains, before, after

    async def _checkBracketsKept(self, before, after) -> None:
        """A pair taken out of a rule ``BRACKET.*`` deletes its bracket: not
        when another glyph uses the bracket as a component (the panel's
        *Delete* says the same)."""
        if before is None or after is None:
            return
        axes = bracketsync.design_axes(getattr(await self.getData("axes"), "axes", []))
        gone = set(bracketsync.bracket_pairs(before.get("rules"), axes)) - set(
            bracketsync.bracket_pairs(after.get("rules"), axes)
        )
        glyphMap = await self.getData("glyphMap")
        for parent, name in sorted(gone):
            if name not in glyphMap or bracketsync.parent_of(name) != parent:
                continue
            glyph = await self.getGlyph(name)
            if glyph is not None and (glyph.customData or {}).get(bracketsync.LOCKED):
                # The panel's refusal of Delete (audit G3R-10).
                raise ReadOnlyError(f"{name} is locked (Fontra's lock): its pair stays in the rule. Unlock it first.")
            users = await self._glyphsUsing(name, glyphMap)
            if users:
                raise ReadOnlyError(
                    f"{', '.join(users)} use{'s' if len(users) == 1 else ''} {name} as a component: "
                    "its pair stays in the rule"
                )

    async def _checkInfos(self, change, rulesAfter) -> None:
        """The range written into a bracket's info does not overlap another
        bracket of the glyph (audit G3R-9), against the rules as the change
        leaves them."""
        if not bracketsync.written_infos(change):
            return
        rules = (rulesAfter if rulesAfter is not None else await self._rulesNow()).get("rules") or []
        axes = bracketsync.design_axes(getattr(await self.getData("axes"), "axes", []))
        refusal = bracketsync.info_refusal(change, rules, axes)
        if refusal:
            raise ReadOnlyError(refusal)

    async def _checkDeletionsKept(self, change) -> None:
        """A glyph a bracket needs is not deleted silently (audit G3R-8): a
        bracket glyph another glyph uses as a component (as taking its pair
        out is refused), and a glyph a bracket of components is made of
        (its target: the bracket would hold a component of nothing)."""
        deleted = bracketsync.deleted_glyphs(change)
        if not deleted:
            return
        glyphMap = await self.getData("glyphMap")
        for name in sorted(deleted):
            if name not in glyphMap:
                continue
            users = [u for u in await self._glyphsUsing(name, glyphMap) if u not in deleted]
            if bracketsync.parent_of(name) and users:
                raise ReadOnlyError(
                    f"{', '.join(users)} use{'s' if len(users) == 1 else ''} {name} as a component: "
                    "it stays (take the component out first)"
                )
            brackets = [u for u in users if bracketsync.parent_of(u)]
            if brackets:
                raise ReadOnlyError(
                    f"{', '.join(brackets)} {'is' if len(brackets) == 1 else 'are'} made of {name}: "
                    f"it stays (take {'its pair' if len(brackets) == 1 else 'their pairs'} out of the rules first)"
                )

    async def _glyphsUsing(self, name, glyphMap) -> list[str]:
        """The glyphs that use ``name`` as a component, as this server holds
        them now. The backend's record (``findGlyphsThatUseGlyph``) is only
        what was written: an edit accepted a moment before may still wait
        in the queue of writes, and Fontra's own backend (a ``.fontra``
        folder) loses a glyph written while it reads the components at the
        opening (``glyphDependencies``: the update is skipped, the read gives
        the file before). The glyphs this server holds (its local data, the
        edits not yet written comprised) say it for themselves."""
        find = getattr(self.backend, "findGlyphsThatUseGlyph", None)
        users = set(await find(name)) if find is not None else set()
        for key, glyph in list(self.localData.items()):
            if not (isinstance(key, tuple) and len(key) == 2 and key[0] == "glyphs") or glyph is None:
                continue
            components = {
                component.name
                for layer in (getattr(glyph, "layers", None) or {}).values()
                for component in getattr(getattr(layer, "glyph", None), "components", None) or []
            }
            if name in components:
                users.add(key[1])
            else:
                users.discard(key[1])
        return sorted(u for u in users if u in glyphMap)

    async def _checkRules(self, before, after) -> None:
        """The guards of the rules a change writes (Jérémie's decision of
        9 December 2026): a rule GlyphsApp cannot write as one bracket, a
        pair to a glyph without a source at one of the parent's masters, a
        range over another bracket of the glyph: refused with a sentence,
        nothing changed."""
        if before is None or after is None:
            return
        rulesBefore, rulesAfter = before.get("rules") or [], after.get("rules") or []
        touched = [(index, None) for index in bracketsync.touched_rules(rulesBefore, rulesAfter)]
        if not touched:
            return
        font = await bracketsync.font_of_handler(self)
        refusal = await bracketsync.rules_refusal(font, rulesAfter, touched)
        if refusal:
            raise ReadOnlyError(refusal)

    def _mayWriteSettings(self, connection) -> bool:
        """Whether the person on ``connection`` has *Font settings* (no
        directory: everyone, the development default)."""
        if self.accessForToken is None:
            return True
        access = self.accessFor(connection)
        return access is not None and access.can(FONTSETTINGS)

    async def _bracketsRuleProcessing(self, connection, placed, tags) -> list | None:
        """A bracket goes with rvrn, as in GlyphsApp (Jérémie's decision of
        11 December 2026, 13 h 19, g3-corr4). ``placed``: the brackets a
        change places (:func:`fontra_hive.bracketsync.placed_brackets`);
        ``tags``: the rule processing as the change leaves it. When they are
        not the brackets' (rvrn, or the parameter a ``.glyphs`` imported
        with *Feature for Feature Variations* chose): for someone with *Font
        settings*, the rule processing to write with the bracket, in the
        same commit; for anyone else, refused with a sentence, nothing
        changed (G3R-5: the server never writes it in their name). None:
        nothing to write."""
        if not placed:
            return None
        want = bracketsync.bracket_feature_tags(dict(await self.getData("customData") or {}), self._templateParameters())
        if list(tags or []) == want:
            return None
        if not self._mayWriteSettings(connection):
            raise ReadOnlyError(bracketsync.rule_processing_refusal(", ".join(placed), tags, want))
        return want

    def _beside(self, connection, what, awaitable) -> None:
        """A call to the page on ``connection`` (``awaitable``:
        ``connection.proxy.…``), sent beside and never awaited by the caller
        (G3R2-1): a page that does not answer, or closes before it answers,
        holds nothing of the font. The call starts here, in the caller's
        step (a reload reaches the page before a change made after it). Its
        answer is waited for in a task of its own; past
        :data:`PAGE_CALL_SECONDS` the delay is logged, and the call goes on
        waiting, never cancelled then (G3R3-1): a page that answers late
        keeps its connection. The tasks are kept by connection, and let go
        when it leaves (:meth:`useConnection`). An error is logged."""
        call = asyncio.ensure_future(awaitable)

        async def go():
            try:
                done, _ = await asyncio.wait({call}, timeout=PAGE_CALL_SECONDS)
                if not done:
                    logger.warning(
                        "a page has not answered within %s s, still waiting for it: %s",
                        PAGE_CALL_SECONDS,
                        what,
                    )
                    await asyncio.wait({call})
                call.result()
            except Exception:
                logger.exception("could not reach the page: %s", what)

        byConnection = self.__dict__.setdefault("_hiveTellTasks", {})
        tasks = byConnection.setdefault(connection, set())
        task = asyncio.get_running_loop().create_task(go())
        tasks.add(task)

        def gone(task):
            if not call.done():  # let go (cancelled), even before it ran
                call.cancel()
            tasks.discard(task)
            if not tasks and byConnection.get(connection) is tasks:
                del byConnection[connection]

        task.add_done_callback(gone)

    def _pageCallsPending(self, connection=None) -> int:
        """How many calls to pages (to the page on ``connection``, if given)
        still wait for their answer."""
        byConnection = self.__dict__.get("_hiveTellTasks") or {}
        if connection is not None:
            return len(byConnection.get(connection) or ())
        return sum(len(tasks) for tasks in byConnection.values())

    def _letGoOfPageCalls(self, connection) -> None:
        """The calls still waiting for the page on ``connection``, which
        left: it can no longer answer them (G3R3-1)."""
        tasks = (self.__dict__.get("_hiveTellTasks") or {}).pop(connection, None)
        for task in list(tasks or ()):
            task.cancel()

    @asynccontextmanager
    async def useConnection(self, connection) -> AsyncGenerator[None, None]:
        """Fontra's ``useConnection``; once the connection has left
        ``connections``, the calls still waiting for its page are let go
        (G3R3-1)."""
        try:
            async with super().useConnection(connection):
                yield
        finally:
            self._letGoOfPageCalls(connection)

    def _templateParameters(self):
        """A loader of the font's custom parameters as the ``.glyphs`` it was
        imported from has them (its template, read once per version of it):
        the brackets' feature of a project imported before G2, whose kept
        parameters are absent (G3R2-3)."""
        from . import fontdiff

        return fontdiff.template_parameters(fontdiff.backend_template(self.backend))

    def _tell(self, connection, headline, message) -> None:
        """An information to the person on ``connection`` (Fontra's
        ``messageFromServer``: a dialog on their page), sent beside the edit,
        not awaited inside the font's section."""
        send = getattr(getattr(connection, "proxy", None), "messageFromServer", None)
        if send is None:
            return
        self._beside(connection, headline, send(headline, message))

    async def _writeDerived(self, derived, connection, ruleProcessing=None, tagsBefore=None) -> None:
        """Write and send a change the server derived, and tell the person
        when it set the rule processing (g3-corr4)."""
        await self.updateLocalDataAndWriteToBackend(derived, connection)
        await self.broadcastChange(derived, None, False, False)
        if ruleProcessing is not None and any(
            c.get("p") == ["conditionalSubstitutions"] and (c.get("a") or [None])[0] == "featureTags"
            for c in derived.get("c") or []
        ):
            self._tell(
                connection,
                bracketsync.rule_processing_set(ruleProcessing),
                f"The font's Rule processing was {bracketsync.tags_words(tagsBefore)}: its brackets now "
                f"go with {bracketsync.tags_words(ruleProcessing)}, as bracket layers do in GlyphsApp "
                "(Font info › Rules).",
            )

    async def _syncBrackets(self, change, before, after, connection, ruleProcessing=None) -> None:
        """The other side of the brackets, after ``change`` was accepted and
        applied: written as the person's edit (same author, same commit),
        sent to every page, the sender's too (it did not make it).
        ``ruleProcessing``: written with it (:meth:`_bracketsRuleProcessing`)."""
        touched = bracketsync.touched_brackets(change)
        if not touched and after is None:
            return
        try:
            font = await bracketsync.font_of_handler(self)
            derived = await bracketsync.derive(
                font,
                touched,
                (before or {}).get("rules"),
                (after or {}).get("rules") if after is not None else None,
                ruleProcessing=ruleProcessing,
            )
        except Exception:
            logger.exception("brackets: could not bring the rules in line")
            return
        if derived is None:
            return
        await self._writeDerived(derived, connection, ruleProcessing, font.featureTags)

    @remoteMethod
    async def editIncremental(self, liveChange, *, connection) -> None:
        self._checkShape(liveChange)
        compat = await self._glyphsCompatible()
        domains, _, _ = await self._domainsOf(liveChange, compat=compat)
        self._checkCanEdit(connection, liveChange, touched=domains)
        self._checkNames(liveChange)
        await self._checkOption(liveChange)
        await super().editIncremental(liveChange, connection=connection)

    @remoteMethod
    async def editFinal(
        self, finalChange, rollbackChange, editLabel, broadcast=False, *, connection
    ) -> None:
        # The rollback is checked too: the client sends it back as an edit
        # to undo.
        self._checkShape(finalChange, rollbackChange)
        async with self._editSection():
            await self._editFinalHeld(finalChange, rollbackChange, editLabel, broadcast, connection)

    @remoteMethod
    async def hiveEditFinalConfirmed(
        self, finalChange, rollbackChange, editLabel, broadcast=False, confirmedTags=None, *, connection
    ) -> None:
        """``editFinal`` again, once the person confirmed the warning of a
        rule processing other than the brackets' one (g3-corr4, point 2):
        Hive's page shows it in a dialog of its own (Fontra's Font info is
        not changed) and sends the same change with the rule processing it
        confirmed. Every check is made again; only the warning passes, and
        only for that rule processing."""
        self._checkShape(finalChange, rollbackChange)
        if not (isinstance(confirmedTags, list) and all(isinstance(t, str) for t in confirmedTags)):
            raise ReadOnlyError("The rule processing confirmed is not a list of feature tags: nothing changed.")
        async with self._editSection():
            await self._editFinalHeld(
                finalChange, rollbackChange, editLabel, broadcast, connection, confirmed=confirmedTags
            )

    async def _editFinalHeld(
        self, finalChange, rollbackChange, editLabel, broadcast, connection, confirmed=None
    ) -> None:
        """:meth:`editFinal` inside the font's critical section."""
        compat = await self._glyphsCompatible()
        domains, before, after = await self._domainsOf(finalChange, compat=compat)
        if after is not None and rollbackChange is not None:
            undoDomains, _, _ = await self._domainsOf(rollbackChange, after, compat=compat)
        else:
            undoDomains, _, _ = await self._domainsOf(rollbackChange, compat=compat)
        self._checkCanEdit(connection, finalChange, rollbackChange, touched=domains | undoDomains)
        # The new names only: the rollback may hold an old name being fixed.
        self._checkNames(finalChange)
        await self._checkOption(finalChange)
        if after is not None:
            # The rules' shape first (audit G3R-11), with the option or
            # without: what the server and the export read.
            shape = bracketsync.shape_refusal(after)
            if shape:
                raise ReadOnlyError(shape)
        if not compat:
            # Without the option (lot g3-s5): a rule stays a rule. Nothing
            # derived, no guard of GlyphsApp's, the rule processing free.
            await super().editFinal(
                finalChange, rollbackChange, editLabel, broadcast, connection=connection
            )
            return
        again = bracketsync.made_again_refusal(finalChange, await self.getData("glyphMap"))
        if again:
            raise ReadOnlyError(again)
        await self._checkDeletionsKept(finalChange)
        await self._checkInfos(finalChange, after)
        await self._checkBracketsKept(before, after)
        await self._checkRules(before, after)
        ruleProcessing = await self._ruleProcessingOf(connection, finalChange, before, after, confirmed)
        await super().editFinal(
            finalChange, rollbackChange, editLabel, broadcast, connection=connection
        )
        await self._syncBrackets(finalChange, before, after, connection, ruleProcessing)

    async def _fontAfter(self, change) -> bracketsync.Font:
        """What :func:`fontra_hive.bracketsync.derive` reads, as the font
        will be once ``change`` is applied, without applying it (G3R2-2):
        the parts of the font it touches (glyphs, glyph map, custom data,
        sources, rules, axes) copied and changed, as Fontra applies a
        change (``_prepareRootObject``); the rest read as it is."""
        from fontra.core.classes import Font as FontraFont

        roots = ("glyphs", "glyphMap", "customData", "sources", "conditionalSubstitutions", "axes")
        part = _nonEmpty(filterChangePattern(change, {key: None for key in roots}))
        root = FontraFont()
        keys = set()
        glyphs = DictSetDelTracker({})
        if part is not None:
            keys = {path[0] for path in collectChangePaths(part, 1)}
            for key in keys:
                if key == "glyphs":
                    for _, name in (p for p in collectChangePaths(part, 2) if p[0] == "glyphs"):
                        found = await self.getGlyph(name)
                        if found is not None:
                            glyphs.data[name] = copy.deepcopy(found)
                    root.glyphs = glyphs
                else:
                    setattr(root, key, copy.deepcopy(await self.getData(key)))
            applyChange(root, part)

        async def value(key):
            return getattr(root, key) if key in keys else await self.getData(key)

        async def glyph(name):
            if name in glyphs.deletedKeys:
                return None
            if name in glyphs.data:
                found = glyphs.data[name]
                return found if isinstance(found, dict) else unstructure(found)
            found = await self.getGlyph(name)
            return unstructure(found) if found is not None else None

        substitutions = unstructure(await value("conditionalSubstitutions")) or {}
        axes = await value("axes")
        return bracketsync.Font(
            glyphMap=await value("glyphMap"),
            rules=substitutions.get("rules") or [],
            featureTags=substitutions.get("featureTags") or [],
            customData=dict(await value("customData") or {}),
            sources={k: unstructure(v) for k, v in (await value("sources")).items()},
            axes=bracketsync.design_axes(getattr(axes, "axes", axes)),
            glyph=glyph,
        )

    async def _appeared(self, change, before, after) -> list:
        """The brackets ``change`` places, read on what ``derive`` will do
        once it is applied (G3R2-2): :func:`bracketsync.appeared_brackets`
        on a run of ``derive`` over :meth:`_fontAfter`, which only computes.
        ``None`` when that run fails (the caller keeps what the change says)."""
        touched = bracketsync.touched_brackets(change)
        if not touched and after is None:
            return []
        try:
            font = await self._fontAfter(change)
            derived = await bracketsync.derive(
                font,
                touched,
                (before or {}).get("rules"),
                (after or {}).get("rules") if after is not None else None,
            )
        except Exception:
            logger.exception("brackets: could not tell what a change places")
            return None
        had = (before if before is not None else await self._rulesNow()).get("rules")
        return bracketsync.appeared_brackets(derived, had, font.rules)

    async def _ruleProcessingOf(self, connection, change, before, after, confirmed=None) -> list | None:
        """The rule processing the brackets ``change`` places need, written
        with them (:meth:`_bracketsRuleProcessing`), or None. A change that
        writes the rule processing itself, to another than the brackets'
        one, in a font with brackets (as the change leaves them, those it
        places comprised): refused with the warning to confirm (g3-corr4,
        point 2), unless ``confirmed`` is the rule processing it writes."""
        axes = bracketsync.design_axes(getattr(await self.getData("axes"), "axes", []))
        skip = (await self.getData("customData") or {}).get(bracketsync.SKIP_EXPORT) or []
        placed = bracketsync.placed_brackets(
            change, (before or {}).get("rules"), (after or {}).get("rules") if after is not None else None, axes, skip
        )
        # What derive places, whatever the way (G3R2-2): a bracket glyph
        # whose info comes second, a pair of a rule made by hand touched.
        placed = bracketsync.placed_words(placed, await self._appeared(change, before, after))
        if before is not None and after is not None and list(before.get("featureTags") or []) != list(
            after.get("featureTags") or []
        ):
            tags = list(after.get("featureTags") or [])
            want = bracketsync.bracket_feature_tags(dict(await self.getData("customData") or {}), self._templateParameters())
            brackets = bracketsync.brackets_in_rules(after.get("rules")) + [
                tuple(pair.split(" → ", 1)) for pair in placed
            ]
            if brackets and tags != want and (confirmed is None or list(confirmed) != tags):
                raise ReadOnlyError(bracketsync.rule_processing_question(tags, want, brackets))
            return None  # the person's own choice: the brackets do not set it again
        tags = (after if after is not None else await self._rulesNow()).get("featureTags") or []
        return await self._bracketsRuleProcessing(connection, placed, tags)

    @remoteMethod
    async def hiveMakeItABracket(self, ruleIndex, parent, target, *, connection) -> bool:
        """The GlyphsApp panel's *Make it a bracket* for a pair of a rule made
        by hand before (Jérémie's decision of 9 December 2026, point 4): the
        same way as a pair written in Font info (the bracket made, the pair
        moved to the rule of its range), the same guards. The designer's
        (``edit``), written in the person's name, sent to every page."""
        self._checkCanEdit(connection, touched={EDIT})
        async with self._editSection():
            return await self._makeItABracketHeld(ruleIndex, parent, target, connection)

    async def _makeItABracketHeld(self, ruleIndex, parent, target, connection) -> bool:
        if not await self._glyphsCompatible():
            raise ReadOnlyError(glyphscompat.OFF)
        rules = (await self._rulesNow()).get("rules") or []
        if not (
            isinstance(ruleIndex, int)
            and 0 <= ruleIndex < len(rules)
            and bracketsync.substitutions_of(rules[ruleIndex]).get(parent) == target
            and isinstance(target, str)
            and target
        ):
            raise ReadOnlyError("this rule changed since the page read it: look again")
        font = await bracketsync.font_of_handler(self)
        touched = [(ruleIndex, parent)]
        refusal = await bracketsync.rules_refusal(font, rules, touched)
        if refusal:
            raise ReadOnlyError(refusal)
        said: list[str] = []
        derived = await bracketsync.derive(font, set(), rules, rules, touchedRules=touched, said=said)
        # What is placed, read on what derive does (G3R2-2).
        appeared = bracketsync.appeared_brackets(derived, rules, rules)
        ruleProcessing = await self._bracketsRuleProcessing(
            connection, [f"{parent} → {target}"] if appeared else [], font.featureTags
        )
        if ruleProcessing is not None:
            derived = await bracketsync.derive(
                font, set(), rules, rules, touchedRules=touched, ruleProcessing=ruleProcessing
            )
        if derived is None:
            # Never a click with no effect (lot g3-s5c): the gesture is made,
            # or the person is told why it is not, with nothing changed.
            raise ReadOnlyError(
                (" ".join(said) if said else f"{parent} → {target} could not become a bracket of {parent}")
                + " Nothing changed."
            )
        self._checkShape(derived)
        await self._writeDerived(derived, connection, ruleProcessing, font.featureTags)
        return True

    async def processExternalChanges(self, reloadPattern) -> None:
        """Changes from outside (the backend's branch moved: a merge, a
        restoration, a pull) are read again inside the font's section, after
        the edits already accepted are written (g3-corr3, after the Mac
        run): a reload never lands between a final edit's reading of the
        rules and its brackets brought in line (G3R-3), nor over an edit
        still waiting in the write queue. The pages are told beside
        (:meth:`reloadData`, G3R2-1): the section holds the server's own
        data only, never a page's answer."""
        async with self._editSection():
            await self.finishWriting()
            await super().processExternalChanges(reloadPattern)

    async def reloadData(self, reloadPattern):
        """Fontra's ``reloadData``, but the pages are told beside, not
        awaited (G3R2-1, audit g3-reverif2): Fontra waits, with
        ``asyncio.gather``, for each page's own reload, without a delay, and
        a call of the server to a page that closes stays pending for ever.
        Called inside the font's section (:meth:`processExternalChanges`)
        and in the write queue (an error), that wait held every final edit
        of the font, for everyone, until the server restarted. The server's
        data is dropped here, as Fontra drops it (read again from the
        backend at the next request); each page is then sent its reload as
        Fontra sends it, the answer waited for beside
        (:meth:`_beside`), as ``broadcastChange`` sends a change."""
        if reloadPattern is None:
            # A reloadPattern being None means: reload everything
            self.localData.clear()
        else:
            # Drop local data to ensure it gets reloaded from the backend
            for rootKey, value in reloadPattern.items():
                if rootKey == "glyphs":
                    if value is None:
                        value = sorted(self.glyphMap)
                    for glyphName in value:
                        self.localData.pop(("glyphs", glyphName), None)
                else:
                    self.localData.pop(rootKey, None)
        connections = []
        for connection in self.connections:
            subscribePattern = self._getCombinedSubscribePattern(connection)
            connReloadPattern = (
                patternIntersect(subscribePattern, reloadPattern) if reloadPattern else None
            )
            if connReloadPattern or connReloadPattern is None:
                connections.append((connection, connReloadPattern))
        if not connections:
            return
        logger.info(
            f"broadcasting external changes to {len(connections)} "
            f"clients: {reloadPattern if reloadPattern is not None else 'reload everything'}"
        )
        for connection, connReloadPattern in connections:
            self._beside(connection, "reloadData", connection.proxy.reloadData(connReloadPattern))

    async def _processWritesOneCycle(self) -> None:
        """Fontra's write cycle, but a write that fails tells its page
        beside (G3R2-1): Fontra awaits the page's ``messageFromServer`` in
        the write queue, and ``finishWriting``, inside the font's section,
        waits for the queue. The edit is taken back as Fontra does
        (:meth:`reloadData`)."""
        while self._dataScheduledForWriting:
            writeKey, (writeFunc, connection, reloadPattern) = popFirstItem(
                self._dataScheduledForWriting
            )
            logger.info(f"write to backend -- {funcName(writeFunc)} {writeKey}")
            try:
                await writeFunc()
            except Exception as e:
                logger.exception("exception while writing data: %r", e)
                await self.reloadData(reloadPattern)
                if connection is not None:
                    self._tell(
                        connection,
                        "The data could not be saved due to an error.",
                        f"The edit has been reverted.\n\n{e!r}",
                    )
                else:
                    # No connection to inform, let's error
                    raise
            await asyncio.sleep(0)

    @remoteMethod
    async def putBackgroundImage(self, imageIdentifier, data, *, connection) -> None:
        # A background image belongs to a glyph's layer: "edit".
        self._checkCanEdit(connection)
        await super().putBackgroundImage(imageIdentifier, data, connection=connection)

    # --- attribution -----------------------------------------------------------

    async def scheduleDataWrite(
        self, writeKey, writeFunc, connection, reloadPattern=None
    ):
        if self._dataScheduledForWriting is None:
            # Fontra's way when its write task is no longer running, but the
            # page told beside (G3R2-1): this is called inside the section.
            await self.reloadData(patternFromPath(list(writeKey) if isinstance(writeKey, tuple) else [writeKey]))
            self._tell(
                connection,
                "The data could not be saved.",
                "The edit has been reverted.\n\n"
                "The Fontra server got itself into trouble, please contact an admin.",
            )
            return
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
