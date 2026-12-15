<p align="center">
  <a href="https://fontrahive.com"><img src="src/fontra_hive/client/icons/hive-icon.png" alt="Fontra Hive" width="160"></a>
</p>

# fontra-hive

Git-backed storage and team collaboration plug-in for [Fontra](https://fontra.xyz),
the open-source, browser-based font editor. It is the open part of
[**Fontra Hive**](https://fontrahive.com), Fontra for Teams
(beta, by invitation).

**Status: phase 0, work in progress.** What exists today:

- `fontra_hive.gitstore.GitRepoStore` — one *bare* git repository per project.
  Every commit's tree is a complete `.fontra` package, so `git clone` of a
  project gives a folder Fontra opens as is. Atomic commits with
  compare-and-swap on the branch reference, branches, annotated tags,
  per-path history, tree diffs, import/export. Pure Python (dulwich), no
  shell, no working tree.
- `fontra_hive.backend_git.GitFontraBackend` — a Fontra backend that reads and
  writes a branch. It reuses Fontra's own `.fontra` serialisation untouched
  (the files committed are byte-for-byte what `FontraBackend` writes on disk),
  groups edits into commits authored by the user who made them, and detects
  changes made to the branch by someone else.
- `fontra hive-dev <folder>` — a development project manager (no
  authentication) serving every `<name>.git` repository of a folder, one
  project per branch (`Name`, `Name@branch`).
- Comments: numbered topics pinned to a point of a glyph's source, or about
  the font as a whole, kept on `refs/hive/comments` (see below).
- `fontra-hive` — a small CLI: `init`, `import`, `export`, `log`, `branches`,
  `branch`, `tag`, `diff`, `snapshot`, `pull`, `push`, `remote-status`.
- `fontra_hive.remote` — remote git repositories (GitHub, GitLab…): pull a
  remote branch into `upstream/<branch>`, push a branch's changes back as one
  commit (see "Remote git repositories" below). Engine only, no interface yet.

Fontra itself is not modified: the plug-in registers through the
`fontra.projectmanagers` entry point and uses public backend APIs only.

## How it fits together

```
browser  ──websocket──▶  Fontra server (unmodified)
                            └── hive-dev ProjectManager
                                  └── FontHandler per project@branch
                                        └── GitFontraBackend
                                              └── GitRepoStore  ──▶  <name>.git (bare)
```

The commercial side of Fontra Hive (accounts, roles, hosting) lives in
separate services that talk to the Fontra server over HTTP; nothing of it is
in this repository.

## Can I run this myself?

Yes. Two project managers are registered, and only one of them needs the
accounts service:

| Project manager | Roles come from | Needs the accounts service |
| --- | --- | --- |
| `fontra hive` | the accounts service | yes |
| `fontra hive-dev` | a JSON file on disk | no |

`hive-dev` needs nothing external: a folder of bare repositories and a
`hive-dev-users.json` beside them. You keep the whole collaboration side —
several people in one font at once, a commit per person, branches, merge with
conflicts glyph by glyph, history, snapshots, comments and the five roles.
"Try it" below sets it up; "Accounts and roles (development)" describes the
file and the roles.

> [!WARNING]
> `hive-dev` is named after what it was written for: development and tests.
> It has had no security review and comes with no support. Its sign-in page
> lists the users and lets you pick one, with **no password**, and the cookie
> is plain. Put it behind a VPN, an SSH tunnel, or a reverse proxy that does
> its own authentication — not on the open internet as it stands.

What only the accounts service does: sign-up, passwords and password reset,
invitations by email, guest accounts, pull and push to a GitHub repository,
plans and billing. If you need those, there are two ways — the hosted service
at [fontrahive.com](https://fontrahive.com), or a private deployment against
the accounts API, which can be licensed: get in touch with U+Type. Either way
the git side is the same code as here, so nothing has to be migrated but
identity.

## Try it

```bash
# 1. Fontra from source, in a virtualenv (Python >= 3.11, Node >= 24):
#    see https://github.com/fontra/fontra#install-from-the-source-code
git clone https://github.com/fontra/fontra.git && cd fontra
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt && pip install -e .

# 2. this plug-in, in the same virtualenv (do not `pip install fontra`:
#    the PyPI package of that name is unrelated to the editor)
cd ../fontra-hive
pip install -e ".[dev]"

# create a project repository from an existing .fontra package
fontra-hive init repos/MyFont.git path/to/MyFont.fontra

# serve it
fontra --launch hive-dev repos
# then open  http://localhost:8000/  → project "MyFont"

# meanwhile, in another terminal
fontra-hive log repos/MyFont.git                 # commits, newest first
fontra-hive log repos/MyFont.git --path glyphs/A.json
fontra-hive branch repos/MyFont.git bold-extension
fontra-hive tag repos/MyFont.git v0.1 --message "sent to client"
fontra-hive snapshot repos/MyFont.git "Proofs sent to client"
fontra-hive log repos/MyFont.git --snapshots      # commits grouped by snapshot
fontra-hive export repos/MyFont.git v0.1 out/MyFont-v0.1.fontra
git --git-dir repos/MyFont.git log --stat          # it is a normal git repo
```

Edits made in the editor are committed about two seconds after the last
change (`--commit-delay`), one commit per user, and at most one commit per
user every 5 seconds (`--commit-max-interval`; the edits in between go into
the next one, `0` for a commit after each pause). A snapshot, a merge, a
restoration or closing the project commits at once. Open
`MyFont@bold-extension` to edit the branch.

### Big fonts (CJK) and the size of the repository

A commit is computed in a thread: the editors of the server go on meanwhile,
even on a font of 60,000 glyphs. Its objects are first written one file each
("loose"); on a CJK font the folder of the glyphs alone is 1.5 MB per commit
until git packs it, after which two versions cost a few dozen bytes. The
server packs a repository by itself every few dozen commits, with the `git`
command when it is installed (install it: without git, the objects are
packed without deltas, which saves little room).

If you host Hive yourself, you may also pack every project by hand, or each
night, while the server runs:

```bash
fontra-hive gc repos/*.git
```

`gc` puts everything into one pack; an object no reference reaches (an
abandoned commit) is kept and removed after two weeks, as git does. A
repository that grew before this version (a gigabyte a day on a CJK font)
shrinks back to about the size of the font with one `fontra-hive gc`, or by
itself the first time it is edited after the update.

## Accounts and roles (development)

Put a `hive-dev-users.json` next to the repositories (or pass `--users FILE`)
and the development server gets accounts, following GitHub's model: users
with a unique username and an email; organizations with owners and members;
projects owned by a user or an organization, with outside collaborators. A
person's role on a project is the highest of: admin (owner of the project or
of its organization), the organization's `base_role` (member), their
collaborator role. See `hive-dev-users.example.json`.

```bash
cp hive-dev-users.example.json repos/hive-dev-users.json   # then edit it
fontra --launch hive-dev repos
```

- `/` shows a sign-in page listing the users. **No password**: anyone who can
  reach the server can sign in as anyone, so put your own authentication in
  front of it (see "Can I run this myself?" above). *Log out*:
  `/hive/logout`.
- The project list only shows the projects you have a role on; opening
  another one is refused.
- Roles: observer (read), reviewer (+ comment), designer (+ edit, restore,
  branch, snapshot), manager (+ merge, tag, export, invite), admin (+ rename,
  trash, delete). They apply **per connection** in the one shared
  `FontHandler` of a project, so live collaboration keeps working: an
  observer gets Fontra's read-only mode (lock icon) and any edit they send
  is refused before it is written or broadcast; the Hive routes (history,
  Restore, snapshots) check the same capabilities.
- **Beyond the glyph.** Three more capabilities, which designers have by
  role: `fontsettings` (font info, units per em, axes, sources, features,
  conditional substitutions, status definitions, the font's custom data
  except the plug-ins' keys), `kerning` (groups included) and `plugindata`
  (the custom data plug-ins write: `umarks.*`, the project's glyph sets).
  A project can keep each one to managers and admins, or to a list of
  designers (hive-api's project settings; in the development file,
  `"writers": {"fontsettings": "managers", "kerning": ["fabio"]}` on a
  project). Each change is read path by path (`fontra_hive.writedomains`)
  and refused as a whole if one part falls in a domain the person may not
  write; a top-level key of the font this table does not know counts as
  font settings. Font info opens in Fontra's read-only mode for them (for
  that connection only), the editor's kerning tool is greyed, and the
  font's snapshot ("Snapshot…" with no glyph selected) takes `fontsettings`.
- **The default branch, and branches kept to some people**
  (`fontra_hive.branchaccess`). Writing the default branch directly takes
  `editdefault`, which designers have by role; a project can keep it to
  managers and admins, or to a list of designers (hive-api's project
  settings, *Who can edit main directly*; in the development file,
  `"writers": {"editdefault": "managers"}`). The others open it read-only,
  with a banner ("main is protected on this project. Work on a branch.")
  and *New branch…*; merging into it stays `merge`. A branch's maker,
  managers and admins can keep it to some people (*Who can edit this
  branch…* in the branch menu and on the project's page; `writers` in the
  branch's information, `GET`/`PUT /api/hive/projects/<p>/branches/writers?branch=`):
  the others read it, and their writes are refused with "This branch is
  Ana López's. Ask them to add you." Managers and admins always write it; a
  person who left the project writes nothing. Beside the usernames of its
  maker and its list, a branch keeps their accounts (hive-api's `uid`;
  `uids` in the branch's information, `"uid"` of a user in the development
  file): a username freed by a deleted account and taken by someone else
  does not inherit the branch. A branch written before has its accounts
  completed at the next write (its list, a merge by one of its people). The same check guards the
  editor's edits (asked at each edit: a setting changed while the branch is
  open counts at once, and so does a new default branch, read from the
  connection's access, in the development file `"defaultBranch"`),
  restoring a glyph or the font, both snapshots, a
  merge into the branch (*Update from main* included) and `hive-write`. An
  older hive-api that does not decide `editdefault` leaves the default
  branch open.
- A name written with a control character or a line break (a glyph, a
  source, an axis, a kerning group, a layer, a key of the custom data) is
  refused the same way, for everyone: "A name cannot contain a line break
  or a control character". Other texts (font info, features, notes) may
  hold line breaks, and a name made before can still be fixed or deleted.
- With hive-api, the capabilities are those of the role that hive-api also
  lists for that person and project (`/api/internal/access`): the accounts
  service can take some away, never add one, and its `notice` (why) is
  passed on in `…/access`. Every route that writes into a project's fonts
  needs one of `edit`, `branch`, `snapshot`, `merge`, `tag` (and a font's
  snapshot `fontsettings` too);
  `tests/test_capabilities.py` walks all of them.
- Every edit is committed under the name of the person who made it, with a
  pseudonymous address (`<username>@hive`), never their real email: open the
  same project in two browsers as two users and the glyph history shows both.
- The file is re-read when it changes: roles can be edited while the server
  runs. Without the file, nothing changes (no sign-in, one author, everyone
  may edit).

In Fontra's views (editor, font overview, font info, settings, project
list), which Hive serves with its own script added (Fontra is not modified):

- **your chip** at the right of the top bar, with a menu: name, username,
  email and role, *My projects*, *Share…*, *Sign out*;
- **who else is on the project**: avatars next to the project name, and
  where each person is ("editing “A”", "in the font overview", branch)
  in the tooltip and in the menu. Each open view sends a heartbeat every
  5 s; someone disappears 20 s after their last one;
- a **Read only · observer** badge when your role cannot edit (next to
  Fontra's own lock icon);
- **the branch pill** (`⎇ main ▾`) next to the project name, tinted amber
  off the default branch: the project's branches, each with how it compares
  with the default branch ("2 ahead · 1 behind main"), its latest change and
  who is on it; a click opens the same view on that branch (only the
  `project` parameter of the URL changes, so the editor keeps its glyph and
  text). *New branch…* (designers and up) starts from the current branch,
  the default one or a snapshot, and includes edits not yet committed. The
  × of a branch deletes it (managers and admins, or whoever made it; never
  the default branch, nor a branch someone has open): a branch whose
  changes are not all in the default branch is kept as an `archive/<name>`
  tag, listed under *Deleted branches* (folded) with who deleted it and
  when; *Restore* brings it back, under its name or another one (managers
  and admins, whoever deleted it, or whoever made it: the same username
  and the same account, which the archive keeps). The project page of
  the home page lists the branches too (open, delete, new branch, deleted
  branches, *Merge…*) and downloads from any of them, or from a snapshot
  as it was named (`export?ref=snapshot/<name>`: a snapshot's tag only);
- **merging**: off the default branch, the pill's menu has *Merge into
  main…* (managers and admins), *Update from main…* and *Take from
  branch…* (anyone who can edit the branch open). The dialog starts with a
  choice: *Everything* says what the merge brings (glyphs changed on each
  side, those changed on both but in different sources, merged
  automatically, the changes beyond the glyph with their domain, and why
  the person cannot merge when a domain is kept from them) and lists the
  conflicts, each glyph drawn as it is on both
  sides, with a choice for each: keep one side or take the other; *Only…*
  takes a part of the branch (see "The dialog of a partial merge" below).
  See "Merging" below;
- **File › Share…**: the members of the project and where their role comes
  from (owner, organization, collaborator). Managers and admins can add
  people, change or remove collaborators; in development this writes
  `hive-dev-users.json` (invitations by email come with hive-api). A project
  always keeps at least one admin;
- the **Glyph history** plug-in registers itself: no more *Application
  settings → Plugins* by hand;
- opening a view without being signed in goes to the sign-in page, then
  back to the page you asked for.

Routes: `GET /api/hive/me` (who is signed in), `GET
/api/hive/projects/<name>/access` (your role and capabilities), `POST
/api/hive/projects/<name>/presence` (heartbeat, answers with the others),
`GET|POST /api/hive/projects/<name>/members`.

## With hive-api (real accounts)

`fontra hive` is the project manager of the hosted service: people, roles
and invitations come from hive-api, a separate accounts service of Fontra
Hive (proprietary, not part of this repository), the fonts from git as above.

```bash
# terminal 1 — hive-api, told the address people use:
HIVE_DEBUG=1 HIVE_PUBLIC_URL=http://localhost:8000 python manage.py runserver 8001

# terminal 2 — Fontra with Hive, relaying /api/* to hive-api:
fontra --launch hive repos --api http://127.0.0.1:8001
```

- Projects are `owner/name` (a person's or an organization's), as in
  hive-api, and `owner/name@branch` for a branch. A project's repository is
  `repos/<uid>.git`, after hive-api's stable project id: renaming a project
  moves nothing. The first time a project is opened, its repository is made
  with an empty font. To start from an existing font instead:
  `fontra-hive init repos/$(fontra-hive repo-of owner/name) MyFont.fontra`.
- **Hive's home page** (`/` once signed in) replaces Fontra's project list:
  your projects (grouped by owner, open in one click, trash and restore),
  **New project** (yours or an organization's you own; empty, or from a
  font: a `.zip` of a `.designspace` with its UFOs, `.ufo`, `.fontra` or
  `.glyphspackage`, or a single `.ttf`/`.otf`/`.woff2`/`.glyphs`… file, any
  format Fontra reads, converted to `.fontra`), project settings (rename,
  description, people and invitations, import a font again as a new
  version, trash), organizations (create, members and roles, base role,
  invitations) and your profile (name, photo, password, where you are signed
  in). Pending invitations show as a banner, accepted in one click.
  Importing is `POST /api/hive/projects/<owner%2Fname>/import` (multipart
  `file`, admins who may edit; up to 300 MB; converted and committed off the
  event loop). A failed import creates nothing: the
  project then has no repository (`GET …/repository` says so without
  creating one), and its page offers to import again or start with an empty
  font instead of opening on an empty font.
- **Fonts from Glyphs.** A `.glyphs` (or a zipped `.glyphspackage`) is kept
  in the project under `hive/glyphs/` (the template the font is exported to
  Glyphs into), and a pass after the conversion
  (`fontra_hive.glyphsimport`) puts into the `.fontra` what Fontra's model
  leaves out: glyphs not exported → `public.skipExportGlyphs` in the font's
  custom data; bracket layers → a glyph `<base>.BRACKET.varAlt01` (the name
  fontc gives it; a source per master, an implicit one copied from a master
  without a bracket layer), a rule in *Conditional substitutions* (`rvrn`)
  and `com.fontrahive.bracket` in the replacement's custom data (parent,
  layers of origin, `axisRules`, implicit sources); colors → development
  statuses (one definition per color the font uses, labelled with Glyphs'
  name, a status on each source; the definitions the project already has,
  on its default branch, stay in their order with their values, a color
  matched by its RGBA, a new color added at the end, so a merge of the
  import does not change what the statuses of the project mean); metrics keys →
  `com.fontrahive.metricsKeys` (`{left, right, width}`) in the custom data
  of the glyph, and of a source for a layer's keys. The feature code of a
  Glyphs file is read first as data (`fontra_hive.glyphsfeatures`:
  prefixes, classes and features, disabled ones included,
  `xyz.fontra.invalid-features`, custom parameters): an `include` can only
  name a file of the upload, as for UFOs, or the import is refused (422).
  The template is kept without `xyz.fontra.invalid-features`, and a
  `.fontra` uploaded with one under `hive/` keeps it only under the same
  rules (size, one template, feature code). The pass works on a copy of the
  package, which takes its place only when all of it went through:
  otherwise the font is imported as converted, and the import's answer says
  so (`warnings`, shown on the page). *Glyphs (.glyphs)* in
  the Download writes all of it back (`fontra_hive.glyphsexport`): a font
  imported then exported is the file it came from. Its TTF and WOFF2 are
  compiled by fontc from that `.glyphs`, as Glyphs compiles it (instances,
  custom parameters, brackets), the package itself taking over if fontc
  stops; the template's feature code is checked before the export opens
  it, and the `.glyphs` written before fontc compiles it. A replacement
  glyph goes back into its parent only when its bracket info is the
  import's and its layers go to free places of the parent; otherwise it is
  written as a glyph, and the Download's summary says so. **Import into a new branch…** (Branches menu, or *Import a font* in the project's settings; admins;
  `POST …/import?branch=<name>`) makes a new branch from the head of the
  default branch with the uploaded font and its Glyphs source: the way back
  from production, merged in part (*Font settings only*, *Kerning only*,
  some glyphs). A project imported from Glyphs before this pass catches up
  the same way: its `.glyphs` into a new branch, then *Font settings only*
  and the glyphs wanted back. Not for a project that follows a Git
  repository: neither the settings nor the menu offer it, and the route
  (and its check) answer 403.
- **Glyphs settings, and fonts born in Hive** (`fontra_hive.glyphssettings`).
  The import also puts the settings of the Glyphs file into the package:
  what Fontra's font info already has (licence URL, description, sample
  text; fsType, *Use Typo Metrics*, version string, Unicode ranges… in
  `FontInfo.customData`; hhea, typo, win, underline… of each master in its
  source's `customData`, under the UFO names of Fontra's font info, by
  glyphsLib's own table of custom parameters) in Fontra's fields; the rest
  in three keys of the font's custom data, as the file has them:
  `com.fontrahive.glyphs.instances`, `com.fontrahive.glyphs.customParameters`
  (also in a source's custom data, for a master's own) and
  `com.fontrahive.glyphs.properties`. Font settings, like the template. The
  export writes into the `.glyphs` each part of the settings changed in
  Hive (font info, axes, masters, instances, custom parameters, properties)
  and keeps the template's text for the others; a master added in Hive
  gets its layers and its kerning, a master deleted leaves with its. A
  package imported before these keys exports as before. *Glyphs (.glyphs)*
  is offered for every version of every project (`export-formats` says, per
  branch and snapshot, `{name, template}`): a font born in Hive is written
  into a skeleton built from its settings (Glyphs 3, `.appVersion` 3532, one
  instance per master unless the instances key says otherwise, *Axis
  Mappings* for every axis when one has a mapping, components frozen with
  `alignment = -1`); nothing is written into the project. A source of one
  glyph where the font has no master (Fontra's *Add source*) is written as
  a brace layer (`{600}`, `attr.coordinates`), with or without template; a
  glyph with glyph axes as a smart glyph when each of its sources is at a
  pole (between the poles, fontra-glyphs refuses the glyph and the report
  says so: `tests/test_glyphs_brace.py`). A font with a
  discrete axis is downloaded as one `.glyphs` per value (per combination),
  zipped (`<name>-glyphs.zip`, each `<name>-<axis>-<value>.glyphs` with all
  the font has in common; an axis' name longer than 40 characters enters it
  cut, followed by 8 digits of its hash, `export.axis_in_file`), at most 64 files (`export.MAX_COMBINATIONS`; a
  value given twice counts once): beyond, the Download, the GlyphsApp panel
  and `glyphs-file` refuse with one sentence. Its TTF and WOFF2 are still
  compiled from the package, not from that `.glyphs`. Fontra has no glyph order: a skeleton
  follows `public.glyphOrder` when the font has it (a UFO's), with the
  *glyphOrder* parameter, else Glyphs' standard order (category,
  subcategory, script, Unicode); a font with template keeps the template's.
- **The GlyphsApp panel** (editor plug-in, `client/plugin/glyphsapp.js`):
  what a font of Glyphs keeps that Fontra's panels do not show. For the
  selected glyph: *Export* (a font setting: greyed, with the reason, without
  *Font settings*; a bracket glyph follows its parent), one color for all
  its sources, *Other Glyphs color…*, its brackets ("dollar [600] · Weight
  600–900"), and in a bracket glyph a banner back to its parent with its
  range, changed on the spot; on the canvas, a notice where a bracket is
  used. **Add bracket layer** makes a bracket in Hive as the import makes
  one: `<glyph>.BRACKET.varAltNN` (the first number free), a source per
  master of the glyph, copied from its own layer there (to draw), its
  `com.fontrahive.bracket` (no `layers` yet: the export writes its sources
  as new bracket layers of the parent, with their layer ids, named by
  their range, `[600]` or `[600‹wg, wd‹50]`), and the parent's pair in the
  rule of its range (`rvrn` for a font's first rule; for a parent not
  exported, no rule, and the bracket joins the glyphs not exported). A
  range that is empty or overlaps another bracket of the glyph is refused.
  **Delete** (under the parent, or in the bracket's banner) takes the
  bracket glyph, its sources and its rule away. Each is one change of the
  font (the server checks the glyph and the rule together: *Font
  settings*) and one undo, on the parent. A bracket made in Hive goes the
  way of one from GlyphsApp: the Download in Glyphs, *Import into a new
  branch*, the merge, the TTF and WOFF2 (`rvrn`), *Restore*
  (`tests/test_glyphs_brackets_circuit.py`). With no glyph: the instances, the custom parameters Fontra has
  no field for, of the font or of a master (*Custom parameters* ▸ *Font* or
  *Master …*: the master's in the custom data of its source; values in
  Glyphs' notation, read before being written), the properties Fontra has
  no field for (`com.fontrahive.glyphs.properties`: a value, or a value per
  language for a localized one; for one Font info has a field for, only
  its other languages, the main one staying Font info's), the
  default master when it is not the first of an exported file, and, for a
  font without Glyphs source, that its instances and parameters do not go
  into the Download's fonts (`GET /api/hive/projects/{name}/glyphs-file`).
  In the font overview, the grid's cells are marked (`client/views/
  overview-marks.js`): a glyph not exported greyed, `[ ]` on a parent of
  brackets, "dollar [600]" in a bracket glyph's tooltip; Fontra's cells,
  order and names are kept.
- **Metrics keys and Update metrics** (`fontra_hive.metricskeys`, the
  GlyphsApp panel). The keys the import keeps (`com.fontrahive.metricsKeys`)
  are written in the panel, on the glyph and on its current source (the
  source's goes first): `=E`, `=E+10`, `=E-10`, `=E*1.2`, `=E/2` (one
  operation), `=|E` (the other side of E; not for the width), `=40`, and on a
  source `==E` (E as it is on that source). Anything else is not applied and
  is said, and the key stays. A glyph name with a `-` (`a-cy`) is the glyph
  when the font has it; a name does not start with a digit. The reference is
  measured on the true bounds of its curves, components included, at the
  location of each source; a source at an italic angle is not computed (it is
  said). Left moves the drawing (and the width follows), right changes the
  width, width has the last word; half values round up; "out of sync" is a gap
  above 0.5. A cycle (X → Y → X) is refused and named; a glyph the font does
  not have is named; so are a number a key says or gives beyond 1,000,000
  units (`MAX_UNITS`), a drawing beyond 10⁹ units, a chain of more than
  100 glyphs following one another (`MAX_CHAIN`), and a key longer than 256
  characters, spaces included (`MAX_KEY_CHARACTERS`). The sentences quote a
  key, and the glyph it names, on 40 characters at most. Whatever else stops the
  calculation of one glyph is said for that glyph: the others are calculated. The panel's *Update metrics* does the selected glyph or the
  glyphs of the text (one undo each, as one edit); *the whole font…* shows how
  many glyphs do not follow their keys, then the server does them in one commit
  in your name (`Update metrics: N glyphs`, `Hive-Glyphs:` up to 200 names),
  which Font history can restore. `GET /api/hive/projects/{name}/metrics
  ?branch=&glyphs=` (read; `glyphs` a JSON list of at most 300 names) says
  what does not follow (each key cut at 40 characters; at most 4 MB,
  `MAX_ANSWER_BYTES`: the glyphs beyond are counted, not listed, an entry
  too heavy for what is left is skipped and the next ones listed; written in
  the history's thread, the event loop only sends it); `POST …/metrics/update?branch=` (edit; not on a
  branch that follows a remote) writes it. Both look at the font as committed:
  edits not yet saved are not seen, and asking commits nothing (the panel
  asks 600 ms after each pause; `glyphs-file` neither); *Update metrics* of
  the whole font commits the edits in waiting first, in the commit thread,
  then its own commit, through the backend of the font open when it
  commits (one closed or opened meanwhile included; a closed backend commits
  nothing): in its commit thread, after what waits, computed again if what
  went first wrote one of its glyphs (else committed on top as computed), so
  that nothing in waiting goes back on top of it (*Restore* and *Restore
  font* commit the same way, computed again whenever the branch moved). Export is not touched: keys travel as
  they are, and the widths and bearings are those Update wrote in the layers.
- Signing in: `/` is the sign-in page (username or email, password);
  `/invitation#<token>` accepts an invitation and creates the account (the
  only way to sign up); `/forgot-password` and `/reset-password#<token>` do
  what they say; `/hive/logout` signs out. hive-api sets two HttpOnly
  cookies; this server checks the short one (`hive_access`, 15 min) with
  hive-api's public key and asks hive-api for the role, kept 10 s. The views
  renew the cookie every 10 minutes while open. A deployment can show its
  own landing page at `/` instead of the plain sign-in page:
  `$HIVE_LANDING_FILE` names an HTML file that keeps the sign-in and
  waiting-list elements (`#login`, `#request`…) and loads
  `/hive/account/account.js` (fontrahive.com's is in hive-api).
- **File › Share…** invites by username or email (an email with a link),
  changes roles up to your own, cancels invitations, removes people.
- This server relays `/api/*` (except its own `/api/hive/*` and hive-api's
  `/api/internal/*`) to hive-api: one address for the browser, and cookies
  that just work. In production a reverse proxy can do it instead
  (`--no-proxy`). `--service-key` (or `$HIVE_SERVICE_KEY`) must match
  hive-api's; `--issuer` (or `$HIVE_PUBLIC_URL`) checks the tokens' issuer.
- If hive-api does not answer, the Hive routes say 503 and new connections
  are refused; open ones keep working with the roles last known.

For a first try: create a staff account in hive-api (`python manage.py
createsuperuser`), then an organization, its members and a project in the
admin (`http://localhost:8000/api/admin/`), or invite people with `python
manage.py invite someone@example.com --project owner/name --role designer`
(the link is printed; emails go to hive-api's console in development).

## Glyph history in the editor (plug-in)

The package also ships an editor plug-in: a "Glyph history" panel in the right
sidebar listing every commit that touched the selected glyph (with no glyph
selected, it becomes "Font history": the changes of the whole font), one compact
line each (author, message, date; the full message, sha and time in the
tooltip), refreshed as you edit. It uses Fontra's editor plug-in mechanism
and is served by the Fontra server itself under `/hive/plugin/`.

- **Preview a version on the canvas.** Hover a commit: that version of the
  glyph is drawn in a soft amber over the glyph itself, in glyph coordinates, so
  the two outlines can be compared point by point; moving off the row
  removes it. Click to keep a version on the canvas ("pinned", drawn
  stronger; hovering other rows still shows them, paler, and leaving them
  comes back to the pinned one). A version not yet loaded is fetched after
  120 ms of hover, so sweeping over the list costs nothing; loaded versions
  (the eight most recent ones are fetched in the background when the list
  is shown) appear at once. The old version is drawn as Fontra draws it
  (`client/plugin/versionglyph.js`), with Fontra's own classes called on
  that version's data: at the canvas's position (the source shown, or
  between sources), the layer being edited as it is when the old version
  has it; each component is its base glyph *of the same version*,
  instantiated at the parent's position completed by the component's own
  axes, then transformed, recursively; the font's axes and sources are
  those of that version (route `font-axes`). What cannot be drawn as it
  was (a layer or a base glyph the version lacks, a position outside its
  axes) is said in the preview bar, which has a fixed place and height, so
  hovering never moves the rows. Other sources shown with the glyph
  (several sources edited at once, or background sources) get the old
  version's outline too, when that version has them. The overlay is a
  visualization layer added at runtime, below the editing nodes. A merge's
  conflicts are drawn by the same function; on Hive's project list, where
  Fontra's client is not loaded, the server draws them with Fontra's Python
  classes (route `glyph-outline`, `versionglyph.py`).
- **Restore this version.** With a version pinned, "Restore" in the
  preview bar (click twice: the button asks to confirm) makes the server commit that
  glyph file again on top of the branch. Nothing is rewritten or deleted:
  the restore is a new commit, marked `Hive-Restore: <sha>`, attributed to
  the user, and every editor connected to the project reloads the glyph
  through the same path as any external change. The restore is not part
  of the editor's undo stack; restoring the previous version undoes it.
- **Which sources changed.** In a glyph's history, each version, snapshot
  and landmark says which of the glyph's sources it changed ("Edit H ·
  LightWide"), found by comparing the glyph file with its previous version
  (cached per pair of versions).
- **Glyph snapshots.** In a glyph's history, "Snapshot…" names the current
  version of that glyph only ("Approved by the art director"): its versions
  made since its previous glyph snapshot are grouped under that name, and
  the font's snapshots show as landmarks (◆) between them. It is an
  annotated tag `glyph-snapshot/<name>` on the branch head, whose message
  lists the glyph: no commit is added, the font's history is untouched.
- **Snapshots.** "Snapshot…", in the font history (with no glyph selected),
  names the current state of the whole font
  ("Proofs sent to client") and groups under that name every commit made
  since the previous snapshot. The list then shows the changes since the
  last snapshot, followed by one collapsible row per snapshot (how many
  versions of the glyph it groups, how many changes in the project); a
  snapshot row can be hovered, pinned and restored like a commit. Nothing
  is rewritten or squashed: a snapshot is an empty commit (same tree as its
  parent) whose message sums up the grouped commits — count, authors,
  glyphs — with `Hive-Snapshot*` trailers, plus an annotated tag
  `snapshot/<name>` on it. The tag is what makes it a snapshot: a commit
  whose message has the trailers but no tag on it is an ordinary commit.
  Clones, `git pull`, earlier `Hive-Restore`
  references and per-commit authorship are unaffected, and the history of
  every edit stays available. (Compacting old history into one commit per
  snapshot, on a separate branch or by rewriting, is left for later.)
- **Beyond the glyph.** In the font history, each change says in words what
  it did to the font settings, the kerning and the plug-ins' data ("Axes:
  wght 100–900 → 200–900", "Line metrics (Regular): xHeight 500 → 510",
  "Features: 12 lines added, 3 removed", "Kerning: 34 pairs changed
  (Bold)"): two lines under the change, the rest behind a ▸. A filter
  shows *All changes*, *Glyphs* or *Beyond the glyph*. A click on a change
  opens its detail: before and after, field by field, the features as
  lines, and the glyphs changed (a click goes to the glyph); on a
  snapshot, what it gathered, and *Compare with now*. The words come from
  `fontdiff.py`, which reads `font-data.json`, `features.txt`,
  `kerning.csv` and `glyph-info.csv` with Fontra's own functions. New
  commits carry them (title "Edit axes, features; Edit A, B", one sentence
  per line, and a `Hive-Font: fontsettings kerning` trailer naming the
  domains touched); older ones are described when the history is read
  (cached per pair of file versions). Route: `GET
  /api/hive/projects/<name>/font-diff?from=&to=` (read).
- **The history's own threads.** The history, the font diff, the merge
  preview and a merge's domain check run in a small executor of their own
  (two threads, `historywork.py`): push, pull, import and Try keep the
  default pool. One person has at most two of these going at once; beyond,
  429 "Hive is still working on your last request. Try again in a moment."
  Identical requests in progress share one computation. The font diff's
  limit (20 s, then 503) counts from the start of the computation, never
  from the time spent waiting for a thread.
- **History in Font info.** Under the panel list of Font info, *History*
  shows the changes of the panel open (font info, axes, sources, features,
  cross-axis mapping, development status…), with the same detail. Anyone
  who may read the project sees it, Font info read-only included.
- **Restore the font, or a part of it.** Under the detail of a version or
  a snapshot, *Restore whole font…* (managers and admins: `merge`) brings
  the whole `.fontra` package back as it was: the glyphs made since go, the
  ones deleted since come back; the other files of the repository stay.
  *Restore…* brings back some parts only — *Font info*, *Axes and sources*
  (together, or the sources' locations would no longer match the axes),
  *Features* (conditional substitutions included), *Development status*,
  *Kerning*, *Plug-in data*, *Glyph info* — each greyed, with why, without
  the capability of its domain; the rest stays as it is now. In Font info,
  *Restore this panel* does it for the panel open. Each asks "Confirm?",
  then says what happened. Restoring the axes and sources is refused, in
  words, when glyphs would be left with layers for a source the version
  doesn't have, or off its axes ("14 glyphs have layers for the source
  Black, which this version doesn't have. Restore the whole font
  instead."); a sparse source is fine. As for a glyph, a restoration is a
  new commit (`Hive-Restore: <sha>`, `Hive-Font`, `Hive-Glyphs` up to 200
  glyphs), pending edits are committed first (a glyph drawn in the last
  seconds too: the whole font then goes back without it, and it stays in
  the history), the restoration is committed by the open font's backend
  after them, and every open editor reloads. Route: `POST
  /api/hive/projects/<name>/restore-font?ref=&parts=&branch=`
  (`fontrestore.py`).
- **An edit the server refuses** (a domain the project keeps to some
  people) is said in one sentence, the server's, and taken back on the
  page with its own rollback, as a collaborator's edit would be; nothing
  stays on screen that the server did not keep. Without "plugindata", the
  project's glyph sets are greyed in the font overview and the glyph
  search.

The panel registers itself when the editor is served by Hive (it appears as
a clock icon in the right sidebar). Otherwise, once per browser: *Application
settings → Plugins*, add the address `/hive/plugin`, then reload the editor.

Why manual registration: Fontra's plug-in list is per browser (local
storage), with no way for a server to declare plug-ins yet. That is one of
the extension points to propose upstream; until then, this one step is
needed.

Routes used by the panel (also handy from the command line):

```
GET  /api/hive/projects/<name>/head?branch=main
GET  /api/hive/projects/<name>/log?branch=main&glyph=A&limit=50
GET  /api/hive/projects/<name>/glyph?glyph=A&ref=<sha|branch|tag>
GET  /api/hive/projects/<name>/font-axes?ref=<sha|branch|tag>
GET  /api/hive/projects/<name>/glyph-outline?glyph=A&ref=…[&layer=bold][&location={"weight":140}]
     # {"contours", "xAdvance", …, "simplified", "simplification"}: see the budgets
GET    /api/hive/projects/<name>/branches
POST   /api/hive/projects/<name>/branches?name=bold&from=<branch|snapshot/<name>|sha>
DELETE /api/hive/projects/<name>/branches?branch=bold
POST   /api/hive/projects/<name>/branches/restore?tag=archive/bold[&name=bold-again]
GET    /api/hive/projects/<name>/merge-preview?from=bold[&into=main][&units=0]
POST   /api/hive/projects/<name>/merge?from=bold[&into=main][&fromHead=…&intoHead=…]
       {"resolutions": {"glyphs/A^1.json": "theirs", "font-data.json": "ours"},
        "resolveAll": "ours", "resolveGroups": [{"rule": {…}, "side": "theirs"}],
        "selection": {"version": 1, "include": […], "exclude": […], "add": […], "remove": […]},
        "dryRun": false}
POST /api/hive/projects/<name>/restore?branch=main&glyph=A&ref=<sha|tag>
POST /api/hive/projects/<name>/restore-font?branch=main&ref=<sha|tag>[&parts=features,kerning]
GET  /api/hive/projects/<name>/snapshots?branch=main
POST /api/hive/projects/<name>/snapshot?branch=main&name=Proofs%20sent
```

`log` returns, for each commit, the snapshot it belongs to (`snapshot`: the
name, or `null` for changes since the last snapshot) and the snapshots met
while walking back (`snapshots`), so the panel groups without a second
request. `snapshots` lists the branch's snapshots, newest first, with the
number of commits a new snapshot would group (`pending`). `snapshot` answers
409 when nothing changed since the last snapshot or the name is taken, 403
on a read-only server; with the project open, pending edits are committed
first.

`branches` lists the branches, the default one first (`default` names it:
hive-api's `defaultBranch`, `main` in development), each with its head, its
latest change, `ahead`/`behind` counts against the default branch (cached
per pair of commits), `merged` (nothing the default branch lacks), `open`
(someone has it in the editor), and who made it, when and from what; plus
what the requester may do (`can`: create, delete any, merge), and the
deleted branches (`archived`: tag, name, who deleted it and when, how many
of its commits the default branch lacks). An archive tag's message carries
the branch's name, who deleted it and what was known about it
(`Hive-Archived-Branch`, `Hive-Deleted-By`, `Hive-Branch-Info`); restoring
recreates the branch with that information and removes the tag. That
information is kept in git but outside the font: a commit chain on
`refs/hive/meta` (`branches.json`), which backups carry (bundles of all
refs) and a plain `git clone` does not fetch. Branch names follow git's
rules within hive-api's characters (letters, digits, `.`, `_`, `-`, `/`),
and cannot start with `snapshot/`, `glyph-snapshot/` or `archive/`.

### Merging

`fontra_hive/merge.py` merges two versions of a `.fontra` package against
the commit where they parted (three-way), file by file: a file changed on
one side only is taken from that side; a file changed on both is merged by
its content: a glyph layer by layer and source by source (keyed by layer
name), `glyph-info.csv` row by row, `kerning.csv` pair by pair and group by
group, `font-data.json` key by key through nested objects; other files
whole. So two designers working on two masters of the same glyph merge
without a question. A conflict (the same layer, source, row, pair or key
changed differently, or a file deleted on one side and changed on the
other) is settled per file by a side, which wins on the parts in conflict
while what merged cleanly stays merged.

`merge-preview` answers what a merge would do (`changes.from`,
`changes.into`, `merged`, `conflicts`, `ahead`/`behind`, `upToDate`,
`fastForward`, `canMerge`, `cannotMerge`: why not, in words;
`beyondTheGlyph`: the changes beyond the glyph, each with `summary`,
`domain` and `domainLabel`; `closedDomains`: those the requester may not
write). `merge` refuses (409) a merge with conflicts
left unresolved (the list, as JSON), a merge whose branches moved since
the preview (`fromHead`, `intoHead`), and one with nothing to merge. Into
the default branch it always makes a merge commit (two parents, message
`Merge bold into main`, trailers `Hive-Merge`, `Hive-Merge-Base`,
`Hive-Merge-Head` and `Hive-Glyphs` for the glyphs it changed, so that a
glyph's history on main shows the merge as one version) and records
`mergedInto`/`mergedAt`/`mergedBy` in the branch's information; into
another branch (*Update from main*), a fast-forward when that branch has
nothing of its own. Into a branch open in an editor, the merge (whole,
partial or a fast-forward) is committed by that font's backend, after what
waits there: an edit made while the merge was prepared goes first, and the
merge is prepared again on it, up to `MERGE_ATTEMPTS` = 3 times, or refused
(409: its conflicts, or "kept changing… look again"); the editors reload what
it brings. Capability `merge` (managers, admins) into the default
branch, `edit` into another; on any branch, the capability of every domain
beyond the glyph the merge writes (font settings, kerning, plug-in data;
403 with the domain's sentence otherwise). What the default branch already
holds may come along to a branch that never changed that domain itself (its
state before is the merge base's, or one the default branch had since):
updating a branch from main is never refused for it, but setting someone's
branch back to main's settings, which undoes their work there, is. A copy
of main (a recipe) does not move the merge base: if main later goes back on
a change the copy took, merging the branch brings that change back. The
preview says so under *Beyond the glyph* ("Font settings on fabio are as
main had them before: merging brings them back."); the manager who merges
decides.
Pending edits of both branches are committed
first; an open target picks the merge up as an external change.
Conflicts can also be settled together: `resolveAll` (one side for every
conflict), `resolveGroups` (one side for the glyphs a rule of the selection
names, the first group that names a glyph wins); a path in `resolutions`
wins over both.

### Merging a part of a branch

*Merge only…* (into the default branch, `merge`) and *Take from branch…*
(into another, `edit` and the right to write it) take a part of what a
branch changed. The units are those `merge.py` merges by
(`fontra_hive/mergeunits.py`): a glyph's own keys, each of its sources (with
its layer and the layers named after it), a row of `glyph-info.csv`, a
kerning pair or group, a key of `font-data.json` (its custom data key by
key), `features.txt` and other files whole. A **selection**
(`fontra_hive/mergeselect.py`, versioned JSON a preset can carry) is rules
(a project glyph set, whose names the browser sends: the server never
fetches a glyph set's address; a Unicode block or ranges; a list pasted or
from a `.txt` file, one entry per line: `# comment`, `U+4E00`,
`U+4E00..U+62FF`, a glyph name, or characters, each giving its glyph by the
cmap, 1 MB and 100,000 lines at most, what matched nothing counted and
named; a name pattern, a beginning or an end: `uni4E*` or `*.vert`, one
star, compared as text; one source status, which takes the sources with
that status, not the whole glyph; one source by name; one author; a period;
an area of `fontdiff`, the kerning and the glyph info also "of the selected
glyphs"; everything; at most 20 rules), then exclusions, then glyphs or
units added and removed by hand. Any other form of a rule is refused (422,
a sentence); a preset that has one says the rule is left out, as a glyph
set the project does not have. The browser resolves the same
rules with `client/merge/mergeselect.js` on the catalog `merge-preview`
sends (`catalog`: each unit the branch would bring, with the glyph's code
points, sources and their status, components, authors and date of its
last change on the branch, how many glyphs of the target use it; computed
in the history's executor, kept per pair of heads, compressed;
`units=0` leaves it out); a test checks that both agree. `POST /merge`
receives the selection, not a list of units, and resolves it itself on
`fromHead` and `intoHead`.

What travels together is added (a glyph made, deleted or renamed: its
file, its row of `glyph-info.csv`, so its `glyphMap` entry, and its other
name; the background images a glyph uses) or signalled (`signalled`: glyphs
using components the branch changed that are not taken, glyphs of the
target using a component taken and how many, `features.txt` naming glyphs
the target will not have). What would not hold together refuses the merge
(409, `{"blocking": …}`): glyph sources for a font source or an axis the
target would not have, the kerning with values for a source it would not
have (the restoration's guards), a kerning pair or group that names a glyph
or a group the target would not have, among those the merge adds or
changes, or whose glyph it removes ("The kerning would name a glyph main
will not have after this merge: uni9FA0. Take it too, or leave these pairs
out."; `partialmerge.kerning_orphans`). Only the units taken can be in conflict.
`dryRun` answers all of it and writes nothing; an empty selection is
refused (409), a selection that cannot be read too (422), a domain the
person may not write (403).

A partial merge is a commit with **one parent** (two would tell git the
whole branch is in), titled `Merge 312 glyphs from bold into main
(partial)`, with the changes beyond the glyph and the selection in words in
its body, and the trailers `Hive-Partial-Merge`, `Hive-Merge-Head`,
`Hive-Merge-Base`, `Hive-Selection` (the preset's name, or `custom`),
`Hive-Font` and `Hive-Glyphs` (up to 200 glyphs; beyond, none, and the
glyph's history compares trees). Every unit taken, file by file, the
selection and the fingerprint of each list go to `refs/hive/meta`, in
`partial-merges/<sha>.json`; the branch's information lists its partial
merges (`partialMerges`). Each writer of a branch's information changes
only its own keys (`partialMerges` by a partial merge, `mergedInto…` by a
merge, `writers` by *Who can edit this branch…*), on the information as it
is when written, inside the compare-and-swap of `refs/hive/meta`
(`GitRepoStore.update_branch_info`): two of them at once never undo each
other. In one process its writers wait their turn (a lock per
repository); once a partial merge's commit is made, what it took is
written however long another process keeps writing, never answered 500.

At the next merge between the same two branches, either way, a unit taken
has the version taken for its base (`merge.UnitMerge`, `partialmerge.py`):
unchanged on the branch since, the target keeps its own (even retouched);
changed again, a three-way merge against the version taken. So nothing left
out is lost, nothing taken comes back, and no conflict is false. *Update
from main* after a partial merge passes without conflict on the units
taken, and the merge base moves on: from then on, the partial merges no
longer count. A whole merge later is the usual two-parent merge. `branches`
says, for a branch merged in part into the default branch,
`partlyMerged` and `left` (units, not commits); with nothing left it is
`merged` (and `mergedInto`, `mergedAt`, `mergedBy` are set when the last
part is taken). Deleting a branch answers `left` too, and keeps an archive
(`archive/<name>`) whenever its head is not in the default branch's
history: always after a partial merge, even with nothing left, since a
partial merge has one parent and nothing else would reach the branch's
commits, their authors and dates.

### The dialog of a partial merge

*Only…* (`client/merge/mergedialog.js`) is made for a CJK branch of
thousands of glyphs:

- the first look asks `merge-preview` for the catalog (a CJK font's first
  look can take seconds: the dialog says "Reading 63,675 glyphs…", stays
  open, and *Cancel* goes back to *Everything*); a 429 (a person has two
  places in the history work) is asked again quietly;
- a **preset** (`merge-presets`, grouped: Hive, this project, the
  organization; what it cannot apply here said in words) or **rules**,
  edited (*Take* and *Except*: glyph set, Unicode block or range, pasted
  list, name pattern ("starts with" or "ends with"), source status,
  source, author (one each, from a menu), period, an area
  beyond the glyph whole or "of the chosen glyphs", everything), and
  glyphs added or left out by hand in the grid; the project's glyph sets
  are read in the browser as Fontra reads them (GitHub through jsDelivr,
  a Google sheet or doc by its export, `data:`; with their options), on
  Fontra's pages from the open font, on the project page from the
  addresses the server gives (the server never fetches them);
- a **sentence** that says all that will be taken, glyphs and areas, then
  what is not ("Takes 312 of 1,480 changed glyphs · kerning of these
  glyphs · no font info"; "Takes font info (family name, version) · no
  glyphs · no kerning"), and the numbers of each area, with its domain, in
  red when it is closed to the person: a part that leaves it alone can
  still be merged;
- **Beyond the glyph**, then the glyphs: a row per area the branch changed
  (font info, axes and sources, features, development status, kerning,
  plug-in data, glyph info), with its box, its domain (red when closed to
  the person) and the sentences of `fontdiff` (two, the rest behind
  "▸ N more"); *▸ Detail* shows it field by field as *Font history* does
  (`changeSection` of `plugin/fonthistory.js`, from `font-diff` between
  where the two branches last met and the branch); an area a rule or a
  preset asks that the branch did not change is greyed, "no change on
  MyStuff"; the block is not there when the branch changed nothing beyond
  the glyph, and says so when a rule asks for it. A block that takes
  nothing while something else is chosen folds into one line ("2 changed
  glyphs, none taken · Show");
- the selection is resolved in a **worker** (`client/merge/mergeworker.js`,
  with `mergeselect.js`): the page never waits for it;
- the **grid** of the changed glyphs, as high as its content (340 px at
  most), grouped by Unicode block or glyph
  set, a three-state box per group (a rule) and per glyph (by hand); only
  the rows in view exist, each glyph drawn when it comes into view
  (`drawVersionGlyph`), each version loaded once per commit and kept per
  (commit, glyph, layer); a click shows the branch's version and the
  target's side by side, with the sources changed and their status;
- **what goes with it**: what travels with the selection, the components
  changed and not chosen (*Add them?*), the glyphs of the target using a
  component chosen, and what blocks, from `merge` with `dryRun`, asked
  once the selection has been still for 0.7 s;
- the **conflicts** of the units chosen: *Branch everywhere*, *Main
  everywhere* (`resolveAll`), by group (`resolveGroups`, the group's rule)
  or one by one, drawn;
- the **button** says what it does ("Merge 312 glyphs and kerning into
  main"), greyed with the reason while something is left to choose or
  blocks, or when there is nothing to take ("MyStuff changed no kerning:
  nothing to take."; "Nothing chosen: …" only when nothing is); after the merge, "partly merged · 150 changes left" and *Open
  main*; a 409 (the heads, the preset changed) gives *Look again*, which
  keeps the selection;
- *Save as preset…*: in the project or the organization, as the person's
  rights allow (hive-api), glyph sets by their name, a pasted list over
  64 KB as a linked `.txt` file.

### Merge presets

A **merge preset** is a selection kept under a name, so that one that comes
back ("Kerning only", "JIS 1 approved", a client's list of 3,000
characters) is set once. Three sources, listed together:

- **Hive's own** (`fontra_hive/mergepresets.py`, read-only, the same
  everywhere): *Glyphs only*, *Kerning only*, *Font settings only*,
  *Everything except font settings*, *Approved sources only* (the status
  labelled "Approved" in the font, else Fontra's "Validated");
- **a project's**, changed by its managers and admins;
- **an organization's**, changed by its owners, usable in all its projects.

The last two are kept by hive-api (`/api/projects/<owner>/<name>/merge-presets`,
`/api/orgs/<login>/merge-presets`), with their linked `.txt` lists and the
latest 20 versions of each (UTF-8, 1 MB and 100,000 lines at most). This
server reads them by hive-api's internal route; in `hive-dev`, from the
development file (`projects.<name>.mergePresets`,
`organizations.<login>.mergePresets`, files with their `text`). The *Merge
presets* sections of the home page (a project's settings, an
organization's) manage them; the merge dialog chooses one.

```
GET  /api/hive/projects/<name>/merge-presets
GET  /api/hive/projects/<name>/merge-presets/<id>/match[?branch=]
GET  /api/hive/projects/<name>/merge-preview?from=bold&preset=<id>
POST /api/hive/projects/<name>/merge?from=bold&fromHead=…&intoHead=…
     {"preset": {"id": "<id>", "version": 3},
      "selection": {…},               # optional: the dialog's, made from it
      "glyphSets": {"JIS 1": […]}}    # the glyph sets the browser read
```

A preset carries a selection as it is, and gives no right: it goes through
the same guards (`merge` or `edit`, the domains, the branch's access).
`merge-presets` lists the presets this person may use here (whoever can
merge), each with the glyph set rules the default branch cannot apply
(`inapplicable`), and the default branch's glyph sets with their address
and options (`glyphSetInfos`: `url`, `dataFormat`, `commentChars`,
`hasHeader`, `glyphNameColumn`, `codePointColumn`, `codePointIsDecimal`,
as `fontra.projectGlyphSets` stores them), for the project page, which has
no font open. `merge-preview` with `preset` (whoever can merge, as
`merge-presets`: 403 otherwise, before the preset is read; the preview
without a preset stays open to readers) answers it ready to resolve
(`preset.selection`: its lists' texts read, with `file: {id, name, version,
sha256}`), the glyph sets the browser must read (`glyphSetsToRead`) with
what the target's font (else the branch's) says of each (`glyphSets`), and
a glyph set the project does not have as inapplicable: left out, the other
rules apply. The server only passes an address on: the page reads it, with
its own rights and without its cookies, as Fontra's overview does. `merge` with `preset` reads it again at the version the
preview showed, and answers 409 if it changed since ("This preset changed
since the preview: look again."); its lists always come from the preset,
never from the browser. The commit's `Hive-Selection` trailer names the
preset; `partial-merges/<sha>.json` keeps its id and version, and each
list's fingerprint with its file. `match` counts a preset's lists against
a branch's glyphs ("3,012 lines, 12 matched no glyph in this project").

A list reads Fontra's glyph sets too (`parse-glyphset.js`): names separated
by spaces ("glyph names"), or a table whose cells are separated by tabs,
commas or semicolons, with a code point column in hex (`U+`, `0x` or
bare); `uniXXXX` and `uXXXXX` give their code point. A kerning group is
`@name` in a pair, as in Fontra. A glyph set read with its options (a list
rule with `options`) is read exactly as Fontra reads it: its format, its
comment characters, a header (its first line, not an entry), the name and
code point columns by index or by header name, decimal code points; an
entry gives the font's glyph for its code point, else the glyph of its
name.

### What a computation may cost (budgets)

Each heavy computation has a **budget**, a named constant in the code:
within it the result is exact; beyond it, Hive gives a simpler result and
says so in words, rather than computing for minutes or making everyone
wait. Only drawings, previews and messages are ever simplified, never what
a merge writes in the font.

| Computation | Budget | Beyond |
| --- | --- | --- |
| A version drawn by the server (`glyph-outline`, `versionglyph.py`) | `MAX_COMPONENT_DEPTH` = 8 levels of components (the browser's), `MAX_CONTOURS` = 20,000 contours (a component counts as one), `MAX_POINTS` = 200,000 points, each glyph's read from its file before it is instantiated | a component deeper, or whose points do not fit, is drawn as its box (for the points, the box of its sources, never instantiated), and once the contours are spent the rest is left out; the answer says `simplified: true` and a sentence (`simplification`); a thumbnail has a small dashed square in its corner, and its title says why |
| A selection (`mergeselect.py` and `mergeselect.js` alike: its lists, Unicode rules, glyph sets, units by hand, and a merge's `resolveGroups`) | `MAX_RULES` = 20 rules ("Take" and "Except" together), `MAX_ENTRIES` = 100,000 entries, `MAX_RANGES` = 10,000 ranges of code points, `MAX_GROUPS` = 100 groups of conflicts, counted together | 422 before anything is computed: "This selection is too large: 12,000 ranges of code points (10,000 at most). …", "This selection has too many rules: 21 (20 at most). …" |
| The rules themselves | simple on purpose, so that none can cost much: a name pattern is a beginning or an end (`MAX_PATTERN_LENGTH` = 64 characters, compared by `startswith` / `endswith`, no regular expression); a status, a source, an author rule names one | any other form: 422 with a sentence ("A name pattern is a beginning or an end, with one star: uni4E* or *.vert (64 characters at most).") |
| Resolving a selection | exact: a range is looked up among the font's code points (the cmap sorted, by bisection), the ranges of a list or a Unicode rule merged first, so the cost follows the font, not the ranges | — |
| The merge preview, and preparing a merge (`dryRun` included) | `MERGE_SECONDS` = 60 s | 503 with a sentence; nothing is written while a merge is prepared, and the commit after the checks is not timed |
| A font diff (`font-diff`), a drawing (`glyph-outline`) | `FONT_DIFF_SECONDS`, `GLYPH_OUTLINE_SECONDS` = 20 s | 503 with a sentence |
| The Glyphs files of a font with discrete axes (the Download, `glyphs-file`, the GlyphsApp panel) | `export.MAX_COMBINATIONS` = 64 combinations of their values, counted before any is built; each axis' name cut in the files' names (`export.AXIS_NAME_IN_FILE` = 40 characters, then a short hash); `glyphs-file` in the history's places, `GLYPHS_FILE_SECONDS` = 20 s, its answer written there, at most `GLYPHS_FILE_ANSWER_BYTES` = 64 kB (masters' names cut the same way; beyond, each file's first master and how many it has) | 422 for the Download, `refused` in `glyphs-file` and in the panel, with one sentence: "The discrete axes of this font make more than 64 combinations of values: …" |
| The metrics keys (`metrics`, `metrics/update`) | in the history's places (below), identical requests shared; `METRICS_SECONDS` = 60 s | 429 beyond the person's places; 503 with a sentence beyond the time |
| The history's places (`historywork.py`) | `PER_PERSON` = 2 computations per person among `THREADS` = 3; the merges (previews, preparation, commits, what a branch has left) in `HEAVY_THREADS` = 2 of their own | 429; a computation that outran its time limit keeps its place until its thread really ends; however many people merge, the history, the font diffs and the drawings keep their threads |

A file of `glyphs/` is found in the folder's list, read once per tree and
kept in a bounded cache (`gitstore.FOLDER_LISTS`): finding one path in a
CJK font's folder of 63,000 files would otherwise parse it each time
(about 60 ms a glyph), for the routes `glyph` and `glyph-outline`, the
history's lookups and the drawing of a version's components.

The panel polls `head` every 1.5 s (a few bytes) and reloads the list only
when the branch moved. Per-glyph history is answered from the `Hive-Glyphs:`
trailer that Hive writes in every commit message, so it costs a walk over
commit objects, not tree diffs: about 50 ms for 200 commits on a
30,000-glyph project with dulwich. Commits without the trailer (an import,
an external commit) fall back to comparing the glyph's blob with the parent's.

Note for large CJK projects: with dulwich (pure Python plus small C helpers),
a commit on a 30,000-glyph tree takes about 0.3 s and a full tree diff about
the same; fine for batched commits, and where pygit2/libgit2 would be used
in production for a 10× margin.

## Comments on glyphs

Reviewers leave notes where they belong: on a point of a glyph, on one of
its sources. Each comment is a numbered topic (#12) of the project with a
thread of replies, open or resolved. What concerns no glyph in particular
(font info, naming, a decision) is a font topic, in the same numbering.

- **The Comment tool** (a speech bubble with a “+” in the toolbar): click in the glyph
  being edited to pin a comment there, on the source being edited (at an
  interpolated position there is no source: go to one first). Clicking over
  another glyph of the line selects it, like the pointer tool.
- **Pins on the canvas**, whatever the tool: a numbered pin at each open
  topic of the glyphs shown, solid on the source it was written on, pale on
  the glyph's other sources. A click opens the post-it (the thread, a reply
  box — Enter sends, Shift+Enter makes a new line —, Resolve or Reopen,
  edit and delete); dragging a pin moves it. The pins are a visualization
  layer, "Hive: comments": the eye in the Comments panel's header, the View
  menu (Glyph editor appearance) or the "Toggle comments" shortcut (no key
  until you give it one in Fontra's Shortcuts settings) switch it off, and
  the post-it with it (a draft with text is kept until the layer is back).
  While the space bar is held (Fontra's preview), the post-it is hidden too.
- **The "Comments" panel** (right sidebar): the selected glyph's topics,
  open then resolved, or the whole project's when no glyph is selected; a
  click goes to the glyph and its source and opens the post-it. "Resolved"
  shows resolved topics on the canvas too.
- **Title.** A topic's first message stands for its title; its author and
  the project's admins may give it one ("Add a title" in the post-it), and
  empty it to go back to the first message.
- **Organize.** Designers and up assign a topic to a member of the project
  and give it labels (free, with the project's labels as suggestions), from
  the post-it. A click outside the post-it closes it.
- **Links.** "Copy link" in a post-it gives an editor address that opens
  the glyph on its source with the post-it open
  (`editor.html?project=…&text="/H"&selectedGlyph=…&hive-issue=12`).
- **With the history.** A post-it says which version it was written on;
  "Show" draws that version on the canvas (the history preview), to compare
  with the current one; a resolved topic says in which version. In a glyph's
  history, "#1 opened" and "#1 resolved" appear between the versions, at
  their date. Restoring a version older than a topic's resolution offers to
  reopen it. Snapshots show how many comments were resolved since the
  previous one (✓ 3). Restoring never changes the comments themselves: a
  discussion goes forward even when the drawing goes back.
- **The project's comments** on Hive's home page ("See all comments" in the
  project and in the Comments panel, `#project/<owner>/<name>/comments`): every topic, filtered by
  state, glyphs or font, glyph, person (wrote in it or assigned), label,
  branch and text, each with a link to open it in the editor.
- **Font topics.** "New topic", on the project's comments page and at the
  top of the Comments panel, opens a topic without a glyph: an optional
  title and a first message. It has everything a topic has (replies, state,
  assignee, labels, title, history, rights), no pin and no red pen. Its
  thread opens in a docked card, on the page as in the editor; the panel
  shows them first, under "Font", above "Glyph" and "Resolved", sections that
  fold. Their address is
  `#project/<owner>/<name>/comments/<n>`; `hive-issue=<n>` opens them in the
  editor too. `anchor`, an optional text kept with a topic, is not read yet:
  it is there for "fontinfo", "kerning:A/V" and the like.
- **Mentions and links.** `@ana` and `#16` stay plain text in a message.
  Typing `@` or `#` proposes the project's members and topics; on display a
  member is highlighted and a topic is a chip (number, glyph, title, state)
  that goes to it. A link copied with "Copy link" becomes `#16` when it is
  pasted, and reads the same way if it was kept whole.
  A topic says which others mention it ("Mentioned in #15"), worked out from
  the messages. Addresses are clickable. Only members can be mentioned, at
  most 20 per message; the routes that write a message answer with who it
  newly names (`mentions`), for the notifications to come.
- **Notifications.** A bell in the top bar of every page and view, with the
  unread count, and a bubble when something new arrives. Asked of hive-api
  every 10 seconds (`/api/notifications/count`) by a tab that can be seen, and
  at once by one that comes back. The bubble is shared by the tabs: it shows in
  the one in use and comes back in the next until it is closed, clicked or has
  lasted 8 seconds on screen. People are told when they are mentioned or
  assigned, and a topic's author and assignee when someone replies, resolves
  or reopens, never about what they did themselves. The comment routes send
  this to hive-api (`POST /api/internal/notify`) without waiting: if hive-api
  is away, the notification is lost, not the comment.
- **The red pen.** "Draw" under a message being written (a new comment, a
  reply, an edit) turns the canvas into a sheet: freehand strokes over the
  glyph, in glyph units (they follow the zoom), simplified to stay light,
  with Undo and Clear; the post-it steps aside to the top right while the
  pen is on. Mouse, stylus or finger (pointer events). A message can be a
  drawing alone. The strokes of an open post-it are drawn in red; those of
  closed ones, pale, on their own source. Kept in the message
  (`"sketch": {"strokes": [[[x, y], …], …]}`, 100 strokes and 5,000 points
  at most).
- **Nothing is lost.** "edited" next to a message shows what it said
  before; managers see the deleted topics at the bottom of the Comments
  panel and restore them. Both are read from the commits of
  `refs/hive/comments`. Project cards on Hive's home page say how many
  comments and font topics are open.
- **Who may do what.** Reviewers and up (`comment`): open topics, reply,
  edit their own messages, resolve, reopen and move their own topics.
  Designers and up (`edit`): resolve, reopen and move any topic. Managers and
  up (`moderate`): delete any topic or reply. Anyone may delete their own
  reply, and their own topic while nobody else has written in it.
- **Storage.** In the project's repository, outside the font's history: a
  commit chain on `refs/hive/comments` (one JSON file per topic,
  `issues/0012.json`, and a counter so numbers are never reused), one commit
  per change authored by the person who made it, compare-and-swap on the
  reference. Backups (bundles of all references) keep it; a plain
  `git clone` does not fetch it (`git fetch origin refs/hive/comments` does).
  A topic records the branch and the commit it was written on, and the
  commit it was resolved on.

```
GET    /api/hive/projects/<name>/comments[?glyph=H|?scope=font]   topics, who you are, what you may do, members
GET    /api/hive/projects/<name>/comments/head           changes with every comment (polled every 3 s)
POST   /api/hive/projects/<name>/comments                {glyph, source: {layer, name, location}, point: {x, y}, text[, branch]}
                                                         or, about the font, {text[, title, anchor, branch]}
POST   /api/hive/projects/<name>/comments/<n>/messages   {text}
PATCH  /api/hive/projects/<name>/comments/<n>            {state: "open"|"resolved"} or {point: {x, y}}
                                                         or {title: text|null}
                                                         or {assignee: username|null, labels: [...]}
PATCH  /api/hive/projects/<name>/comments/<n>/messages/<id>   {text}
DELETE /api/hive/projects/<name>/comments/<n>[/messages/<id>]
GET    /api/hive/projects/<name>/comments/<n>/history    every change of a topic, newest first
GET    /api/hive/projects/<name>/comments/deleted        deleted topics (managers and up)
POST   /api/hive/projects/<name>/comments/<n>/restore    bring one back (managers and up)
GET    /api/hive/projects/<name>/comments/summary        {open, resolved, font: {open, resolved}}; never creates the repository
```

## "Try Fontra" without a server

`/try` opens Fontra's editor for anyone, with no account, and the font never
reaches the server. `/try` itself is a start page (`try-start.html`,
`try-start.js`): it opens the font last kept in the visitor's browser, or,
on a first visit, keeps the example font there first and opens it, so the
visitor is in Fontra with Hive from the start. On Fontra's pages (editor,
font overview, font info) for the project `demo:MutatorSans` or
`local:<id>`, Hive adds three classic scripts at the start of `<head>` and a
notice at the end of `<body>` (`client/try/`). Nothing in Fontra is changed
or rebuilt: the pages are Fontra's own.

- **The example** (`demo:MutatorSans`, `demo-font.json`: MutatorSans, BSD
  licence, see `MUTATORSANS-LICENSE.txt`): `try-engine.js` replaces the
  editor's WebSocket by an object that answers the same calls (`getGlyph`,
  `getAxes`, `editFinal`…) in JavaScript, instantly. On its own it is a
  demo with nothing saved (a reload starts over): where the start page
  falls back to when the browser cannot keep files (a private window); and
  what the start page and "Example font" in the panel copy into a font
  kept in the browser.
- **A font kept in the browser** (`local:<id>`): Hive solo. The font is a
  bare git repository (`/repos/local:<id>.git`) in the browser's IndexedDB
  (Emscripten's IDBFS), and it is served by the same code as fontrahive.com,
  in Python (Pyodide) in a worker (`try-python-worker.js`,
  `py/hive_try_server.py`): Fontra's `FontHandler` over Hive's git backend,
  and Hive's routes through `DevHiveProjectManager` without accounts (one
  author, "You"). The editor's WebSocket messages and the Hive plug-in's
  `/api/hive/*` requests go to the worker instead of the network; so the
  history panel, restore, snapshots and comments work as online. Each edit
  is a commit (after 1 s), saved to IndexedDB (after 2.5 s, and when the
  page closes). The font's name is kept in the browser's private file
  system (`try-store.js`, `try-opfs-worker.js`).
- **Formats**: `fontra-format.js` reads and writes `.fontra` as Fontra's
  Python backend does, byte for byte, and zips (`CompressionStream`); every
  other format goes through Python too (`py/hive_try_convert.py`, Fontra's
  backends and Hive's `importer` and `export`): UFO, designspace with its
  UFOs, Glyphs (`.glyphs`, `.glyphspackage`), TrueType/OpenType/WOFF/TTX
  in; `.fontra` or designspace + UFOs out.
- `try-banner.js`: the bar at the bottom (name, save state, "Your fonts",
  "Fontra Hive for teams" to fontrahive.com; on the bare demo, "Keep a copy
  and try Hive") and the "Your fonts" panel (open a file or a folder, open,
  delete, a fresh copy of the example, and "New font…": an empty font as
  Fontra's own New font makes one, with a Google Fonts Latin glyph set —
  Core by default — as the project's; `try-common.js` has what the bar and
  the start page share). Fontra's own File › Export as downloads the font
  (`.fontra` or designspace + UFOs, zipped): the engine answers `exportAs`
  itself instead of the server.
- `try-tour.js`, `try-tour-steps.js`, `tours/`, `try-tour-menu.js`: the
  tutorials. A tour is watched, Next after Next; a lesson is done: a step
  with `until` waits for the thing to be done (its Next reads "I did it" to
  go on anyway, a check shows once done). On a first visit to a font kept
  in the browser, a welcome bubble offers "Around the editor"; the ? in the
  bar opens the menu of every tutorial (✓ done, ● going on, length), Start
  over, the documentation and Fontra Hive for teams. Each step is a bubble
  beside a part of the interface (found by ids and data attributes, never
  words, through open shadow roots with `a >>> b`; a step whose part is
  absent is skipped), with a ring around it, the sidebar panel or Font Info
  panel opened as it goes, and a link to the page of docs.fontra.xyz that
  says more. A step on another of Fontra's pages (Font overview, Font Info,
  Settings) offers to open it the way Fontra does, and the tour goes on
  there; the tab left behind lets go of its bubble. `/try?tour=<name>`
  starts a tutorial (the docs' "Try it" buttons), `/try?new` opens "New
  font…". Done or skipped is remembered in localStorage (`hive.try.tour`),
  the tutorial going on in `hive.try.tour.now`. One file per tutorial in
  `tours/`; how to write one is at the top of `try-tour-steps.js`. Settings
  (`applicationsettings.html`) is a page of Try when opened from Try: the
  engine answers its `/serverinfo`.
- One Python for all the tabs of the site (a `SharedWorker`, where the
  browser has one): two windows on the same font are served by the same
  server and see each other's edits as they happen; each tab holds a Web
  Lock, and the worker closes a tab's connections when its lock is free.
  Without `SharedWorker`, a worker per page.

The Python comes as `/hive/try/python.zip` (`fontra_hive/trybundle.py`),
built once from this server's environment: the pure-Python packages
(Fontra, Hive, fontTools, ufoLib2, cattrs, attrs, aiohttp with multidict,
yarl and co. in their pure versions, dulwich…), stand-ins for `watchfiles`
and two functions of `ufo2ft`, and an `entry_points.txt` of the backends
that work in the browser. About 2 MB. Reading Glyphs files comes in a
second bundle, `/hive/try/python-glyphs.zip` (about 0.9 MB), loaded only
when a Glyphs file is opened: glyphsLib, fontra-glyphs, and
`py/openstep_plist`, a pure-Python port of openstep-plist's parser (the
package on PyPI is compiled). The server builds it when glyphsLib and
fontra-glyphs are installed (`pip install "glyphsLib>=6.14" fontra-glyphs`);
without them it answers 404 and the page says Glyphs files cannot be read
there.

On a site of its own: with `HIVE_TRY_URL=https://try.example.com`, the
server sends `/try` and the demo's pages there, and a real project asked
there back to the main site (`HIVE_PUBLIC_URL`). Try then has an origin of
its own: what it opens (files from anyone, read by code in the page) never
shares one with the accounts' cookies, and its fonts and settings in the
browser stay apart from the product's. hive-api's Caddyfile serves
`try.<domain>` so, with only Try's pages and their files.

Pyodide itself comes from the jsDelivr CDN by default. To host it here
(recommended: no third party sees the visitors, and it works behind a strict
Content-Security-Policy), unpack a `pyodide-core` release (314.0.7, from
<https://github.com/pyodide/pyodide/releases>) and set
`HIVE_PYODIDE_DIR=/path/to/pyodide`: the server then serves it at
`/hive/pyodide/` and tells the page so (hive-api's `install.sh` does this).
`HIVE_PYODIDE_URL` points the page elsewhere. Only the core is needed, and
pyclipper's wheel for the path operations (below).

What the editor asks Fontra's server over HTTP (`/api/unionPath` and the
other path operations, `/api/parseClipboard`) is answered in the browser
too, by Fontra's own functions: the path operations (Remove overlap,
Union, Subtract, Intersect, Exclude) are done by booleanOperations (pure
Python, vendored in `py/booleanOperations`, MIT) over pyclipper, Pyodide's
own build, loaded the first time one is used (`py/hive_try_pathops.py`
stands in for `fontra.core.pathops`, which uses skia-pathops). With a
self-hosted Pyodide, put `pyclipper-1.4.0-cp314-cp314-pyemscripten_2026_0_wasm32.whl`
(from the same release on the jsDelivr CDN) next to it (hive-api's
`install.sh` does this).

Branches: on a font kept in the browser, `try-banner.js` starts Hive's page
script in a mode of its own (`hive-views.js`, `startTry`: one person, no
accounts): only the branch pill, as online (new branch, switch, delete,
restore, merge, update from main), served by Hive's routes in Pyodide. An
export (File › Export as) is of the branch open, named after it.

Compiled fonts: File › Export as TrueType (variable when the font has
axes) and WOFF2, made in the browser by fontc (googlefonts/fontc) built
for WebAssembly as a WASI program (`tools/build-fontc-wasm.sh`: pinned
revision, `wasm32-wasip1`, without rayon so without threads; about 15 MB).
It runs in a worker of its own (`try-fontc-worker.js`), on files in
memory given by a small WASI host (`try-wasi.js`). At the pinned
revision, fontc parses `.fontra` but cannot compile it yet (that is
googlefonts/fontc#2068, in progress): the font goes through designspace +
UFOs first (as File › Export as designspace), then
`hive_try_convert.fontcSources` makes one designspace per combination of
discrete axis values (fontc takes none: an italic axis 0/1 gives an
Upright and an Italic font, zipped together) and leaves out rule
substitutions naming a glyph the font lacks (where fontc would stop).
WOFF2 is the TrueType font compressed by fontTools in Pyodide, with
Pyodide's brotli (its wheel next to a self-hosted Pyodide, as
pyclipper's). The server offers these formats when it has fontc:
`HIVE_FONTC_WASM=/path/to/fontc.wasm` (served at `/hive/try/fontc.wasm`,
announced to the page by `<meta name="hive-fontc">`), or `HIVE_FONTC_URL`
elsewhere. No OTF: fontc writes TrueType outlines only.

Opening a font kept in the browser loads about 15 MB the first time
(Pyodide and `python.zip`), cached by the browser after; fontc (about
15 MB) the first time a compiled font is exported.

To change the demo font: convert a font to `.fontra` with Fontra
(`fontra-copy`), then write the JSON with the same calls as the engine
(`getGlyphMap`, `getGlyph` for each glyph, `getAxes`, `getSources`,
`getUnitsPerEm`, `getFontInfo`, `getKerning`, `getFeatures`,
`getCustomData`, `getConditionalSubstitutions`), unstructured with
`fontra.core.classes.unstructure`.

## Remote git repositories (engine)

A project can mirror a branch of a remote repository holding the same font,
as a `.fontra` package or as UFO/designspace sources.

- **Pull** fetches the remote branch (shallow when the transport allows it)
  and records it as a "Pull from …" commit on the Hive branch
  `upstream/<remote branch>`, converted to `.fontra` for UFO remotes. The
  first pull forks that branch from the branch it is pulled for; it is then
  merged like any other branch (three-way merge, `merge.py`).
- **Push** sends what changed on a branch since the last sync as one commit
  on top of the remote branch: the message is the caller's (a snapshot's
  title), the author the Hive user, with `Co-authored-by:` lines for the
  others. It refuses when the remote moved since the last pull, and when the
  last pull is not merged into the branch. A `Hive-Push` commit on
  `upstream/<branch>` records what was sent.
- Trailers: `Hive-Upstream: <remote sha>` (the remote commit a state of
  `upstream/…` corresponds to), `Hive-Pull`, `Hive-Push`. Branch names
  starting with `upstream/` are reserved, and only the pull (and the push's
  record) writes these branches: the editor opens them read only, and
  restore, restore-font, snapshot, a merge into them, deleting them and
  `hive-write` answer 403 "This branch follows the remote repository: pull
  to update it." They are read, and merged into other branches, as any.
- **UFO/designspace remotes: glyphs and kerning only.** Fontra's designspace
  backend writes the changed glyphs into a checkout of the remote; then a
  file whose content did not change keeps its bytes, a changed `.glif` or
  `.plist` keeps the original's XML declaration, indentation and final
  newline, the `<unicode>` elements of other masters and the guidelines Hive
  did not change are put back. Kerning is written key by key (only the pairs
  and `public.kern*` groups Hive changed). Other font-level changes (font
  info, features, axes, sources) are not sent and are listed in
  `PushResult.skipped`. Measured on MutatorSans: moving one point and
  changing one kerning pair gives a two-file commit with one changed line in
  each.
- Addresses: HTTPS to public hosts only (`check_url`, against SSRF), unless
  `allow_local` (tests, the CLI with a local path). Credentials are passed by
  the caller (`Remote(username=…, password=token)`), never stored here.

```bash
export GITHUB_TOKEN=github_pat_…   # fine-grained, one repository, Contents: read & write
fontra-hive pull repos/MyFont.git https://github.com/me/MyFont.git --path sources/MyFont.designspace
# merge upstream/main into main (branch menu), edit, then:
fontra-hive push repos/MyFont.git https://github.com/me/MyFont.git --path sources/MyFont.designspace -m "Proofs for the client"
fontra-hive remote-status repos/MyFont.git https://github.com/me/MyFont.git --path sources/MyFont.designspace
```

On the server (`fontra hive`), `fontra_hive.remotesync` runs these for a
project with the remote and the credentials hive-api gives
(`/api/internal/remote`: for GitHub, a one-hour token for that repository
only), one operation at a time per repository:

| Route | Who | What |
|---|---|---|
| `GET /api/hive/projects/{name}/remote[?branch=]` | anyone on the project | ahead (`pending`), behind (`remoteMoved`), last pull not merged (`unmerged`) |
| `POST /api/hive/projects/{name}/remote/pull` | designers and up | fetch into `upstream/<branch>` |
| `POST /api/hive/projects/{name}/remote/push` `{message?}` | managers and admins | the default branch; message: the given one, else the latest snapshot's title since the last sync; co-authors: everyone whose commits go out |

Refusals answer 409 with `{"error": "remote-moved" \| "not-merged" \| "remote-not-usable", "message"}`.
Every minute the server asks hive-api which remotes GitHub said moved
(push webhooks) and pulls them.

In Hive's home page, a project's settings have a **Git repository** panel:
admins connect GitHub (or another host, by address and token) and choose the
repository, branch and font; everyone sees where the project stands (new
commits to pull, changes to push, what a UFO push leaves out); designers pull,
managers merge `upstream/<branch>` and push. A new project can start
"from an existing Git repository": the first pull of a project still on its
empty font makes the repository's font its own, nothing to merge.

Not yet: push from the editor's branch menu, pull requests, a first push to an
empty UFO repository, `.glyphs` sources.

## Recipe actions: hive-read and hive-write

`fontra_hive.recipe` adds two [fontra-workflow](https://github.com/fontra/fontra)
actions (entry point `fontra.workflow.actions`), for recipes run by a Hive
server on behalf of a person:

```yaml
steps:
- input: hive-read          # read-only, at a branch, tag or commit
  project: owner/latin      # or the repository uid; "name" on `fontra hive-dev`
  ref: v1.2                 # default: the project's default branch
- input: hive-read
  project: owner/cjk@main   # short for project + ref
- output: hive-write        # commits the merged font, attributed to the person
  project: owner/family
  branch: workflow/merge    # default: workflow/<recipe>; never the default branch
  message: Merge Latin and CJK
```

`project` is a `HiveProjectRef` (`owner/name`, `owner/name@ref`, or a
repository uid), whose JSON schema says `"format": "hive-project"`, so tools
tell it from any string. Rights are those of the Hive routes: reading needs
`read`, writing needs `edit` (and `branch` for a new branch), and the
capability of each domain beyond the glyph the result changes (`kerning.csv`:
kerning; `features.txt`: font settings; `font-data.json`: the domains of
its areas), on any branch: what the default branch already holds excepted,
for a domain the branch never changed itself (the merge base's state, or one
the default branch had since; see *Merging*). When what goes beyond the
glyph has changed 200 times or more on the default branch since the branch
last copied it, the copy counts as a write of the domain. A runner calls
`requireRecipeAccess()` first: every cited project is checked on its own and
every ref resolved, before anything is read; the actions refuse to run
without that check, and check again when they run. `hive-read` exposes the
repository uid and the commit it read; the context keeps them for every
read and write (provenance by uid and SHA, not by name). The commit carries
a `Hive-Recipe: <recipe>` trailer; files of the repository that are not the
font's (recipes in `workflows/`, say) are kept. `hive-write` makes its
commit and asks the server to move the branch to it, through the font open
on the branch after what waits there (`advanceBranch`); when that moved the
branch, the recipe's font is written again on the new head (it replaces the
branch's font, the edits that went first stay in the history), up to
`WRITE_ATTEMPTS` = 3 times. `hive-write` knows nothing of
remote repositories: its branch is a local branch like any other, taken up
by the existing synchronisation once merged. With the `workflow` extra
(`fontra-workflow-ui`), `validateHiveRecipe()` refuses what a server must not
run: `fontra-read` and `fontra-write`, absolute paths and `..`, undeclared
placeholders, and literal projects in a recipe marked shareable. The runner
itself is not written yet.

## Tests

```bash
pytest
```

The tests import a `.fontra` package into a bare repository, compare the git
backend with Fontra's file-system backend, apply the same edits to both and
check the exported files are identical byte for byte, then exercise scheduled
commits, attribution, external changes, concurrent commits, read-only mode,
the HTTP routes (history, glyph at a ref, restore, snapshots, including
restore and snapshot with the project open in a running backend), and that
the repository is readable by `git` itself.

`tests/test_recipe_actions.py` runs recipes with `hive-read` and
`hive-write` on local repositories and a directory of users: two projects
read and merged into a branch of a third, three reads checked one by one
with one refused before anything is read, a second run on the same branch,
reads at a tag and a commit, project references (uid included), refusals (no
read access, no `edit`, the default branch, bad refs and branch names), roles
from a stand-in for hive-api, and, with `fontra-workflow-ui` installed, what
the Hive policy refuses.

`tests/test_hive_integration.py` runs `fontra hive`'s project manager
against a real hive-api (a Django development server started by the test,
from `$HIVE_API_DIR` or a `hive-api` checkout next to this one): sign-in
through the relay, roles, repository creation, the shared handler per role,
cross-site refusal, sign-out, sign-up by invitation. Skipped without it.

`tests/test_try.py` and `tests/test_try_js.py` cover "Try Fontra": the
routes and the Python bundle; the engine, the `.fontra` reader and writer
(byte for byte against the fixture and Fontra's file names), and, with
Fontra's built client installed, the real editor on the demo and on a font
opened, edited, reloaded and downloaded. With
`HIVE_TEST_PYODIDE_DIR=/path/to/pyodide` (an unpacked `pyodide-core`): a
font opened in the browser is a git repository served by Hive's code there
(commits, kept across a reload, history, restore, comments, snapshot,
download, delete), the demo is kept with its edits, a designspace and a
TrueType font are converted, and a font is downloaded as designspace + UFOs.

`tests/test_account_js.py` runs the sign-in and invitation pages and the
hive-api Share dialog in a headless Chromium, like the next one.

`tests/test_plugin_js.py` runs the editor plug-in in a headless Chromium
against a fake editor and a mocked server (hover, pin, restore, snapshot
groups and form); `tests/test_comments_js.py` does the same for comments
(the tool, pins, post-its, the panel). It needs Playwright (`pip install playwright && playwright
install chromium`) and is skipped otherwise.

## Design notes

- **Format first.** The repository tree *is* the `.fontra` package; no
  database schema mirrors the format, so a format change in Fontra needs no
  migration here.
- **One writer per branch in the Fontra server, compare-and-swap in git.**
  The `FontHandler` serialises edits in memory; the backend commits behind it.
  If the branch moved meanwhile (a merge, another server), the pending files
  are re-applied on the new head.
- **Attribution.** The commit author is taken from the
  `fontra_hive.backend_git.current_author` context variable, set per
  connection by the project manager. Until Fontra exposes the writing
  connection to backends (a small upstream change to discuss), the
  development manager uses a single author.
- **External changes.** The branch head is polled (`poll_interval`); a tree
  diff between the known and the new head yields exactly the glyphs to reload,
  through the same code path Fontra uses for changed files on disk.
- **Commits off the event loop.** The commit (blobs, the trees it touches,
  the message) runs in a thread with a repository object of its own; only
  the folders a commit touches are written again (`GitRepoStore.build_tree`,
  byte for byte the tree the whole listing gives), the one of `glyphs/`
  by changing the ids of its entries in place. Edits made meanwhile wait for
  the next commit. What a route commits first (a snapshot, a glyph's
  snapshot, the Download of an open branch, a merge, a new branch, an
  import) goes the same way, after the commit in flight
  (`commit_in_background`): the event loop never waits for a commit, a
  gesture's included (audit G2-F4); only closing the font and a push commit
  on it.

## How this is built

Fontra Hive is designed and directed by Jérémie Hornus (U+Type), a type
designer who has written Python scripts, JavaScript and HTML/CSS for years,
but not a software developer. The code is written with Claude, Anthropic's AI
model, under that direction. Every commit after the initial one says so in a
`Co-Authored-By: Claude` line, and the history is kept as it was written, not squashed or rewritten.

In practice:

- **Decisions are made by a person.** What Hive does, in what order, and the
  principles of this README (the git tree is the `.fontra` package, Fontra
  stays unmodified) are Jérémie's choices; Claude proposes, explains and
  implements.
- **Everything is tested before it ships.** The test suite (see "Tests") runs
  on every change, and new features are tried by hand on real font projects
  before they reach fontrahive.com.
- **No developer has reviewed it yet.** Jérémie follows and tests what goes
  in, but the code has not been reviewed line by line by an experienced
  software developer. If you read it and something looks wrong, clumsy or
  surprising, please open an issue: it is the most useful feedback this
  project can get.
- **Upstream first.** When Fontra or another project would need a change, it
  is proposed to them as an issue, never patched here.

## Licence

GPLv3, like Fontra. See `LICENSE`.

The icons of the history and comments panels (`history`,
`message-circle-search`), of the Comment tool (`message-circle-plus`) and of
the post-it's buttons (`trash`, `link`, `eye`) are from [Tabler Icons](https://tabler.io/icons)
(MIT License, see `src/fontra_hive/client/plugin/TABLER-ICONS-LICENSE.txt`),
the icon set Fontra uses for its own panels.
