"""A bench for the brackets kept in line by the server (audit G3-1, G3-8):
a HiveFontHandler (the server's handler, its guards and its sync) over a
.fontra package of HiveTest as the import makes it, and connections of a
designer (``edit`` only) and of a manager. The panel's changes are made as
the panel makes them (glyphs only: ``bracketsync.bracket_glyph``, the
Python twin of ``bracketGlyph`` of ``glyphsapp.js``)."""

from __future__ import annotations

import asyncio
import copy
from types import SimpleNamespace

from fontra_hive import bracketsync as bs
from fontra_hive.access import Access, HiveUser

EDIT_ONLY = frozenset({"read", "edit", "branch", "snapshot", "comment"})
MANAGER = EDIT_ONLY | {"fontsettings", "kerning", "plugindata", "merge"}


def run(coro):
    return asyncio.run(coro)


class _Connection(SimpleNamespace):
    __hash__ = object.__hash__
    __eq__ = object.__eq__


def connection(user: str):
    sent = []
    reloaded = []
    told = []  # (headline, message): Fontra's messageFromServer (g3-corr4)

    async def externalChange(change, isLiveChange):
        sent.append(change)

    async def reloadData(pattern):
        reloaded.append(pattern)

    async def messageFromServer(headline, message):
        told.append((headline, message))

    return _Connection(
        authorizationToken=f"token-{user}", clientUUID=f"c-{user}",
        proxy=SimpleNamespace(externalChange=externalChange, reloadData=reloadData, messageFromServer=messageFromServer),
        sent=sent, reloaded=reloaded, told=told,
    )


class Bench:
    """``async with Bench(package) as b``: ``b.handler``, ``b.designer``
    (edit only), ``b.manager``."""

    def __init__(self, package):
        self.package = package

    async def __aenter__(self):
        from fontra.backends import getFileSystemBackend

        from fontra_hive.fonthandler import HiveFontHandler

        accesses = {
            "token-mei": Access(HiveUser("mei", "Mei", "mei@example.com"), "designer", EDIT_ONLY),
            "token-zoe": Access(HiveUser("zoe", "Zoé", "zoe@example.com"), "manager", MANAGER),
        }
        backend = getFileSystemBackend(self.package)
        # No file watcher (g3-corr3, after the Mac run of 11 December 2026):
        # the server's backend (GitFontraBackend) polls the branch's head and
        # keeps its pending edits on top; Fontra's .fontra backend watches
        # the folder, and on macOS reports the package written just before
        # the bench opened it (by another backend: with_hand_rule) as an
        # external change, which it reads again from the disk over what
        # waits in its own 0.2 s write scheduler: an edit just made was lost
        # under the test (the sandbox's watchfiles never reports anything).

        async def watchExternalChanges(callback):
            return None

        backend.watchExternalChanges = watchExternalChanges
        self.handler = HiveFontHandler(
            backend=backend,
            projectIdentifier="HiveTest",
            metaInfoProvider=None,
            accessForToken=accesses.get,
        )
        await self.handler.startTasks()
        self.designer, self.manager = connection("mei"), connection("zoe")
        for c in (self.designer, self.manager):
            self.handler.connections.add(c)
            # Each page subscribes to the changes of what it shows.
            self.handler.clientData[c.clientUUID] = {}
        return self

    async def __aexit__(self, *exc):
        await self.handler.finishWriting()
        await self.handler.aclose()

    # --- what the panel sends -------------------------------------------------------

    async def axes(self):
        return bs.design_axes((await self.handler.getData("axes")).axes)

    async def bracket(self, parent, box, name=None):
        """The change *Add bracket layer* sends, and its rollback (the undo)."""
        from fontra.core.classes import unstructure

        glyphMap = await self.handler.getData("glyphMap")
        name = name or bs.first_free_name(parent, glyphMap)
        sources = {k: unstructure(v) for k, v in (await self.handler.getData("sources")).items()}
        glyph = bs.bracket_glyph(
            name, parent, unstructure(await self.handler.getGlyph(parent)), sources, box, await self.axes()
        )
        change = {"c": [{"p": ["glyphs"], "f": "=", "a": [name, glyph]}, {"p": ["glyphMap"], "f": "=", "a": [name, []]}]}
        rollback = {"c": [{"p": ["glyphs"], "f": "d", "a": [name]}, {"p": ["glyphMap"], "f": "d", "a": [name]}]}
        return name, change, rollback

    async def unbracket(self, name):
        """The change *Delete* sends, and its rollback."""
        from fontra.core.classes import unstructure

        glyph = unstructure(await self.handler.getGlyph(name))
        change = {"c": [{"p": ["glyphs"], "f": "d", "a": [name]}, {"p": ["glyphMap"], "f": "d", "a": [name]}]}
        rollback = {"c": [{"p": ["glyphs"], "f": "=", "a": [name, glyph]}, {"p": ["glyphMap"], "f": "=", "a": [name, []]}]}
        return change, rollback

    async def edit(self, change, rollback, who=None, label="edit"):
        await self.handler.editFinal(change, rollback, label, True, connection=who or self.designer)
        await self.handler.finishWriting()

    async def confirmed(self, change, rollback, tags, who=None, label="edit"):
        """The same change sent again once the person confirmed the warning
        of a rule processing (g3-corr4, point 2): what Hive's page sends."""
        await self.handler.hiveEditFinalConfirmed(
            change, rollback, label, True, tags, connection=who or self.manager
        )
        await self.handler.finishWriting()

    async def rules(self):
        from fontra.core.classes import unstructure

        return unstructure(await self.handler.getData("conditionalSubstitutions"))

    async def pairs(self):
        found = {}
        for rule in (await self.rules()).get("rules") or []:
            for parent, replacement in (rule.get("substitutions") or {}).items():
                found.setdefault(parent, []).append((replacement, rule.get("name")))
        return found

    async def glyphMap(self):
        return dict(await self.handler.getData("glyphMap"))


def rules_change(before: dict, after: dict):
    """The change Font info sends for its rules (recordChanges: the list
    replaced), and its rollback."""
    return (
        {"p": ["conditionalSubstitutions"], "f": "=", "a": ["rules", copy.deepcopy(after["rules"])]},
        {"p": ["conditionalSubstitutions"], "f": "=", "a": ["rules", copy.deepcopy(before["rules"])]},
    )
