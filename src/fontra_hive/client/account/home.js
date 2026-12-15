// Hive's home page: projects (list, create, import a font, settings, trash),
// organizations (members, invitations, base role) and the profile (name,
// photo, password, sessions). Everything goes to hive-api (/api/…), except
// importing a font, which the Fontra server does (/api/hive/…/import).
//
// One page, sections chosen by the URL fragment:
//   #                        projects          #new             new project
//   #project/<owner>/<name>  project settings  #orgs            organizations
//   #project/<owner>/<name>/comments           the project's comments
//   #project/<owner>/<name>/comments/<n>       the same, with font topic n open
//   #org/<login>             one organization  #profile         profile
//
// Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.

import { call } from "./account.js";
import {
  avatar,
  branchLock,
  branchNameProblem,
  compareWithDefault,
  deleteBranchWords,
  exportDownload,
  hiveApiProjectPath,
  importFileProblem,
  importIntoBranchNote,
  mayRestore,
  openBranchWritersDialog,
  openMergeDialog,
  openRestoreBranchDialog,
  openShareDialog,
  planLabel,
  LIMITED_LABEL,
  LIMITED_TITLE,
  timeAgo,
} from "../views/hive-views.js";
import {
  EDITOR_TAB_PREFIX,
  editorTabName,
  icon,
  isFontTopic,
  issueLink,
  issueTitle,
  mentionedInText,
  mountTopics,
  relativeTime,
} from "../plugin/comments.js";

const ROLES = ["observer", "reviewer", "designer", "manager", "admin"];
const main = () => document.getElementById("main");
let me = null;
// A message for the next section shown (after a redirect within the page).
let notice = null;
// The docked card of the font topics, while the comments page is shown.
let topicCard = null;

// --- helpers -------------------------------------------------------------------------

export function el(tag, attrs = {}, children = []) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") element.className = value;
    else if (key.startsWith("on")) element.addEventListener(key.slice(2), value);
    else if (key === "value") element.value = value;
    else if (value !== undefined && value !== null && value !== false) element.setAttribute(key, value === true ? "" : value);
  }
  for (const child of [].concat(children)) {
    if (child !== null && child !== undefined && child !== false) element.append(child);
  }
  return element;
}

const get = (path) => call(path, undefined, "GET");
const openURL = (projectId, branch) =>
  `/fontoverview.html?project=${encodeURIComponent(branch ? `${projectId}@${branch}` : projectId)}`;
const projectHash = (projectId) => "#project/" + projectId.split("/").map(encodeURIComponent).join("/");

function form(fields, submitLabel, onSubmit) {
  const error = el("div", { class: "error" });
  const ok = el("div", { class: "ok" });
  const button = el("button", { type: "submit" }, [submitLabel]);
  const element = el("form", {}, [...fields, error, ok, el("div", { class: "row" }, [button])]);
  element.addEventListener("submit", async (event) => {
    event.preventDefault();
    button.disabled = true;
    error.textContent = ok.textContent = "";
    try {
      const message = await onSubmit(element);
      if (typeof message === "string") ok.textContent = message;
    } catch (e) {
      error.textContent = e.message;
    } finally {
      button.disabled = false;
    }
  });
  return element;
}

function field(label, input, hint) {
  return el("label", {}, [label, hint ? el("small", {}, [hint]) : null, input]);
}

function roleSelect(roles, selected, attrs = {}) {
  return el("select", attrs, roles.map((r) => el("option", { value: r, selected: r === selected }, [r])));
}

// Would the server take an import now (imports a day, one at a time, disk)?
// Asked before sending the file: a refusal sent while the file is still on its
// way often reaches the page as a broken connection, without its words. A
// server without the route (404) is not asked.
async function importRefusal(projectId) {
  try {
    const response = await fetch(`/api/hive/projects/${encodeURIComponent(projectId)}/import/check`, {
      credentials: "same-origin",
    });
    if (response.ok || response.status === 404) return null;
    const text = await response.text();
    try {
      const data = JSON.parse(text); // aiohttp answers plain text; just in case
      if (typeof data === "string") return data;
      if (typeof data?.detail === "string") return data.detail;
    } catch (error) {
      // plain text
    }
    return text || `Error ${response.status}`;
  } catch (error) {
    return null; // the upload itself will tell
  }
}

// Upload a font to a project, with progress (fetch cannot report it).
// ``branch``: into a new branch of that name, started from the default
// branch, which does not change (the route of the editor's Branches ›
// Import into a new branch…).
export async function uploadFont(projectId, file, onProgress, branch = null) {
  const refusal = await importRefusal(projectId);
  if (refusal) throw new Error(refusal);
  const query = branch ? `?${new URLSearchParams({ branch })}` : "";
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", `/api/hive/projects/${encodeURIComponent(projectId)}/import${query}`);
    request.upload.addEventListener("progress", (e) => e.lengthComputable && onProgress?.(e.loaded / e.total));
    request.addEventListener("load", () => {
      if (request.status >= 200 && request.status < 300) resolve(JSON.parse(request.responseText));
      else reject(new Error(request.responseText || `Error ${request.status}`));
    });
    request.addEventListener("error", () => reject(new Error("The upload failed.")));
    const body = new FormData();
    body.append("file", file);
    request.send(body);
  });
}

// A project imported from Glyphs before Hive kept what Fontra's model leaves
// out of a .glyphs: it catches up here, with Import into a new branch.
export const GLYPHS_CATCH_UP_HOME =
  "From Glyphs, imported before Hive kept export flags, bracket layers, colors and metrics keys? " +
  "Import its .glyphs here into a new branch, then merge Font settings only and the glyphs you want back. " +
  "A glyph redrawn in Hive since comes back as the .glyphs has it: leave it out.";

// .designspace and .ufo too: not greyed out, fontProblem() says what to do.
const FONT_ACCEPT = ".zip,.ttf,.otf,.woff,.woff2,.ttx,.glyphs,.designspace,.ufo";
const FONT_HINT =
  "Designspace: upload a .zip of the folder with its UFOs. A .ufo, .fontra or .glyphspackage is a folder too: " +
  "upload a .zip of it. Or a single file: .ttf, .otf, .woff2, .glyphs…";

// A font that cannot be sent as it was picked, with what to do (before the
// upload, and before a new project is made for it); null when it can.
export function fontProblem(file) {
  const name = file?.name || "";
  if (/\.designspace$/i.test(name)) {
    return "A .designspace needs its UFOs: upload a .zip of the folder that holds the .designspace and its UFOs.";
  }
  const folder = name.match(/\.(ufo|fontra|glyphspackage)$/i);
  if (folder) return `A ${folder[0].toLowerCase()} is a folder: upload a .zip of it.`;
  return null;
}

// ``problemOf(file)``: what stops the import, said in red as it changes
// (``check()``, also for the other fields of the form).
function importFields(problemOf = fontProblem) {
  const input = el("input", { type: "file", name: "font", accept: FONT_ACCEPT });
  const bar = el("div", { class: "progress hidden" }, [el("div")]);
  // Said in red as soon as such a file is chosen, not only on submit.
  const warning = el("div", { class: "font-problem", role: "alert" });
  const check = () => {
    warning.textContent = problemOf(input.files[0]) || "";
  };
  input.addEventListener("change", check);
  return { input, bar, check, elements: [field("Font", input, FONT_HINT), warning, bar] };
}

async function importWithProgress(projectId, file, bar, status, branch = null) {
  bar.classList.remove("hidden");
  const fill = bar.firstChild;
  status.textContent = `Uploading ${file.name}…`;
  const result = await uploadFont(projectId, file, (fraction) => {
    fill.style.width = `${Math.round(fraction * 100)}%`;
    if (fraction >= 1) status.textContent = `Converting ${file.name}…`;
  }, branch);
  fill.style.width = "100%";
  return result;
}

// What the server says besides an import that went through (the font
// imported, not all of it): its sentences, one after the other.
export function importWarnings(result) {
  return (Array.isArray(result?.warnings) ? result.warnings : [])
    .filter((w) => typeof w === "string")
    .join(" ");
}

// --- invitations waiting for me ------------------------------------------------------

async function showInvitations() {
  const box = document.getElementById("invitations");
  box.replaceChildren();
  let pending = [];
  try {
    pending = (await get("/api/invitations/mine")).invitations;
  } catch (error) {
    return;
  }
  for (const inv of pending) {
    const who = inv.invitedBy ? inv.invitedBy.name : "Hive";
    const what = inv.project ? `${inv.project} as ${inv.role}` : inv.organization ? `the organization ${inv.organization} as ${inv.role}` : "Hive";
    box.append(
      el("div", { class: "invitation" }, [
        el("span", {}, [`${who} invited you to ${what}.`]),
        el("button", {
          onclick: async () => {
            await call(`/api/invitations/${inv.id}/accept`);
            await showInvitations();
            route();
          },
        }, ["Accept"]),
      ])
    );
  }
}

// --- projects ---------------------------------------------------------------------------

function projectCard(p) {
  return el("a", { class: "project-card", href: openURL(p.id), "data-project": p.id }, [
    el("div", { class: "owner" }, [p.owner]),
    el("div", { class: "name" }, [p.name]),
    el("div", { class: "description" }, [p.description || ""]),
    el("div", { class: "foot" }, [
      el("span", { class: `badge ${p.role}` }, [p.role]),
      p.id === me?.freeProject
        ? el("span", { class: "badge free-project", title: "The project you keep editing on Free" }, ["Free project"])
        : null,
      el("span", { class: "comment-count", "data-comments": p.id }),
      el("button", {
        class: "link-button",
        type: "button",
        onclick: (event) => {
          event.preventDefault();
          location.hash = projectHash(p.id);
        },
      }, ["Project settings"]),
    ]),
  ]);
}

async function projectsSection() {
  const [{ projects }, { projects: trashed }] = await Promise.all([
    get("/api/me/projects"),
    get("/api/me/projects?trashed=true"),
  ]);
  const content = [
    el("h2", {}, [
      el("span", { class: "grow" }, ["Projects", levelBadge()]),
      mayOfferNewProject() ? el("a", { href: "#new" }, [el("button", {}, ["New project"])]) : null,
    ]),
    ...planNotices(),
  ];
  if (isGuest()) content.push(guestNote());
  if (me?.freeProjectToChoose) content.push(freeChooser(projects));
  if (!projects.length && isGuest()) {
    content.push(el("p", { class: "empty" }, ["No project yet: the projects you are invited to appear here."]));
  } else if (!projects.length) {
    content.push(
      el("p", { class: "empty" }, [
        "No project yet. Create one, empty or from a font you already have,",
        el("br"),
        "or ask someone to invite you to theirs.",
      ])
    );
  } else {
    const byOwner = new Map();
    for (const p of projects) {
      if (!byOwner.has(p.owner)) byOwner.set(p.owner, []);
      byOwner.get(p.owner).push(p);
    }
    for (const [owner, list] of byOwner) {
      content.push(el("h3", {}, [owner === me.username ? "Yours" : owner]), el("div", { class: "grid" }, list.map(projectCard)));
    }
  }
  if (trashed.length) {
    const details = el("details", {}, [el("summary", {}, [`Trash (${trashed.length})`])]);
    for (const p of trashed) {
      details.append(
        el("div", { class: "row", style: "margin:0.5em 0" }, [
          el("span", { class: "grow" }, [p.id]),
          el("button", {
            class: "secondary",
            onclick: async () => {
              await call(`${hiveApiProjectPath(p.id)}/restore`);
              route();
            },
          }, ["Restore"]),
          el("button", {
            class: "danger",
            onclick: () => deleteForGood([p.id]),
          }, ["Delete"]),
        ])
      );
    }
    details.append(
      el("div", { class: "row", style: "margin:0.5em 0" }, [
        el("span", { class: "grow" }),
        el("button", {
          class: "danger",
          onclick: () => deleteForGood(trashed.map((p) => p.id)),
        }, ["Empty the trash"]),
      ])
    );
    content.push(el("h3", {}, [""]), details);
  }
  main().replaceChildren(...content);
  showCommentCounts(projects);
}

// "3 open comments · 1 font topic" on each card, filled in once the cards are shown (one
// small request per project; a project without a font yet has none).
async function showCommentCounts(projects) {
  await Promise.all(
    projects.map(async (p) => {
      try {
        const { open, font } = await hiveCall(`/api/hive/projects/${encodeURIComponent(p.id)}/comments/summary`);
        const slot = document.querySelector(`[data-comments="${CSS.escape(p.id)}"]`);
        if (slot && open) {
          const topics = font?.open || 0;
          const onGlyphs = open - topics;
          slot.textContent = [
            onGlyphs ? `${onGlyphs} open comment${onGlyphs === 1 ? "" : "s"}` : null,
            topics ? `${topics} font topic${topics === 1 ? "" : "s"}` : null,
          ].filter(Boolean).join(" · ");
          slot.title = "See them";
          slot.onclick = (event) => {
            event.preventDefault();
            location.hash = projectHash(p.id) + "/comments";
          };
        }
      } catch (error) {
        // no count: nothing shown
      }
    })
  );
}

// Deleting for good, from the trash only: hive-api forgets the projects, then
// the Fontra server removes their repositories (it also does so on its own
// every few minutes). Only the nightly backups keep them after that.
async function deleteForGood(ids, then = route) {
  const what = ids.length === 1 ? ids[0] : `the ${ids.length} projects in the trash`;
  if (!confirm(`Delete ${what} for good? The font and its whole history will be deleted. This cannot be undone.`)) return false;
  try {
    for (const id of ids) await call(`${hiveApiProjectPath(id)}/permanently`, undefined, "DELETE");
  } catch (error) {
    alert(error.message);
  }
  try {
    await call("/api/hive/sweep-deleted");
  } catch (error) {
    // the server's own sweep will remove them
  }
  then();
  return true;
}

// hive-api's level: "free", "solo" or "studio" once subscriptions are open;
// before, "guest" or "solo". An older hive-api sends accountType only.
function level() {
  return me?.level ?? (me?.accountType === "guest" ? "guest" : "solo");
}

// A guest (before subscriptions open) sees and comments on what it is
// invited to, and keeps its own projects (download, rename, trash); it
// creates nothing and invites no one. hive-api refuses it anyway (403):
// this only keeps the buttons away.
function isGuest() {
  return level() === "guest";
}

// A plan of one's own (trial, offered access, Solo): projects of one's own
// as many as one likes. A Studio seat counts in its organization only
// (hive-api's ownPlan; an older hive-api does not send it: then any
// non-guest, non-free account has one).
function hasOwnPlan() {
  return me?.ownPlan ?? (!isGuest() && level() !== "free");
}

// Free, for one's own projects: subscriptions are open (hive-api says free
// or studio only then) and no plan of one's own; a seat elsewhere does not
// count (decision of 15 October: Free outside its organization).
function onFree() {
  return !hasOwnPlan() && (level() === "free" || level() === "studio");
}

// Free's one project of one's own can be created: none yet (or deleted
// for good, or moved into an organization), and no choice waiting.
function freePlaceOpen() {
  return onFree() && !me.freeProject && !me.freeProjectToChoose;
}

function mayCreateOwnProject() {
  return hasOwnPlan() || freePlaceOpen();
}

// The "New project" button: not for a guest, nor for a Free account whose
// place is taken or which has a project to choose first (Free: hive-api's
// level free; with a seat, the organization's projects stay reachable
// through #new).
function mayOfferNewProject() {
  if (isGuest()) return false;
  if (level() === "free") return freePlaceOpen();
  return true;
}

function billingLink() {
  return me?.billingUrl ? el("span", {}, [" ", el("a", { href: me.billingUrl }, ["Plan and billing"])]) : null;
}

// Why there is no project of one's own to create: Free's place is taken,
// or its project is to be chosen first (hive-api's words for the first).
function freeProjectNote() {
  const where = (me?.seatIn || []).join(", ");
  return el("p", { class: `note free-note${where ? " seat-note" : ""}` }, [
    where ? `Your Studio seat counts in ${where} only: you can work on its projects there. ` : "",
    me?.freeProjectToChoose
      ? el("span", {}, [
          "Your account is now Free: ",
          el("a", { href: "#" }, ["choose the project you keep editing"]),
          " first.",
        ])
      : "Free includes one project. Delete it for good, move it to an organization, or subscribe to Solo.",
    billingLink(),
  ]);
}

function seatOnlyNote() {
  const where = (me?.seatIn || []).join(", ") || "your organization";
  return el("p", { class: "note seat-note" }, [
    `Your Studio seat counts in ${where} only: you can work on its projects there. `,
    "Projects of your own need a Solo plan.",
    billingLink(),
  ]);
}

function guestNote() {
  return el("p", { class: "note guest-note" }, [
    el("span", { class: "badge guest" }, ["Guest"]),
    " Your free guest account lets you look at projects, comment on them, and download your own.",
    billingLink(),
  ]);
}

// What hive-api has to say about the person's plan (its own words), and the
// level as a badge: Free, Solo, Studio, or the trial's days left.
function planNotices() {
  const notices = (me?.notices || []).filter(
    (n) => n.code !== "guest" && !(n.code === "free" && me?.freeProjectToChoose) // said elsewhere
  );
  const parts = notices.map((n) =>
    el("p", { class: "note plan-notice" }, [n.text, " ", n.url ? el("a", { href: n.url }, ["Plan and billing"]) : null])
  );
  return parts;
}

function levelBadge() {
  const label = planLabel(me);
  if (!label || label.level === "guest") return null; // guestNote says it
  return el("span", { class: "badge level", "data-level": label.level, title: label.title }, [label.text]);
}

// A Free account with several projects of its own chooses, once, the one it
// keeps editing (POST /api/me/free-project); until then all are read-only.
function freeChooser(projects) {
  const own = projects.filter((p) => p.owner === me.username);
  const text =
    (me.notices || []).find((n) => n.code === "free")?.text ||
    "Your account is now Free: choose the project you keep editing.";
  const content = [el("h3", { style: "margin-top:0" }, ["Choose your Free project"]), el("p", { class: "note" }, [text])];
  if (!own.length) {
    content.push(
      el("p", { class: "note" }, [
        "Your projects are all in the trash: restore the one you want to keep editing, then choose it here.",
      ])
    );
    return el("div", { class: "panel free-chooser" }, content);
  }
  const choices = own.map((p) =>
    el("label", { class: "check" }, [
      el("input", { type: "radio", name: "free-project", value: p.id }),
      el("span", {}, [el("b", {}, [p.name]), p.description ? ` · ${p.description}` : ""]),
    ])
  );
  const f = form(
    [el("div", { class: "choices" }, choices)],
    "Keep editing this one",
    async (element) => {
      const chosen = element.querySelector("input[name=free-project]:checked");
      if (!chosen) throw new Error("Choose one of your projects.");
      const name = chosen.value.split("/").pop();
      if (
        !confirm(
          `Keep editing ${name}? The choice stays while your account is Free: ` +
            "your other projects stay read-only until you subscribe."
        )
      ) {
        return;
      }
      const { user } = await call("/api/me/free-project", { project: chosen.value });
      me = { ...me, ...user };
      route();
    }
  );
  content.push(f);
  return el("div", { class: "panel free-chooser" }, content);
}

function ownerHint(ownsOrgs) {
  if (hasOwnPlan()) return ownsOrgs ? "you, or an organization you own" : null;
  if (freePlaceOpen()) {
    return ownsOrgs
      ? "you (it becomes your Free project: Free includes one), or an organization you own"
      : "it becomes your Free project: Free includes one";
  }
  return onFree()
    ? "an organization you own (Free includes one project of your own)"
    : "an organization you own (your seat does not cover projects of your own)";
}

async function newProjectSection() {
  if (isGuest()) {
    main().replaceChildren(el("h2", {}, ["New project"]), guestNote());
    return;
  }
  const { organizations } = await get("/api/me/organizations");
  const ownedOrgs = organizations.filter((o) => o.role === "owner").map((o) => o.login);
  const owners = [...(mayCreateOwnProject() ? [me.username] : []), ...ownedOrgs];
  if (!owners.length) {
    main().replaceChildren(el("h2", {}, ["New project"]), onFree() ? freeProjectNote() : seatOnlyNote());
    return;
  }
  const owner = el("select", { name: "owner" }, owners.map((o) => el("option", { value: o }, [o === me.username ? `${o} (you)` : o])));
  const name = el("input", { name: "name", required: true, maxlength: 100, pattern: "[A-Za-z0-9._\\-]+" });
  const description = el("input", { name: "description", maxlength: 300 });
  const empty = el("input", { type: "radio", name: "start", value: "empty", checked: true });
  const fromFont = el("input", { type: "radio", name: "start", value: "font" });
  const fromGit = el("input", { type: "radio", name: "start", value: "git" });
  const { input: file, bar, elements: fontFields } = importFields();
  const fontBox = el("div", { class: "hidden" }, fontFields);
  const toggle = () => fontBox.classList.toggle("hidden", !fromFont.checked);
  empty.addEventListener("change", toggle);
  fromFont.addEventListener("change", toggle);
  fromGit.addEventListener("change", toggle);
  const status = el("p", { class: "note" });
  const f = form(
    [
      field("Owner", owner, ownerHint(ownedOrgs.length > 0)),
      field("Name", name, "letters, digits, '-', '_' and '.'"),
      field("Description", description, "optional"),
      el("div", { class: "choices" }, [
        el("label", {}, [empty, "Start a new font (with a basic Latin glyph set to draw)"]),
        el("label", {}, [fromFont, "Import a font"]),
        el("label", {}, [fromGit, "Connect to an existing Git repository (GitHub…)"]),
      ]),
      fontBox,
      status,
      onFree() && !freePlaceOpen() ? freeProjectNote() : null,
    ],
    "Create the project",
    async () => {
      if (fromFont.checked && !file.files[0]) throw new Error("Choose a font file, or start a new font.");
      if (fromFont.checked && fontProblem(file.files[0])) throw new Error(fontProblem(file.files[0]));
      const { project } = await call("/api/projects", {
        name: name.value.trim(),
        owner: owner.value,
        description: description.value.trim(),
      });
      if (fromGit.checked) {
        // The project's page connects the repository and pulls its font.
        notice = "Connect the repository below: its font becomes the project's.";
        location.hash = projectHash(project.id);
        return;
      }
      if (fromFont.checked) {
        try {
          const warned = importWarnings(await importWithProgress(project.id, file.files[0], bar, status));
          if (warned) {
            // Said on the project's page before the editor opens.
            notice = `The font was imported. ${warned}`;
            location.hash = projectHash(project.id);
            return;
          }
        } catch (error) {
          // The project exists but has no font: its page says so and offers
          // to import again or start empty (it does not open on an empty font).
          notice = `The project was created, but the font could not be imported: ${error.message}`;
          location.hash = projectHash(project.id);
          return;
        }
      }
      location.href = openURL(project.id);
    }
  );
  main().replaceChildren(el("h2", {}, ["New project"]), el("div", { class: "panel" }, [f]));
  name.focus();
}

// The Fontra server's routes answer errors in plain text.
// The snapshots of the project's branches, newest first, each once.
// One branch after the other: the server reads at most two histories at
// once for a person (429 beyond, "Retry-After" seconds).
export async function loadSnapshots(projectId, branchNames) {
  const found = new Map();
  for (const branch of branchNames) {
    try {
      const data = await snapshotsCall(
        `/api/hive/projects/${encodeURIComponent(projectId)}/snapshots?branch=${encodeURIComponent(branch)}`
      );
      for (const snapshot of data.snapshots || []) found.set(snapshot.name, snapshot);
    } catch (error) {
      // a branch without snapshots to give: the others still count
    }
  }
  return [...found.values()].sort((a, b) => b.time - a.time);
}

async function snapshotsCall(path, tries = 3) {
  for (let i = 1; ; i++) {
    const response = await fetch(path, { credentials: "same-origin" });
    if (response.status === 429 && i < tries) {
      const seconds = Number(response.headers.get("Retry-After")) || 1;
      await new Promise((resolve) => setTimeout(resolve, seconds * 1000));
      continue;
    }
    if (!response.ok) throw new Error((await response.text()) || `Error ${response.status}`);
    return response.json();
  }
}

function snapshotDate(unixSeconds) {
  return new Date(unixSeconds * 1000).toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

async function hiveCall(path, method = "GET") {
  const response = await fetch(path, { method, credentials: "same-origin" });
  if (!response.ok) throw new Error((await response.text()) || `Error ${response.status}`);
  return response.json();
}

// The project's branches: open one, delete one (managers, or its maker),
// make one. Switching branch from the editor is the pill next to the name.
function branchesPanel(project, data) {
  const path = `/api/hive/projects/${encodeURIComponent(project.id)}/branches`;
  const error = el("div", { class: "error" });
  const rows = data.branches.map((b) => {
    const mayDelete = !b.isDefault && (data.can.delete || (data.can.create && b.createdBy === data.you));
    const madeBy = b.createdByName ? ` · made by ${b.createdByName}` : "";
    return el("tr", { "data-branch": b.name }, [
      el("td", {}, [
        el("b", {}, [branchLock(b), b.name]),
        el("small", {}, [
          `${compareWithDefault(b, data.default)} · changed ${timeAgo(b.time)} by ${b.author}${madeBy}`,
        ]),
      ]),
      el("td", {}, [
        b.canChangeWriters
          ? el("button", {
              class: "secondary",
              title: b.writers ? `Only ${b.writers.map((w) => w.name).join(", ")} can edit it` : "",
              onclick: () => openBranchWritersDialog(project.id, b.name, { onSaved: () => route() }),
            }, ["Who can edit…"])
          : null,
      ]),
      el("td", {}, [
        !b.isDefault && data.can.merge && b.ahead
          ? el("button", {
              class: "secondary",
              title: `Merge ${b.name} into ${data.default}`,
              onclick: () => openMergeDialog(project.id, {
                from: b.name,
                into: data.default,
                defaultBranch: data.default,
                onDone: () => route(),
              }),
            }, ["Merge…"])
          : null,
      ]),
      el("td", {}, [el("a", { href: openURL(project.id, b.isDefault ? null : b.name) }, [
        el("button", { class: "secondary" }, ["Open"]),
      ])]),
      el("td", {}, [
        mayDelete
          ? el("button", {
              class: "danger",
              disabled: b.open,
              title: b.open ? "Someone has this branch open" : "",
              onclick: async () => {
                const kept = b.ahead || b.partlyMerged
                  ? ` ${deleteBranchWords(b, data.default, `restored from “Deleted branches”, as “archive/${b.name}”`)}`
                  : "";
                if (!confirm(`Delete the branch “${b.name}”?${kept}`)) return;
                try {
                  await hiveCall(`${path}?${new URLSearchParams({ branch: b.name })}`, "DELETE");
                  route();
                } catch (e) {
                  error.textContent = e.message;
                }
              },
            }, ["Delete"])
          : null,
      ]),
    ]);
  });
  const archived = data.archived || [];
  const archivedRows = archived.map((a) =>
    el("tr", { "data-tag": a.tag }, [
      el("td", {}, [
        a.name,
        el("small", {}, [
          `deleted ${timeAgo(a.deleted)} by ${a.deletedBy}` +
            (a.ahead ? ` · ${a.ahead} changes not in ${data.default}` : ""),
        ]),
      ]),
      el("td", {}, [
        mayRestore(a, data)
          ? el("button", {
              class: "secondary",
              onclick: () => openRestoreBranchDialog(project.id, a, {
                defaultBranch: data.default,
                onRestored: () => route(),
              }),
            }, ["Restore"])
          : null,
      ]),
    ])
  );
  const panel = el("div", { class: "panel" }, [
    el("h3", { style: "margin-top:0" }, ["Branches"]),
    el("p", { class: "note" }, [
      `Copies of the font to try things out without changing ${data.default}; their changes can be merged back later.`,
    ]),
    el("table", { class: "people branches" }, rows),
    archived.length
      ? el("details", { class: "archived" }, [
          el("summary", {}, [`Deleted branches (${archived.length})`]),
          el("table", { class: "people archived" }, archivedRows),
        ])
      : null,
    error,
  ]);
  if (data.can.create) {
    const name = el("input", { maxlength: 100, placeholder: "e.g. bold-extension", autocomplete: "off" });
    const from = el("select", {}, data.branches.map((b) => el("option", { value: b.name }, [b.name])));
    panel.append(
      el("h3", {}, ["New branch"]),
      form([field("Name", name), field("Start from", from)], "Create", async () => {
        const problem = branchNameProblem(name.value.trim());
        if (problem) throw new Error(problem);
        const query = new URLSearchParams({ name: name.value.trim(), from: from.value });
        await hiveCall(`${path}?${query}`, "POST");
        route();
      })
    );
  }
  return panel;
}

// --- remote git repository (GitHub…) --------------------------------------------------
// Configured in hive-api (/api/github/…, /api/projects/…/remote); pull, push and
// status are the Fontra server's (/api/hive/projects/…/remote…).

const GITHUB_NOTICES = {
  connected: "GitHub is connected: choose the repository below.",
  requested: "The installation was sent to an owner of the GitHub organization for approval. Come back here once they have approved it.",
  cancelled: "GitHub was not connected.",
  failed: "GitHub did not complete the connection. Please try again.",
  "wrong-account": "That GitHub connection was started from another Hive account.",
  restart: "Start the GitHub connection from Project settings in Hive.",
};

// The trip to GitHub runs in a tab of its own (GitHub does not always send
// people back: after a change of repositories on its own settings page, for
// one). This page updates when that tab says it is done, or when one comes
// back to it.
let githubTripPending = false;

export function openGitHubTab(url) {
  githubTripPending = true;
  const tab = window.open(url, "_blank");
  if (!tab) location.href = url; // pop-up blocked: the same tab, then back here
}

export function listenForGitHub() {
  window.addEventListener("message", (event) => {
    if (event.origin !== location.origin || event.data?.hive !== "github") return;
    githubTripPending = false;
    notice = GITHUB_NOTICES[event.data.result] || null;
    route();
  });
  window.addEventListener("focus", () => {
    if (!githubTripPending) return;
    githubTripPending = false;
    route();
  });
}

// The notice GitHub's return left in the address (?github=…), once.
export function takeGitHubNotice() {
  const params = new URLSearchParams(location.search);
  const code = params.get("github");
  if (!code) return null;
  params.delete("github");
  params.delete("project");
  const query = params.toString();
  history.replaceState(null, "", location.pathname + (query ? `?${query}` : "") + location.hash);
  return GITHUB_NOTICES[code] || null;
}

// The Fontra server's remote routes: errors are {message} or text.
async function remoteCall(path, method = "GET", body) {
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: body !== undefined ? { "Content-Type": "application/json" } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch (error) {
    data = null;
  }
  if (!response.ok) {
    const error = new Error(data?.message || text || `Error ${response.status}`);
    error.code = data?.error;
    error.status = response.status;
    throw error;
  }
  return data;
}

// What a push to a UFO/designspace repository does not send (the .fontra
// files other than glyphs, glyph-info.csv and kerning.csv).
export function notSentToUFO(pending) {
  return pending.filter(
    (p) => !(p.startsWith("glyphs/") && p.endsWith(".json")) && p !== "kerning.csv" && p !== "glyph-info.csv"
  );
}

// A button at work: disabled (no second click), a spinner by its label, the
// panel aria-busy. work(step) runs; step("…") changes the label (the server
// gives no percentage, so the stages are named). Everything comes back as it
// was afterwards, after an error too.
export async function busy(button, label, work, panel = button.closest(".panel")) {
  const before = [...button.childNodes];
  const wasDisabled = button.disabled;
  const text = el("span", {}, [label]);
  button.disabled = true;
  button.classList.add("busy");
  button.replaceChildren(el("span", { class: "spinner", "aria-hidden": "true" }), text);
  panel?.setAttribute("aria-busy", "true");
  try {
    return await work((next) => {
      text.textContent = next;
    });
  } finally {
    button.replaceChildren(...before);
    button.classList.remove("busy");
    button.disabled = wasDisabled;
    panel?.removeAttribute("aria-busy");
  }
}

// The "Font in the repository" menu: what hive-api found in a branch
// (.fontra first, then designspaces, then UFOs; "" = a .fontra package at the
// root of the repository).
const OTHER_PATH = "*other*";

export function fontLabel(path) {
  const lower = path.toLowerCase();
  if (path === "") return ".fontra package at the root (recommended)";
  if (lower.endsWith(".fontra")) return `${path} (recommended)`;
  return `${path} (beta)`;
}

function fontsURL(fullName, branch) {
  const [owner, repo] = fullName.split("/").map(encodeURIComponent);
  return `/api/github/repositories/${owner}/${repo}/fonts?${new URLSearchParams({ branch })}`;
}

function remoteSummary(status, defaultBranch) {
  if (status.unmerged) {
    return `The changes pulled from the repository are not merged into ${defaultBranch} yet.`;
  }
  const parts = [];
  if (status.remoteMoved) parts.push("The repository has new commits: pull them.");
  if (status.pendingCount) {
    parts.push(`${status.pendingCount} file${status.pendingCount === 1 ? "" : "s"} changed in Hive since the last sync.`);
  }
  return parts.join(" ") || "Up to date.";
}

async function remoteConnectForm(project, panel, withFont) {
  const projectPath = hiveApiProjectPath(project.id);
  let github = null;
  try {
    github = await get("/api/github/status");
  } catch (error) {
    github = null;
  }
  const back = location.pathname + location.hash;
  const connectURL = (mode) =>
    "/api/github/connect?" +
    new URLSearchParams({ project: project.id, next: back, tab: "1", ...(mode ? { mode } : {}) });
  const tripLink = (label, mode) =>
    el("a", {
      href: connectURL(mode),
      onclick: (event) => {
        event.preventDefault();
        openGitHubTab(connectURL(mode));
      },
    }, [label]);
  const children = [];
  if (!github || !github.configured) {
    children.push(el("p", { class: "note" }, ["GitHub is not set up on this server."]));
  } else if (!github.connected) {
    children.push(
      el("p", { class: "note" }, [
        "Connect GitHub, then choose which repositories Hive may use. Only those, and only to read and write their contents.",
      ]),
      el("div", { class: "row" }, [
        el("button", { onclick: () => openGitHubTab(connectURL()) }, ["Connect GitHub"]),
      ]),
      el("p", { class: "note" }, [
        "GitHub opens in a new tab; this page updates when you come back. Already installed the app? ",
        tripLink("Sign in to GitHub", "authorize"),
        ".",
      ])
    );
  } else {
    let repos = [];
    let problem = null;
    try {
      repos = (await get("/api/github/repositories")).repositories;
    } catch (error) {
      problem = error.message;
    }
    const choice = el("select", { "aria-label": "Repository" }, repos.map((r) =>
      el("option", { value: r.fullName }, [r.fullName + (r.private ? " (private)" : "")])
    ));
    children.push(
      el("p", { class: "note" }, [
        `Signed in to GitHub as ${github.login}. `,
        tripLink("Add or remove repositories"),
        " · ",
        tripLink("Sign in to GitHub again", "authorize"),
      ])
    );
    if (problem) children.push(el("div", { class: "error" }, [problem]));
    if (repos.length) {
      children.push(githubConnectForm(project, repos, choice, withFont));
    } else if (!problem) {
      children.push(el("p", { class: "note" }, ["No repository yet: add one to the Fontra Hive app on GitHub."]));
    }
  }
  // Any other git host, by address and token.
  const url = el("input", { type: "url", placeholder: "https://gitlab.com/you/your-font.git", maxlength: 300 });
  const token = el("input", { type: "password", autocomplete: "off", maxlength: 300 });
  const otherPath = el("input", { placeholder: "e.g. sources/MyFont.designspace", maxlength: 300, autocomplete: "off" });
  const otherBranch = el("input", { placeholder: "main", maxlength: 100, autocomplete: "off" });
  children.push(
    el("details", { class: "other-host" }, [
      el("summary", {}, ["Another git host (GitLab…)"]),
      form([
        field("Repository address", url),
        field("Access token", token, "With read and write access to that repository only. Kept encrypted."),
        field("Branch", otherBranch),
        field("Font in the repository", otherPath),
      ], "Connect this repository", (f) =>
        connecting(f, "the repository", async () => {
          await call(`${projectPath}/remote`, {
            provider: "git",
            url: url.value.trim(),
            token: token.value.trim(),
            branch: otherBranch.value.trim(),
            path: otherPath.value.trim(),
          }, "PUT");
        }, project, withFont)
      ),
    ])
  );
  panel.append(...children);
}

// Connecting: save the connection, then the first pull (a shallow fetch, and
// for a UFO a conversion: several seconds on a big repository).
function connecting(f, from, save, project, withFont) {
  const button = f.querySelector("button[type=submit]");
  return busy(button, "Saving the connection…", async (step) => {
    await save();
    step(`Fetching the font from ${from}…`);
    await firstPull(project, withFont);
  });
}

// GitHub: repository, branch (its default one to start with) and a menu of
// the fonts hive-api finds in that branch; "Other path…" for anything else.
function githubConnectForm(project, repos, choice, withFont) {
  const projectPath = hiveApiProjectPath(project.id);
  const branch = el("input", { placeholder: "the repository's default branch", maxlength: 100, autocomplete: "off" });
  const fonts = el("select", { "aria-label": "Font in the repository" });
  const path = el("input", {
    class: "hidden",
    "aria-label": "Path of the font in the repository",
    placeholder: "e.g. sources/MyFont.designspace",
    maxlength: 300,
    autocomplete: "off",
  });
  const fontsNote = el("small", { class: "fonts-note" });
  // Nothing found yet (a push still on its way, say): look again on demand,
  // or when one comes back to this tab.
  const again = el("a", {
    href: "#",
    class: "look-again",
    onclick: (event) => {
      event.preventDefault();
      lookForFonts();
    },
  }, ["Look again"]);
  let nothingFound = false;
  const fontsField = el("label", {}, [
    "Font in the repository",
    el("small", {}, [".fontra is fully supported. UFO and designspace are in beta: glyphs and kerning only."]),
    fonts,
    path,
    fontsNote,
  ]);
  let search = 0; // the latest search; older answers are dropped
  let ready = false;
  const f = form([field("Repository", choice), field("Branch", branch), fontsField], "Connect this repository", () =>
    connecting(f, "GitHub", async () => {
      if (!ready) throw new Error("Choose the font in the repository first.");
      const manual = fonts.classList.contains("hidden") || fonts.value === OTHER_PATH;
      await call(`${projectPath}/remote`, {
        repository: choice.value,
        branch: branch.value.trim(),
        path: manual ? path.value.trim() : fonts.value,
      }, "PUT");
    }, project, withFont)
  );
  const submit = f.querySelector("button[type=submit]");
  const setReady = (value) => {
    ready = value;
    submit.disabled = !value;
  };
  const showPath = (shown) => path.classList.toggle("hidden", !shown);
  fonts.addEventListener("change", () => {
    showPath(fonts.value === OTHER_PATH);
    if (fonts.value === OTHER_PATH) path.focus();
  });

  let looked = null; // the repository and branch of the latest search
  async function lookForFonts() {
    const mine = ++search;
    const name = branch.value.trim();
    looked = `${choice.value}\n${name}`;
    fonts.classList.remove("hidden");
    fonts.disabled = true;
    fonts.replaceChildren(el("option", {}, ["Looking for fonts…"]));
    fontsNote.textContent = "";
    fontsNote.classList.remove("error");
    nothingFound = false;
    showPath(false);
    setReady(false);
    let answer;
    try {
      answer = await get(fontsURL(choice.value, name));
    } catch (error) {
      if (mine !== search) return;
      fonts.replaceChildren();
      fonts.classList.add("hidden");
      fontsNote.textContent = error.message;
      fontsNote.classList.add("error");
      // 409: GitHub must be connected again, nothing to connect; otherwise
      // the path can still be typed.
      showPath(error.status !== 409);
      setReady(error.status !== 409);
      return;
    }
    if (mine !== search) return;
    if (!answer.found) {
      fonts.replaceChildren(el("option", {}, [`No branch “${name}” in this repository`]));
      fontsNote.append(again);
      nothingFound = true;
      return;
    }
    if (!answer.fonts.length) {
      fonts.replaceChildren();
      fonts.classList.add("hidden");
      fontsNote.append("No font found in this branch: type its path, or push the font, then ", again, ".");
      nothingFound = true;
      showPath(true);
      setReady(true);
      return;
    }
    fonts.replaceChildren(
      ...answer.fonts.map((p) => el("option", { value: p }, [fontLabel(p)])),
      el("option", { value: OTHER_PATH }, ["Other path…"])
    );
    fonts.value = answer.fonts[0];
    fonts.disabled = false;
    setReady(true);
  }

  const repoChanged = () => {
    const repo = repos.find((r) => r.fullName === choice.value);
    branch.value = repo?.defaultBranch || "";
    lookForFonts();
  };
  choice.addEventListener("change", repoChanged);
  branch.addEventListener("change", () => {
    if (`${choice.value}\n${branch.value.trim()}` !== looked) lookForFonts();
  });
  window.addEventListener("focus", () => {
    if (nothingFound && f.isConnected && !path.value.trim()) lookForFonts();
  });
  repoChanged();
  return f;
}

function pullNotice(result, where) {
  if (!result.commit) return "Nothing new in the repository.";
  const glyphs = result.glyphs.length ? ` (${result.glyphs.length} glyphs changed)` : "";
  if (result.merged) return `The font of ${where} is now the project's${glyphs}.`;
  return `Pulled into ${result.branch}${glyphs}.`;
}

// Right after connecting: a project without its font takes the repository's
// at once; another one gets upstream/<branch> to review and merge.
async function firstPull(project, withFont) {
  const hive = `/api/hive/projects/${encodeURIComponent(project.id)}/remote`;
  if (!withFont || project.capabilities.includes("branch")) {
    try {
      const result = await remoteCall(`${hive}/pull`, "POST");
      notice = pullNotice(result, "the repository");
    } catch (error) {
      notice = `The repository is connected, but the first pull failed: ${error.message}`;
    }
  }
  route();
}

// The project's Git repository as hive-api has it (null: none).
async function loadRemote(project) {
  try {
    return (await get(`${hiveApiProjectPath(project.id)}/remote`)).remote || null;
  } catch (error) {
    return null;
  }
}

async function remotePanel(project, defaultBranch, withFont, remote) {
  const caps = project.capabilities;
  const admin = caps.includes("administer");
  if (!remote && !admin) return null;
  const panel = el("div", { class: "panel remote" }, [
    el("h3", { style: "margin-top:0" }, ["Git repository"]),
  ]);
  if (!remote) {
    panel.append(
      el("p", { class: "note" }, [
        "Keep the project in step with a repository on GitHub: pull what is pushed there, push what the team does here. ",
        el("a", { href: "/git", target: "_blank" }, ["How it works"]),
        ".",
      ])
    );
    await remoteConnectForm(project, panel, withFont);
    return panel;
  }

  const where = remote.repository || remote.url;
  const formatNote = remote.format === "ufo"
    ? " UFO and designspace are in beta: glyphs and kerning are sent, other font-level changes are not."
    : "";
  panel.append(
    el("p", {}, [
      el("b", {}, [where]),
      ` · branch ${remote.branch}` + (remote.path ? ` · ${remote.path}` : ""),
    ]),
    ...(formatNote ? [el("p", { class: "note" }, [formatNote.trim()])] : [])
  );
  const error = el("div", { class: "error" });
  const ok = el("div", { class: "ok" });
  const hive = `/api/hive/projects/${encodeURIComponent(project.id)}/remote`;

  if (remote.status !== "ok") {
    panel.append(el("div", { class: "error notice" }, [remote.statusReason || "The repository is disconnected."]));
  } else {
    const state = el("p", { class: "remote-state" }, ["Checking the repository…"]);
    const actions = el("div", { class: "row" });
    const skipped = el("p", { class: "note skipped" });
    panel.append(state, skipped, actions);
    try {
      const status = await remoteCall(hive);
      state.textContent = remoteSummary(status, defaultBranch);
      const notSent = remote.format === "ufo" ? notSentToUFO(status.pending) : [];
      if (notSent.length) {
        skipped.textContent = `Not sent to the repository: ${notSent.join(", ")}.`;
      }
      if (status.unmerged && caps.includes("merge")) {
        actions.append(
          el("button", {
            onclick: () => openMergeDialog(project.id, {
              from: status.upstreamBranch,
              into: defaultBranch,
              onDone: () => route(),
            }),
          }, [`Merge ${status.upstreamBranch}…`])
        );
      }
      if (caps.includes("branch")) {
        actions.append(
          el("button", {
            class: "secondary",
            onclick: async (event) => {
              error.textContent = ok.textContent = "";
              try {
                const result = await busy(event.currentTarget, "Pulling…", () => remoteCall(`${hive}/pull`, "POST"));
                notice = pullNotice(result, where);
                route();
              } catch (e) {
                error.textContent = e.message;
              }
            },
          }, ["Pull"])
        );
      }
      if (caps.includes("merge") && status.pendingCount) {
        const message = el("input", {
          maxlength: 300,
          placeholder: "Message (default: the latest snapshot's title)",
          "aria-label": "Commit message",
        });
        actions.append(
          message,
          el("button", {
            disabled: !status.canPush,
            title: status.canPush ? "" : "Pull and merge first",
            onclick: async (event) => {
              error.textContent = ok.textContent = "";
              const to = remote.provider === "github" ? "GitHub" : "the repository";
              try {
                const result = await busy(event.currentTarget, `Pushing to ${to}…`, () =>
                  remoteCall(`${hive}/push`, "POST", { message: message.value.trim() })
                );
                notice = result.pushed
                  ? `Pushed ${result.files.length} file${result.files.length === 1 ? "" : "s"} to ${where}.` +
                    (result.skipped.length ? ` Not sent: ${result.skipped.join(", ")}.` : "")
                  : "Nothing to push" + (result.skipped.length ? ` (not sent: ${result.skipped.join(", ")}).` : ".");
                route();
              } catch (e) {
                error.textContent = e.message;
              }
            },
          }, [`Push to ${remote.provider === "github" ? "GitHub" : "the repository"}`])
        );
      }
    } catch (e) {
      state.textContent = "";
      error.textContent = e.message;
    }
  }
  panel.append(error, ok);
  if (admin) {
    panel.append(
      el("div", { class: "row" }, [
        el("button", {
          class: "danger",
          onclick: async (event) => {
            if (!confirm(`Disconnect ${where}? Nothing is deleted, here or there.`)) return;
            error.textContent = "";
            try {
              await busy(event.currentTarget, "Disconnecting…", () =>
                call(`${hiveApiProjectPath(project.id)}/remote`, undefined, "DELETE")
              );
              route();
            } catch (e) {
              error.textContent = e.message;
            }
          },
        }, ["Disconnect"]),
      ])
    );
  }
  return panel;
}

// --- comments ---------------------------------------------------------------------

async function loadComments(projectId) {
  try {
    return await hiveCall(`/api/hive/projects/${encodeURIComponent(projectId)}/comments`);
  } catch (error) {
    return null;
  }
}

function commentsPanel(project, data) {
  const open = data.issues.filter((i) => i.state === "open");
  const mine = data.you
    ? open.filter((i) => i.assignee?.username === data.you.username).length
    : 0;
  return el("div", { class: "panel comments-summary" }, [
    el("h3", { style: "margin-top:0" }, ["Comments"]),
    el("p", { class: "note" }, [
      data.issues.length
        ? `${open.length} open · ${data.issues.length - open.length} resolved` +
          (mine ? ` · ${mine} assigned to you` : "")
        : "No comments yet. In the editor, the Comment tool pins a note to a point of a glyph; a font topic is for everything else.",
    ]),
    data.issues.length || data.can?.comment
      ? el("a", { href: projectHash(project.id) + "/comments" }, [
          el("button", { class: "secondary" }, [data.issues.length ? "See all comments" : "Open a font topic"]),
        ])
      : null,
  ]);
}

// Filters of the comments page, kept in the page's address after "?".
export function filterComments(issues, f, you) {
  const text = (f.q || "").trim().toLowerCase();
  return issues.filter((issue) => {
    if (f.state === "open" && issue.state !== "open") return false;
    if (f.state === "resolved" && issue.state !== "resolved") return false;
    if (f.scope === "font" && !isFontTopic(issue)) return false;
    if (f.scope === "glyphs" && isFontTopic(issue)) return false;
    if (f.glyph && issue.glyph !== f.glyph) return false;
    if (f.branch && issue.branch !== f.branch) return false;
    if (f.label && !(issue.labels || []).includes(f.label)) return false;
    const person = f.person === "me" ? you?.username : f.person;
    if (person) {
      const involved = [issue.author, issue.assignee, ...issue.messages.map((m) => m.author)];
      if (f.role === "assignee" ? issue.assignee?.username !== person : !involved.some((p) => p?.username === person)) {
        return false;
      }
    }
    if (text) {
      const haystack = [issue.glyph, `#${issue.number}`, issue.title, ...(issue.labels || []), ...issue.messages.map((m) => m.text)]
        .join("\n")
        .toLowerCase();
      if (!haystack.includes(text)) return false;
    }
    return true;
  });
}

async function commentsSection(projectId, issueNumber = null) {
  const card = (topicCard = mountTopics(projectId, { issue: issueNumber }));
  const data = await hiveCall(`/api/hive/projects/${encodeURIComponent(projectId)}/comments`);
  if (card !== topicCard) return; // gone to another page meanwhile
  const newestFirst = (list) => [...list].sort((a, b) => b.number - a.number);
  let issues = newestFirst(data.issues);
  const f = { state: "open", scope: "", glyph: "", person: "", role: "involved", label: "", branch: "", q: "" };
  const unique = (values) => [...new Set(values.filter(Boolean))].sort((a, b) => a.localeCompare(b));
  const select = (key, label, options) => {
    const element = el("select", { "aria-label": label, "data-filter": key }, options.map(([value, text]) =>
      el("option", { value }, [text])
    ));
    element.value = f[key];
    element.addEventListener("change", () => {
      f[key] = element.value;
      render();
    });
    return element;
  };
  const people = new Map();
  for (const m of data.members || []) people.set(m.username, m.name || m.username);
  for (const issue of issues) {
    for (const p of [issue.author, issue.assignee, ...issue.messages.map((m) => m.author)]) {
      if (p && !people.has(p.username)) people.set(p.username, p.name || p.username);
    }
  }
  const search = el("input", { type: "search", placeholder: "Search", "aria-label": "Search", "data-filter": "q" });
  search.addEventListener("input", () => {
    f.q = search.value;
    render();
  });
  const filters = el("div", { class: "row comment-filters" }, [
    select("state", "State", [["open", "Open"], ["resolved", "Resolved"], ["all", "All"]]),
    select("scope", "Glyphs or font", [["", "All topics"], ["glyphs", "Glyphs"], ["font", "Font"]]),
    select("glyph", "Glyph", [["", "Any glyph"], ...unique(issues.map((i) => i.glyph)).map((g) => [g, g])]),
    select("person", "Person", [
      ["", "Anyone"],
      ...(data.you ? [["me", "Me"]] : []),
      ...[...people.entries()].sort((a, b) => a[1].localeCompare(b[1])).map(([u, n]) => [u, n]),
    ]),
    select("role", "How", [["involved", "wrote or assigned"], ["assignee", "assigned"]]),
    select("label", "Label", [["", "Any label"], ...unique(issues.flatMap((i) => i.labels || [])).map((l) => [l, l])]),
    unique(issues.map((i) => i.branch)).length > 1
      ? select("branch", "Branch", [["", "Any branch"], ...unique(issues.map((i) => i.branch)).map((b) => [b, b])])
      : null,
    search,
  ]);
  const table = el("table", { class: "people comments" });
  const count = el("p", { class: "note" });
  const render = () => {
    const shown = filterComments(issues, f, data.you);
    count.textContent = `${shown.length} of ${issues.length} comment${issues.length === 1 ? "" : "s"}`;
    table.replaceChildren(
      ...shown.map((issue) => {
        const first = issue.messages[0] || {};
        const replies = issue.messages.length - 1;
        const font = isFontTopic(issue);
        return el("tr", { "data-number": issue.number, class: issue.state + (font ? " font-topic" : "") }, [
          el("td", { class: "number" }, [`#${issue.number}`]),
          font
            ? el("td", { class: "glyph font", title: "About the font" }, [icon("typography"), el("small", {}, ["Font"])])
            : el("td", { class: "glyph", title: [issue.glyph, issue.source?.name].filter(Boolean).join(" · ") }, [
                el("b", {}, [issue.glyph]),
                el("small", {}, [issue.source?.name || ""]),
              ]),
          el("td", { class: "text" }, [
            el("span", { title: issue.title ? first.text || "" : "" }, [issueTitle(issue)]),
            el("small", {}, [
              [
                `${first.author?.name || first.author?.username || "?"}, ${relativeTime(issue.created)}`,
                replies ? `${replies} repl${replies > 1 ? "ies" : "y"}` : null,
                issue.state === "resolved"
                  ? `resolved by ${issue.resolved?.by?.name || issue.resolved?.by?.username || "?"}`
                  : null,
                issue.assignee ? `→ ${issue.assignee.name || issue.assignee.username}` : null,
                mentionedInText(card.mentionedIn(issue.number)),
              ].filter(Boolean).join(" · "),
            ]),
          ]),
          el("td", { class: "labels" }, (issue.labels || []).map((l) => el("span", { class: "label-chip" }, [l]))),
          el("td", { class: "open" }, [
            font
              ? el("button", { class: "secondary open-topic", onclick: () => card.open(issue.number) }, ["Open topic"])
              : el("a", {
                  href: issueLink(projectId, issue),
                  target: editorTabName(projectId), // one editor tab per project, reused
                  title: `Open ${issue.glyph} in the editor, with this comment`,
                }, [
                  el("button", { class: "secondary" }, ["Open glyph"]),
                ]),
          ]),
        ]);
      })
    );
  };
  main().replaceChildren(
    el("h2", {}, [
      el("span", { class: "grow" }, [`${projectId} — comments`]),
      data.can?.comment
        ? el("button", {
            class: "new-topic",
            title: "Open a topic about the font: font info, naming, a decision…",
            onclick: () => card.startFontTopic(),
          }, ["New topic"])
        : null,
      el("a", { href: projectHash(projectId) }, [el("button", { class: "secondary" }, ["Back to Project settings"])]),
    ]),
    el("div", { class: "panel" }, [filters, count, table]),
  );
  // The list follows the card (a topic opened here, a reply from elsewhere).
  let seen = card.dataVersion + 1;
  card.listeners.add(() => {
    if (card.dataVersion === seen) return;
    seen = card.dataVersion;
    issues = newestFirst(card.issues);
    render();
  });
  card.take(data);
  render();
}

// Whether the project has its font yet (a repository on the Fontra server).
// When the server cannot say, assume it does: opening then works as before.
async function hasFont(projectId) {
  try {
    return (await get(`/api/hive/projects/${encodeURIComponent(projectId)}/repository`)).exists !== false;
  } catch (error) {
    return true;
  }
}

async function projectSection(projectId) {
  const base = hiveApiProjectPath(projectId);
  const { project } = await get(base);
  const admin = project.capabilities.includes("administer");
  const withFont = project.trashed || (await hasFont(project.id));
  const message = notice;
  notice = null;
  const content = [
    el("h2", {}, [
      el("span", { class: "grow" }, [`${project.id} — Project settings`, project.trashed ? " (in the trash)" : ""]),
      project.trashed || !withFont ? null : el("a", { href: openURL(project.id) }, [el("button", {}, ["Open"])]),
    ]),
    el("p", { class: "note" }, [`Your role: ${project.role}.`]),
  ];
  // Why the role does less than it says (hive-api's words): no plan, or the
  // project's owner has none.
  if (project.notice) {
    content.push(el("p", { class: "note plan-notice" }, [
      project.notice.text, " ", project.notice.url ? el("a", { href: project.notice.url }, ["Plan and billing"]) : null,
    ]));
  }
  if (message) content.splice(1, 0, el("div", { class: "error notice" }, [message]));
  if (!withFont) {
    content.push(
      el("div", { class: "panel no-font" }, [
        el("h3", { style: "margin-top:0" }, ["No font yet"]),
        admin
          ? el("p", { class: "note" }, ["Import a font below, connect a Git repository, or start a new font."])
          : el("p", { class: "note" }, ["The project's admins have not added its font yet."]),
        admin
          ? el("button", {
              onclick: async (event) => {
                event.target.disabled = true;
                try {
                  // Any read of the project creates it, with an empty font.
                  await get(`/api/hive/projects/${encodeURIComponent(project.id)}/head`);
                  location.href = openURL(project.id);
                } finally {
                  event.target.disabled = false;
                }
              },
            }, ["Start a new font"])
          : null,
      ])
    );
  }

  // The Git repository: right under "No font yet" for a project without
  // its font (it can bring one), after the branches otherwise.
  const remoteRepo = project.trashed ? null : await loadRemote(project);
  const remote = project.trashed
    ? null
    : await remotePanel(project, project.defaultBranch || "main", withFont, remoteRepo);
  if (remote && !withFont) content.push(remote);

  // People
  content.push(
    el("div", { class: "panel" }, [
      el("h3", { style: "margin-top:0" }, ["People"]),
      el("p", { class: "note" }, ["Who has access, with which role; invite people by username or email."]),
      el("button", {
        onclick: () => openShareDialog(project.id, { free: project.id === me.freeProject, billingUrl: me.billingUrl }),
      }, ["Manage people…"]),
    ])
  );
  // Who can change what goes beyond the glyph (an older hive-api: nothing).
  if (!project.trashed) {
    let writers = null;
    try {
      writers = await get(`${base}/writers`);
    } catch (error) {
      writers = null;
    }
    if (writers?.defaultBranch) content.push(defaultBranchPanel(base, writers));
    if (writers) content.push(writersPanel(base, writers));
    // GlyphsApp-compatible (lot g3-s5): the project's admins only.
    if (admin && withFont) {
      const compatible = await glyphsCompatiblePanel(project.id);
      if (compatible) content.push(compatible);
    }
    const presets = await projectPresetsPanel(project, withFont);
    if (presets) content.push(presets);
  }

  let branches = null;
  let branchesBox = null; // redrawn after an import into a new branch
  if (withFont && !project.trashed) {
    try {
      branches = await hiveCall(`/api/hive/projects/${encodeURIComponent(project.id)}/branches`);
    } catch (error) {
      branches = null;
    }
    if (branches) content.push((branchesBox = branchesPanel(project, branches)));
    if (remote) content.push(remote);
    const comments = await loadComments(project.id);
    if (comments) content.push(commentsPanel(project, comments));
  }

  // Download: the sources, or fonts built on the server (managers, admins).
  if (withFont && !project.trashed && project.capabilities.includes("export")) {
    let formats = [];
    let glyphsVersions = null; // the Glyphs download: every branch and snapshot
    try {
      const answer = await get(`/api/hive/export-formats?project=${encodeURIComponent(project.id)}`);
      formats = answer.formats;
      glyphsVersions = answer.glyphs || null;
    } catch (error) {
      formats = [];
    }
    const defaultBranch = branches?.default || project.defaultBranch || "main";
    const branchChoice = branches && branches.branches.length > 1
      ? el("select", { "aria-label": "Branch to download" }, branches.branches.map((b) =>
          el("option", { value: b.name }, [b.name])))
      : null;
    // Or a snapshot, as it was named: what was shown to a client.
    const snapshots = formats.length
      ? await loadSnapshots(project.id, branches ? branches.branches.map((b) => b.name) : [defaultBranch])
      : [];
    const snapshotChoice = snapshots.length
      ? el("select", { "aria-label": "Snapshot to download" }, [
          el("option", { value: "" }, ["None: the latest version"]),
          ...snapshots.map((s) => el("option", { value: s.name }, [`${s.title} · ${snapshotDate(s.time)}`])),
        ])
      : null;
    if (snapshotChoice && branchChoice) {
      snapshotChoice.addEventListener("change", () => (branchChoice.disabled = !!snapshotChoice.value));
    }
    // Glyphs (.glyphs): every version, when the server can write Glyphs files
    // (into the Glyphs source, or a skeleton for a font born in Hive).
    const choices = [...formats];
    if (glyphsVersions && glyphsVersions.available !== false && (glyphsVersions.branches.length || glyphsVersions.snapshots.length)) {
      choices.push({ format: "glyphs", label: glyphsVersions.label, glyphs: true });
    }
    if (formats.length) {
      content.push(
        el("div", { class: "panel" }, [
          el("h3", { style: "margin-top:0" }, ["Download"]),
          branchChoice
            ? el("div", { class: "row" }, [el("span", {}, ["The latest version of the branch"]), branchChoice])
            : el("p", { class: "note" }, [`The latest version of the ${defaultBranch} branch.`]),
          snapshotChoice
            ? el("div", { class: "row" }, [el("span", {}, ["Or a snapshot"]), snapshotChoice])
            : null,
          el("div", { class: "row downloads" }, choices.map(({ format, label, glyphs }) =>
            el("button", {
              class: "secondary",
              "data-format": format,
              hidden: glyphs
                ? !glyphsDownloadShown(glyphsVersions, branchChoice ? branchChoice.value : defaultBranch, null)
                : false,
              onclick: async (event) => {
                event.target.disabled = true;
                try {
                  const branch = branchChoice ? branchChoice.value : defaultBranch;
                  const snapshot = snapshotChoice?.value || null;
                  await exportDownload({ name: project.id, branch }, format, { snapshot });
                } finally {
                  event.target.disabled = false;
                }
              },
            }, [label])
          )),
        ].filter(Boolean))
      );
      const glyphsButton = content.at(-1).querySelector('button[data-format="glyphs"]');
      if (glyphsButton) {
        const update = () => {
          glyphsButton.hidden = !glyphsDownloadShown(
            glyphsVersions,
            branchChoice ? branchChoice.value : defaultBranch,
            snapshotChoice?.value || null
          );
        };
        branchChoice?.addEventListener("change", update);
        snapshotChoice?.addEventListener("change", update);
      }
    }
  }

  if (admin) {
    const name = el("input", { value: project.name, required: true, maxlength: 100 });
    const description = el("input", { value: project.description, maxlength: 300 });
    content.push(
      el("div", { class: "panel" }, [
        el("h3", { style: "margin-top:0" }, ["General"]),
        form([field("Name", name), field("Description", description)], "Save", async () => {
          const { project: saved } = await call(base, { name: name.value.trim(), description: description.value.trim() }, "PATCH");
          if (saved.id !== project.id) location.hash = projectHash(saved.id);
          return "Saved.";
        }),
      ])
    );
    // Or into a new branch, as the editor's Branches › Import into a new
    // branch… (same checks, same words, same route, same rights: admins who
    // may edit, as the server's can.import says): the way back from
    // production, merged in part. Not for a project that follows a Git
    // repository, nor before the project has its font.
    const defaultBranch = branches?.default || project.defaultBranch || "main";
    const offerBranch = withFont && !project.trashed && !remoteRepo && branches?.can?.import === true;
    const replaceChoice = el("input", { type: "radio", name: "import-into", value: "replace", checked: true });
    const branchChoice = el("input", { type: "radio", name: "import-into", value: "branch" });
    const intoBranch = () => offerBranch && branchChoice.checked;
    const branchName = el("input", {
      name: "branch", "aria-label": "Branch name", placeholder: "e.g. production",
      maxlength: 100, autocomplete: "off", spellcheck: "false",
    });
    const branchProblem = (f) =>
      (branchName.value.trim() ? branchNameProblem(branchName.value.trim()) : null) || importFileProblem(f);
    const { input: file, bar, check, elements } = importFields((f) => (intoBranch() ? branchProblem(f) : fontProblem(f)));
    const status = el("p", { class: "note" });
    const outcome = el("div", { class: "ok import-outcome" }); // after an import into a branch
    const replaceNote = el("p", { class: "note" }, [
      "Replaces the project's font with the one you upload, as a new version: the history before it stays, and you can go back to it.",
    ]);
    const branchNote = el("p", { class: "note hidden" }, [importIntoBranchNote(defaultBranch)]);
    const nameField = el("div", { class: "hidden" }, [field("Branch name", branchName)]);
    const showChoice = () => {
      replaceNote.classList.toggle("hidden", intoBranch());
      branchNote.classList.toggle("hidden", !intoBranch());
      nameField.classList.toggle("hidden", !intoBranch());
      outcome.replaceChildren();
      check();
    };
    replaceChoice.addEventListener("change", showChoice);
    branchChoice.addEventListener("change", showChoice);
    branchName.addEventListener("input", check);
    // Replacing the font is changing it: not without "edit".
    if (project.capabilities.includes("edit")) content.push(
      el("div", { class: "panel import-font" }, [
        el("h3", { style: "margin-top:0" }, ["Import a font"]),
        offerBranch
          ? el("div", { class: "choices" }, [
              el("label", {}, [replaceChoice, "Replace the project's font"]),
              el("label", {}, [branchChoice, "Import into a new branch"]),
            ])
          : null,
        replaceNote,
        branchNote,
        offerBranch ? el("p", { class: "note" }, [GLYPHS_CATCH_UP_HOME]) : null,
        form([nameField, ...elements, status, outcome], "Import", async () => {
          outcome.replaceChildren();
          if (intoBranch()) {
            const problem = branchNameProblem(branchName.value.trim()) || importFileProblem(file.files[0]) ||
              (file.files[0] ? null : "Choose a font file.");
            if (problem) throw new Error(problem);
            const name = branchName.value.trim();
            let imported;
            try {
              imported = await importWithProgress(project.id, file.files[0], bar, status, name);
            } finally {
              status.textContent = "";
            }
            const made = imported.branch?.name || name;
            const warned = importWarnings(imported);
            outcome.append(
              `Imported into ${made}.` + (warned ? ` ${warned}` : "") + " ",
              el("a", { href: openURL(project.id, made === defaultBranch ? null : made) }, ["Open the branch"])
            );
            branchName.value = "";
            try {
              const fresh = branchesPanel(project, await hiveCall(`/api/hive/projects/${encodeURIComponent(project.id)}/branches`));
              branchesBox?.replaceWith(fresh);
              branchesBox = fresh;
            } catch (error) {
              // the list is redrawn on the next visit
            }
            return;
          }
          if (!file.files[0]) throw new Error("Choose a font file.");
          if (fontProblem(file.files[0])) throw new Error(fontProblem(file.files[0]));
          const warned = importWarnings(await importWithProgress(project.id, file.files[0], bar, status));
          status.textContent = "";
          if (!withFont) {
            notice = warned ? `The font was imported. ${warned}` : null;
            route(); // the project has its font now: "Open" comes back
          }
          return `Imported ${file.files[0].name}.` + (warned ? ` ${warned}` : "");
        }),
      ])
    );
    content.push(
      el("div", { class: "panel" }, [
        el("h3", { style: "margin-top:0" }, [project.trashed ? "In the trash" : "Trash"]),
        project.trashed
          ? el("div", { class: "row" }, [
              el("button", { onclick: async () => { await call(`${base}/restore`); route(); } }, ["Restore the project"]),
              el("button", {
                class: "danger",
                onclick: () => deleteForGood([project.id], () => (location.hash = "")),
              }, ["Delete for good"]),
            ])
          : el("button", {
              class: "danger",
              onclick: async () => {
                if (!confirm(`Move ${project.id} to the trash? Nobody will see it any more; you can restore it from your projects.`)) return;
                await call(base, undefined, "DELETE");
                location.hash = "";
              },
            }, ["Move to the trash"]),
      ])
    );
  }
  main().replaceChildren(...content);
}

// The Download panel's Glyphs (.glyphs) button: shown when the server can write
// Glyphs files and knows the version chosen (a snapshot, else the latest of the
// branch). Each version is { name, template }: template false for a font born in
// Hive (written into a skeleton); a plain name (an older server) counts too.
export function glyphsDownloadShown(glyphsVersions, branch, snapshot) {
  if (!glyphsVersions || glyphsVersions.available === false) return false;
  const names = (list) => (list || []).map((v) => (typeof v === "string" ? v : v.name));
  return snapshot
    ? names(glyphsVersions.snapshots).includes(snapshot)
    : names(glyphsVersions.branches).includes(branch);
}

// --- beyond the glyph ------------------------------------------------------------------

// What each domain covers, in the designer's words.
export const DOMAIN_HINTS = {
  fontsettings: "Font info, axes, sources and line metrics, features, and the font's other settings",
  kerning: "Kerning pairs and groups",
  plugindata: "What plug-ins keep in the font, such as U+Marks rules and glyph sets",
};
export const WRITERS_CHOICES = [
  ["all", "All designers"],
  ["managers", "Managers and admins only"],
  ["listed", "These people"],
];

// The body of PUT …/writers from the form's state: {domain: {who, people}}.
export function writersPayload(state) {
  const body = {};
  for (const [domain, { who, people }] of Object.entries(state)) {
    body[domain] = who === "listed" ? { who, people: [...people].sort() } : { who };
  }
  return body;
}

// One setting's fieldset: the three choices, and the designers to tick for
// "these people". ``state[setting.id]`` follows the form.
function writersFieldset(setting, data, state, { legend = null, hint = "" } = {}) {
  state[setting.id] = { who: setting.who, people: new Set(setting.people.map((p) => p.username)) };
  const people = el("div", { class: "writers-people", hidden: setting.who !== "listed" },
    data.designers.length
      ? data.designers.map((p) => el("label", { class: "check" }, [
          el("input", {
            type: "checkbox",
            value: p.username,
            checked: state[setting.id].people.has(p.username),
            disabled: !data.canChange,
            onchange: (event) => {
              const chosen = state[setting.id].people;
              if (event.target.checked) chosen.add(p.username);
              else chosen.delete(p.username);
            },
          }),
          p.name,
          el("small", {}, [p.username]),
        ]))
      : [el("p", { class: "note" }, ["No designer on this project yet."])]
  );
  return el("fieldset", { class: "writers-domain", "data-domain": setting.id }, [
    legend ? el("legend", {}, [legend]) : null,
    hint ? el("p", { class: "note" }, [hint]) : null,
    el("div", { class: "choices" }, WRITERS_CHOICES.map(([value, label]) =>
      el("label", {}, [
        el("input", {
          type: "radio",
          name: `writers-${setting.id}`,
          value,
          checked: setting.who === value,
          disabled: !data.canChange,
          onchange: () => {
            state[setting.id].who = value;
            people.hidden = value !== "listed";
          },
        }),
        label,
      ])
    )),
    people,
  ]);
}

// A settings panel: its fieldsets, Save (admins), and what the server said.
function settingsPanel(panel, base, data, message, { title, note, fieldsets, render }) {
  const error = el("div", { class: "error" });
  const ok = el("div", { class: "ok" }, [message || ""]);
  const save = data.canChange
    ? el("button", {
        onclick: async (event) => {
          event.target.disabled = true;
          error.textContent = ok.textContent = "";
          try {
            render(await call(`${base}/writers`, writersPayload(fieldsets.state), "PUT"), "Saved.");
          } catch (e) {
            error.textContent = e.message;
            event.target.disabled = false;
          }
        },
      }, ["Save"])
    : null;
  panel.replaceChildren(
    el("h3", { style: "margin-top:0" }, [title]),
    el("p", { class: "note" }, [note, data.canChange ? "" : " Only the project's admins change these settings."]),
    ...fieldsets.elements,
    error,
    ok,
    save ? el("div", { class: "row" }, [save]) : null,
  );
}

// --- GlyphsApp-compatible (lot g3-s5) --------------------------------------------------
//
// The project's option, kept in the font (every branch, glyphscompat.py):
// the Fontra server reads it and writes it, for the project's admins only
// (/api/hive/projects/<id>/glyphsapp-compatible). The panel is shown to them
// only; the GlyphsApp panel of the editor says it to everyone.

// The panel's words (lot g3-s5c): a short sentence, the two cases on a line each,
// and what turning it on or off does not do.
export const GLYPHSAPP_COMPATIBLE_SENTENCE = "Follow GlyphsApp's model for conditional substitutions.";
export const GLYPHSAPP_COMPATIBLE_ON =
  "On: a pair of a rule is a bracket layer, with rvrn; a rule GlyphsApp cannot write as one bracket is refused.";
export const GLYPHSAPP_COMPATIBLE_OFF =
  "Off: rules stay rules, and are Font settings; the .glyphs download writes only the bracket layers that came from GlyphsApp.";
export const GLYPHSAPP_COMPATIBLE_NOTE =
  "Turning it on or off changes nothing in the font: rules and brackets stay as they are. " +
  "Only the project's admins change it.";

export function glyphsCompatiblePath(projectId) {
  return `/api/hive/projects/${encodeURIComponent(projectId)}/glyphsapp-compatible`;
}

async function glyphsCompatibleCall(path, body) {
  const response = await fetch(path, {
    method: body === undefined ? "GET" : "PUT",
    credentials: "same-origin",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw new Error((await response.text()) || `Error ${response.status}`);
  return response.json();
}

export async function glyphsCompatiblePanel(projectId) {
  const path = glyphsCompatiblePath(projectId);
  let data = null;
  try {
    data = await glyphsCompatibleCall(path);
  } catch (error) {
    return null; // an older server, or none: nothing to show
  }
  if (!data?.mayChange) return null;
  const panel = el("div", { class: "panel glyphsapp-compatible" });
  const render = (data, message = "", problem = "") => {
    const box = el("input", {
      type: "checkbox",
      class: "glyphsapp-compatible-box",
      checked: !!data.on,
      onchange: async (event) => {
        box.disabled = true;
        const on = event.target.checked;
        try {
          const answer = await glyphsCompatibleCall(path, { on });
          render(answer, answer.changed?.length ? `Saved: ${on ? "on" : "off"} in every branch.` : "Saved.");
        } catch (error) {
          render(data, "", error.message);
        }
      },
    });
    panel.replaceChildren(
      el("h3", { style: "margin-top:0" }, ["GlyphsApp-compatible"]),
      el("p", { class: "note" }, [GLYPHSAPP_COMPATIBLE_SENTENCE]),
      el("div", { class: "choices" }, [el("label", {}, [box, "On for this project"])]),
      el("p", { class: "note compatible-on" }, [GLYPHSAPP_COMPATIBLE_ON]),
      el("p", { class: "note compatible-off" }, [GLYPHSAPP_COMPATIBLE_OFF]),
      el("p", { class: "note" }, [GLYPHSAPP_COMPATIBLE_NOTE]),
      el("div", { class: "error" }, [problem]),
      el("div", { class: "ok" }, [message]),
    );
  };
  render(data);
  return panel;
}

// Who can edit the default branch directly: the others work on branches.
function defaultBranchPanel(base, data) {
  const panel = el("div", { class: "panel writers default-branch" });
  const render = (data, message) => {
    const main = data.defaultBranch;
    const state = {};
    settingsPanel(panel, base, data, message, {
      title: `Who can edit ${main.branch} directly`,
      note: `The others work on a branch, which managers and admins merge into ${main.branch}. ` +
        "Managers and admins can always edit it.",
      fieldsets: { state, elements: [writersFieldset(main, data, state)] },
      render,
    });
  };
  render(data);
  return panel;
}

function writersPanel(base, data) {
  const panel = el("div", { class: "panel writers" });
  const render = (data, message) => {
    const state = {};
    const elements = data.domains.map((domain) =>
      writersFieldset(domain, data, state, { legend: domain.label, hint: DOMAIN_HINTS[domain.id] || "" })
    );
    settingsPanel(panel, base, data, message, {
      title: "Who can change what goes beyond the glyph",
      note: "The glyphs stay open to every designer. Managers and admins can always change everything.",
      fieldsets: { state, elements },
      render,
    });
  };
  render(data);
  return panel;
}

// --- merge presets ---------------------------------------------------------------------

// R2d, session 3: the selections kept for merging (a project's, its
// organization's, Hive's own), managed here; chosen in the merge dialog
// (session 4). They are kept by hive-api (/api/…/merge-presets); the Fontra
// server lists Hive's own and counts a list against the font's glyphs. A
// preset's name and its list are people's text: shown as text only.

export const PRESET_LIMITS = { fileBytes: 1_000_000, fileLines: 100_000 };

const AREA_WORDS = {
  glyphs: "glyphs",
  fontInfo: "font info",
  axesAndSources: "axes and sources",
  features: "features",
  statusDefinitions: "development status",
  kerning: "kerning",
  pluginData: "plug-in data",
  glyphInfo: "glyph info",
  other: "other files",
};

function number(n) {
  return Number(n || 0).toLocaleString("en-US");
}

export function fileSize(bytes) {
  if (bytes < 1000) return `${number(bytes)} bytes`;
  if (bytes < 1_000_000) return `${number(Math.round(bytes / 1000))} KB`;
  return `${(bytes / 1_000_000).toFixed(1)} MB`;
}

function ruleWords(rule, files) {
  switch (rule.type) {
    case "glyphSet":
      return `glyph set ${rule.name || "without a name"}`;
    case "unicode":
      return rule.block || (rule.ranges || "").trim();
    case "list": {
      const id = typeof rule.file === "object" && rule.file ? rule.file.id : rule.file;
      const file = id ? files.find((f) => f.id === id) : null;
      if (file) return `the list ${file.name}`;
      if (id) return "a list";
      return `a list of ${number((rule.text || "").split("\n").filter((l) => l.trim()).length)} lines`;
    }
    case "pattern":
      return (rule.pattern || "").trim();
    case "status":
      return rule.labels?.length
        ? `${rule.labels[0].toLowerCase()} sources`
        : `sources with status ${(rule.statuses || []).join(", ")}`;
    case "source":
      return rule.names ? `sources ${rule.names.join(", ")}` : `sources at ${rule.axis} ${rule.value}`;
    case "author":
      return `changed by ${(rule.authors || []).join(", ")}`;
    case "period":
      return "changed in a period";
    case "area": {
      const words = AREA_WORDS[rule.area] || String(rule.area);
      return rule.of === "selectedGlyphs" ? `${words} of these glyphs` : words;
    }
    case "everything":
      return "everything";
    default:
      return String(rule.type);
  }
}

// A preset's selection in words: "JIS 1, kerning of these glyphs; except
// *.vert" (as the server says it in a commit, fontra_hive.mergeselect).
export function presetWords(preset) {
  const selection = preset.selection || {};
  const files = preset.files || [];
  const words = (rules) => rules.map((r) => ruleWords(r, files)).join(", ");
  const parts = [words(selection.include || []) || "nothing"];
  if (selection.exclude?.length) parts.push(`except ${words(selection.exclude)}`);
  const byHand = [];
  if (selection.add?.length) byHand.push(`${selection.add.length} added`);
  if (selection.remove?.length) byHand.push(`${selection.remove.length} removed`);
  if (byHand.length) parts.push(`${byHand.join(" and ")} by hand`);
  const text = parts.join("; ");
  return text.charAt(0).toUpperCase() + text.slice(1) + ".";
}

function shortDate(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

// A .txt file as hive-api takes it: its bytes in base64, checked here first
// (a refusal is said before anything is sent).
export async function readListFile(file) {
  if (!/\.txt$/i.test(file.name)) throw new Error("A list is a .txt file.");
  const bytes = new Uint8Array(await file.arrayBuffer());
  const bom = bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf ? 3 : 0;
  if (bytes.length - bom > PRESET_LIMITS.fileBytes) throw new Error("A list is 1 MB at most.");
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return { name: file.name, content: btoa(binary) };
}

// "3,012 lines, 12 matched no glyph in this project": the Fontra server
// counts the list against the default branch's glyphs.
async function matchSentence(projectId, preset, fileId) {
  const file = preset.files.find((f) => f.id === fileId);
  const lines = `${file.name}: ${number(file.lines)} ${file.lines === 1 ? "line" : "lines"}`;
  if (!projectId) return { text: `${lines}.`, entries: [] };
  try {
    const found = await hiveCall(
      `/api/hive/projects/${encodeURIComponent(projectId)}/merge-presets/${encodeURIComponent(preset.id)}/match`
    );
    const match = found.files.find((f) => f.id === fileId);
    if (!match) return { text: `${lines}.`, entries: [] };
    const missed = match.unmatched.count;
    return {
      text: missed
        ? `${lines}, ${number(missed)} matched no glyph in this project.`
        : `${lines}, each matched a glyph in this project.`,
      entries: match.unmatched.entries,
    };
  } catch (error) {
    return { text: `${lines}.`, entries: [] };
  }
}

function scopeLabel(preset, data, where) {
  if (preset.scope === "hive") return "Hive";
  if (preset.scope === where) return `This ${where}`;
  return data.organization?.name || preset.owner;
}

// The panel of a project's settings (``projectId``) or of an organization's
// (``projectId`` null): ``base`` is hive-api's path of its presets.
function mergePresetsPanel({ base, projectId, data, builtins = [] }) {
  const panel = el("div", { class: "panel merge-presets" });
  const where = projectId ? "project" : "organization";
  let message = null;
  let problem = null;
  let unmatched = [];
  let renaming = null;

  async function reload(text, entries = []) {
    message = text;
    problem = null;
    unmatched = entries;
    renaming = null;
    try {
      data = await get(base);
    } catch (error) {
      problem = error.message;
    }
    render();
  }

  async function act(button, work) {
    button.disabled = true;
    try {
      await work();
    } catch (error) {
      message = null;
      problem = error.message;
      unmatched = [];
      render();
    } finally {
      button.disabled = false;
    }
  }

  function fileButton(label, preset, file) {
    const input = el("input", { type: "file", accept: ".txt,text/plain", hidden: true });
    const button = el("button", { class: "secondary", onclick: () => input.click() }, [label]);
    input.addEventListener("change", () => act(button, async () => {
      const chosen = input.files[0];
      if (!chosen) return;
      const body = await readListFile(chosen);
      let fileId = file?.id;
      if (file) {
        await call(`${base}/${encodeURIComponent(preset.id)}/files/${encodeURIComponent(file.id)}`, body, "PUT");
      } else {
        fileId = (await call(`${base}/${encodeURIComponent(preset.id)}/files`, body)).file;
      }
      const fresh = await get(base);
      const updated = fresh.presets.find((p) => p.id === preset.id);
      const said = await matchSentence(projectId, updated, fileId);
      data = fresh;
      message = said.text;
      problem = null;
      unmatched = said.entries;
      render();
    }));
    return [input, button];
  }

  function actions(preset) {
    if (!preset.canChange || (projectId && preset.scope !== "project") || (!projectId && preset.scope !== "organization")) {
      if (preset.scope === "organization" && projectId) {
        return [el("small", {}, [
          data.organization?.canChange
            ? el("a", { href: `#org/${encodeURIComponent(preset.owner)}` }, ["Change it in the organization's settings"])
            : "Kept by the organization's owners",
        ])];
      }
      return [];
    }
    const file = preset.files[0];
    const remove = el("button", { class: "danger" }, ["Delete"]);
    remove.addEventListener("click", () => {
      if (!confirm(`Delete the preset ${preset.name}? Merges already made keep what they took; nobody can choose it any more.`)) return;
      act(remove, async () => {
        await call(`${base}/${encodeURIComponent(preset.id)}`, undefined, "DELETE");
        await reload(`Deleted ${preset.name}.`);
      });
    });
    return [
      el("button", { class: "secondary", onclick: () => { renaming = preset.id; message = problem = null; render(); } }, ["Rename"]),
      ...fileButton(file ? "Replace the list…" : "Add a list…", preset, file),
      remove,
    ];
  }

  function nameCell(preset) {
    if (renaming !== preset.id) {
      return el("td", { class: "preset-name" }, [
        el("strong", {}, [preset.name]),
        el("small", {}, [presetWords(preset)]),
      ]);
    }
    const input = el("input", { value: preset.name, maxlength: 100, "aria-label": "New name" });
    const save = el("button", { type: "submit" }, ["Save"]);
    const f = el("form", { class: "row rename" }, [
      input,
      save,
      el("button", { type: "button", class: "secondary", onclick: () => { renaming = null; render(); } }, ["Cancel"]),
    ]);
    f.addEventListener("submit", (event) => {
      event.preventDefault();
      act(save, async () => {
        await call(`${base}/${encodeURIComponent(preset.id)}`, { name: input.value.trim() }, "PATCH");
        await reload(`Renamed ${input.value.trim()}.`);
      });
    });
    setTimeout(() => input.focus(), 0);
    return el("td", { class: "preset-name" }, [f]);
  }

  function row(preset) {
    const file = preset.files[0];
    const changed = preset.updatedBy || preset.createdBy;
    return el("tr", { "data-preset": preset.id, "data-scope": preset.scope }, [
      nameCell(preset),
      el("td", {}, [el("span", { class: `badge scope ${preset.scope}` }, [scopeLabel(preset, data, where)])]),
      el("td", { class: "preset-file" }, file
        ? [el("span", {}, [file.name]), el("small", {}, [
            `${number(file.lines)} ${file.lines === 1 ? "line" : "lines"} · ${fileSize(file.size)} · ${shortDate(file.updatedAt)}`,
          ])]
        : [el("small", {}, [preset.scope === "hive" ? "Built into Hive" : "No list"])]),
      el("td", { class: "preset-by" }, preset.scope === "hive"
        ? []
        : [el("span", {}, [changed ? changed.name : "Someone who left"]), el("small", {}, [shortDate(preset.updatedAt)])]),
      el("td", { class: "preset-actions" }, [el("div", { class: "row" }, actions(preset))]),
    ]);
  }

  function newListForm() {
    const name = el("input", { required: true, maxlength: 100, placeholder: "e.g. Glyphs for round 2" });
    // Hive's own button, not the browser's file field (whose words are in the
    // browser's language): the file's name, as text, beside it.
    const file = el("input", { type: "file", accept: ".txt,text/plain", hidden: true });
    const chosen = el("span", { class: "file-chosen quiet" }, ["No file chosen"]);
    const choose = el("button", { type: "button", class: "secondary", onclick: () => file.click() }, ["Choose a .txt file…"]);
    file.addEventListener("change", () => {
      const picked = file.files[0];
      chosen.textContent = picked ? picked.name : "No file chosen";
      chosen.classList.toggle("quiet", !picked);
    });
    const choice = el("div", { class: "row file-choice" }, [file, choose, chosen]);
    return form([
      el("div", { class: "row" }, [field("Name", name), field("List", choice, "a .txt file, one entry per line, UTF-8")]),
    ], "Create the preset", async () => {
      if (!file.files[0]) throw new Error("Choose a .txt file.");
      const body = await readListFile(file.files[0]);
      const { preset } = await call(base, { name: name.value.trim(), file: body });
      const said = await matchSentence(projectId, preset, preset.files[0].id);
      await reload(`Created ${preset.name}. ${said.text}`, said.entries);
    });
  }

  function render() {
    const presets = [...data.presets, ...builtins];
    const intro = projectId
      ? "Selections you use again when you merge a branch: kept here, chosen in the merge dialog. " +
        "A preset only says what to take; who may merge stays the same."
      : "Selections every project of the organization can use when it merges a branch, chosen in the merge dialog.";
    const readOnly = data.canChange
      ? ""
      : projectId
        ? " Only the project's managers and admins change its presets."
        : " Only the organization's owners change its presets.";
    const children = [
      el("h3", { style: "margin-top:0" }, ["Merge presets"]),
      el("p", { class: "note" }, [intro, readOnly]),
      problem ? el("div", { class: "error preset-problem" }, [problem]) : null,
      message ? el("div", { class: "ok preset-message" }, [message]) : null,
      unmatched.length
        ? el("details", { class: "unmatched" }, [
            el("summary", {}, ["Which ones"]),
            el("ul", {}, unmatched.map((entry) => el("li", {}, [entry]))),
          ])
        : null,
      presets.length
        ? el("table", { class: "people presets" }, presets.map(row))
        : el("p", { class: "note" }, [`No preset for this ${where} yet.`]),
    ];
    if (data.canChange) {
      children.push(
        el("details", { class: "new-list-preset" }, [
          el("summary", {}, ["New list preset…"]),
          el("p", { class: "note" }, [
            "A name and a .txt list of glyphs: one entry per line (a glyph name, U+4E00, or characters), " +
              "or a glyph set exported from Fontra. 1 MB and 100,000 lines at most.",
          ]),
          newListForm(),
        ])
      );
    }
    panel.replaceChildren(...children.filter(Boolean));
  }

  render();
  return panel;
}

// The project's panel, with Hive's own presets (from the Fontra server, when
// the project has its font); none when hive-api has no presets (an older
// one) or the person does not merge.
async function projectPresetsPanel(project, withFont) {
  const base = `${hiveApiProjectPath(project.id)}/merge-presets`;
  let data = null;
  try {
    data = await get(base);
  } catch (error) {
    return null;
  }
  let builtins = [];
  if (withFont) {
    try {
      const listed = await hiveCall(`/api/hive/projects/${encodeURIComponent(project.id)}/merge-presets`);
      builtins = listed.presets.filter((p) => p.scope === "hive");
    } catch (error) {
      builtins = [];
    }
  }
  return mergePresetsPanel({ base, projectId: project.id, data, builtins });
}

async function orgPresetsPanel(login) {
  const base = `/api/orgs/${encodeURIComponent(login)}/merge-presets`;
  try {
    return mergePresetsPanel({ base, projectId: null, data: await get(base) });
  } catch (error) {
    return null;
  }
}

// --- organizations ---------------------------------------------------------------------

async function orgsSection() {
  const { organizations } = await get("/api/me/organizations");
  const login = el("input", { required: true, maxlength: 39, pattern: "[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}" });
  const name = el("input", { maxlength: 100 });
  main().replaceChildren(
    el("h2", {}, ["Organizations"]),
    organizations.length
      ? el("div", { class: "grid" }, organizations.map((o) =>
          el("a", { class: "project-card", href: `#org/${encodeURIComponent(o.login)}` }, [
            el("div", { class: "name" }, [o.name]),
            el("div", { class: "owner" }, [o.login]),
            el("div", { class: "foot" }, [el("span", { class: "badge" }, [o.role])]),
          ])))
      : el("p", { class: "empty" }, ["You are not in any organization."]),
    isGuest() ? guestNote() : el("div", { class: "panel", style: "margin-top:1.5em" }, [
      el("h3", { style: "margin-top:0" }, ["New organization"]),
      el("p", { class: "note" }, ["A studio or a team: its projects are shared by its members. You will be its owner."]),
      form([field("Short name", login, "in addresses: letters, digits, hyphens"), field("Full name", name)], "Create", async () => {
        const { organization } = await call("/api/orgs", { login: login.value.trim(), name: name.value.trim() });
        location.hash = `#org/${encodeURIComponent(organization.login)}`;
      }),
    ])
  );
}

async function orgSection(login) {
  const base = `/api/orgs/${encodeURIComponent(login)}`;
  const [{ organization: org }, members] = await Promise.all([get(base), get(`${base}/members`)]);
  const owner = members.canManage;
  const content = [el("h2", {}, [org.name, el("span", { class: "badge" }, [org.login])])];

  const rows = members.members.map((m) => {
    const isYou = m.username === me.username;
    return el("tr", { "data-username": m.username }, [
      el("td", { class: "who" }, [avatar(m, 28), el("div", {}, [`${m.name}${isYou ? " (you)" : ""}`, m.guest ? el("span", { class: "badge guest limited", title: LIMITED_TITLE }, [LIMITED_LABEL]) : null, el("small", {}, [[m.username, m.email].filter(Boolean).join(" · ")])])]),
      el("td", {}, [
        owner && !m.guest
          ? roleSelect(["owner", "member"], m.role, {
              "aria-label": `Role of ${m.name}`,
              onchange: async (e) => {
                try {
                  await call(`${base}/members/${encodeURIComponent(m.username)}`, { role: e.target.value }, "PATCH");
                } catch (error) {
                  alertInPage(error.message);
                }
                route();
              },
            })
          : m.role,
      ]),
      el("td", {}, [
        owner || isYou
          ? el("button", {
              class: "secondary",
              onclick: async () => {
                try {
                  await call(`${base}/members/${encodeURIComponent(m.username)}`, undefined, "DELETE");
                } catch (error) {
                  alertInPage(error.message);
                  return;
                }
                if (isYou) location.hash = "#orgs";
                else route();
              },
            }, [isYou ? "Leave" : "Remove"])
          : null,
      ]),
    ]);
  });
  content.push(el("div", { class: "panel" }, [el("h3", { style: "margin-top:0" }, ["Members"]), el("table", { class: "people" }, rows)]));
  const presets = await orgPresetsPanel(login);
  if (presets) content.push(presets);

  if (owner) {
    const { invitations } = await get(`${base}/invitations`);
    const email = el("input", { type: "email", required: true });
    const role = roleSelect(["member", "owner"], "member");
    content.push(
      el("div", { class: "panel" }, [
        el("h3", { style: "margin-top:0" }, ["Invite"]),
        invitations.length
          ? el("table", { class: "people" }, invitations.map((inv) =>
              el("tr", {}, [
                el("td", {}, [inv.email, el("small", {}, [`invited as ${inv.role}`])]),
                el("td", {}, [el("button", { class: "secondary", onclick: async () => { await call(`${base}/invitations/${inv.id}`, undefined, "DELETE"); route(); } }, ["Cancel"])]),
              ])))
          : null,
        el("p", { class: "note" }, [
          members.inviteNew?.includes("member")
            ? "By email address. Someone without a Hive account yet opens a free account to join as a member: " +
              "on the organization's projects they can review at most (comment and look, not edit)."
            : "People who already have a Hive account, by the address of their account.",
        ]),
        form([el("div", { class: "row" }, [field("Email", email), field("As", role)])], "Send the invitation", async () => {
          await call(`${base}/invitations`, { email: email.value.trim(), role: role.value });
          const sent = email.value.trim();
          route();
          return `Invitation sent to ${sent}.`;
        }),
      ])
    );
    const name = el("input", { value: org.name, maxlength: 100 });
    const baseRole = el("select", {}, [
      el("option", { value: "" }, ["none: only the projects they are invited to"]),
      ...ROLES.filter((r) => r !== "admin").map((r) => el("option", { value: r, selected: r === org.baseRole }, [r])),
    ]);
    const membersOnly = el("input", { type: "checkbox", name: "membersOnly", checked: !!org.membersOnly });
    content.push(
      el("div", { class: "panel" }, [
        el("h3", { style: "margin-top:0" }, ["Settings"]),
        form([
          field("Full name", name),
          field("Members' role on every project", baseRole, "owners are admins of every project"),
          el("label", { class: "check" }, [membersOnly, "Share our projects with our members only (no outside collaborators)"]),
        ], "Save", async () => {
          await call(base, { name: name.value.trim(), baseRole: baseRole.value, membersOnly: membersOnly.checked }, "PATCH");
          return "Saved.";
        }),
      ])
    );
  }
  main().replaceChildren(...content);
}

function alertInPage(message) {
  const box = el("div", { class: "error", style: "margin:1em 0" }, [message]);
  main().prepend(box);
  setTimeout(() => box.remove(), 6000);
}

// --- profile ------------------------------------------------------------------------

// The emails one may stop (hive-api, hive/emailprefs.py), on by default. The
// emails about the account and its plan always go.
function emailsPanel(user) {
  const prefs = user.emailPreferences || { invitations: true, news: true };
  const invitations = el("input", { type: "checkbox", name: "email-invitations" });
  const news = el("input", { type: "checkbox", name: "email-news" });
  invitations.checked = prefs.invitations;
  news.checked = prefs.news;
  return el("div", { class: "panel emails-panel" }, [
    el("h3", { style: "margin-top:0" }, ["Emails"]),
    form(
      [
        el("label", { class: "check" }, [
          invitations,
          el("span", {}, ["When someone invites me to a project or an organization"]),
        ]),
        el("label", { class: "check" }, [
          news,
          el("span", {}, ["Hive's news: what changed in the editor, now and then"]),
        ]),
        el("p", { class: "note" }, [
          "Invitations still wait for you here. Emails about your account and your plan always go.",
        ]),
      ],
      "Save",
      async () => {
        await call(
          "/api/me",
          { emailPreferences: { invitations: invitations.checked, news: news.checked } },
          "PATCH"
        );
        return "Saved.";
      }
    ),
  ]);
}

// The editor's keyboard shortcuts, a setting of the account (hive-api:
// shortcutSet): Fontra's own, or a set close to Glyphs or RoboFont. Saving
// applies it in this browser at once (../shortcuts/shortcut-sets.js, same
// origin as the editor); the editor applies it in the other browsers when it
// opens there.
const SHORTCUT_SETS = [
  {
    value: "fontra",
    label: "Fontra (default)",
    what: "Fontra's own: 1 to 7 for the tools, ⌘← and ⌘→ change glyph, ⌘J joins contours.",
  },
  {
    value: "glyphs",
    label: "Glyphs",
    what:
      "V, P, E, F, T, L, H for the tools; ⌘⇧O removes overlaps; Home and End change glyph; " +
      "⌘⇧C adds a component; ⌘⇧L shows the guides.",
  },
  {
    value: "robofont",
    label: "RoboFont",
    what: "⌘( and ⌘) change glyph; ⌘J or J finds a glyph; ⌥⌘S opens the metrics tool. Fontra's keys for the rest.",
  },
];

async function shortcutSets() {
  if (!window.HiveShortcutSets) await import("../shortcuts/shortcut-sets.js"); // a classic script: sets the global
  return window.HiveShortcutSets;
}

// Every change a set makes, from its file: Fontra's action, the keys, and
// the command of the other application it stands for.
async function shortcutSetList(set, label) {
  const sets = await shortcutSets();
  const [{ preset }, labels] = await Promise.all([sets.load(set), sets.labels()]);
  const titles = labels.titles || {};
  const commands = (labels.commands || {})[set] || {};
  const rows = Object.entries(preset).map(([action, shortCuts]) =>
    el("tr", {}, [
      el("td", {}, [titles[action] || action]),
      el("td", { class: "keys" }, [
        shortCuts.length ? shortCuts.map((s) => sets.shortCutText(s)).join("  or  ") : "none: Fontra's shortcut is taken off",
      ]),
      el("td", { class: "note" }, [commands[action] ? `${label}: ${commands[action]}` : ""]),
    ])
  );
  return el("table", { class: "people shortcut-list" }, [
    el("tr", {}, [el("th", {}, ["In Fontra"]), el("th", {}, ["Keys"]), el("th", {}, ["Stands for"])]),
    ...rows,
  ]);
}

function shortcutsPanel(user) {
  const chosen = SHORTCUT_SETS.some((s) => s.value === user.shortcutSet) ? user.shortcutSet : "fontra";
  const radios = SHORTCUT_SETS.map((s) => {
    const input = el("input", { type: "radio", name: "shortcut-set", value: s.value });
    input.checked = s.value === chosen;
    return el("label", { class: "check shortcut-set" }, [
      input,
      el("span", {}, [el("b", {}, [s.label]), el("small", {}, [s.what])]),
    ]);
  });
  const selected = () => radios.map((r) => r.querySelector("input")).find((i) => i.checked)?.value || "fontra";
  const labelOf = (value) => SHORTCUT_SETS.find((s) => s.value === value).label;
  const lists = SHORTCUT_SETS.filter((s) => s.value !== "fontra").map((s) => {
    const details = el("details", { class: "shortcut-list", "data-set": s.value }, [
      el("summary", {}, [`Every shortcut the ${s.label} set changes`]),
    ]);
    details.addEventListener("toggle", async () => {
      if (!details.open || details.querySelector("table, .error")) return;
      try {
        details.append(await shortcutSetList(s.value, s.label));
      } catch (error) {
        details.append(el("div", { class: "error" }, [error.message]));
      }
    });
    return details;
  });
  const resetError = el("div", { class: "error reset-error" });
  const resetOk = el("div", { class: "ok reset-ok" });
  const reset = el("button", { type: "button", class: "secondary", name: "reset-shortcuts" }, ["Reset this browser to this set"]);
  reset.addEventListener("click", async () => {
    const set = me.shortcutSet || "fontra";
    if (
      !confirm(
        `Use the ${labelOf(set)} shortcuts again in this browser? ` +
          "Shortcuts you changed in Fontra's settings here will be lost."
      )
    )
      return;
    resetError.textContent = resetOk.textContent = "";
    try {
      await (await shortcutSets()).sync(set, { force: true });
      resetOk.textContent = `This browser has the ${labelOf(set)} shortcuts again.`;
    } catch (error) {
      resetError.textContent = error.message;
    }
  });
  return el("div", { class: "panel shortcuts-panel" }, [
    el("h3", { style: "margin-top:0" }, ["Keyboard shortcuts"]),
    form(
      [
        el("fieldset", { class: "shortcut-sets" }, radios),
        ...lists,
        el("p", { class: "note" }, [
          "Applies in every browser where you open Hive. Changes you make in Fontra's Shortcuts " +
            "settings stay in that browser until you choose another set.",
        ]),
      ],
      "Save",
      async () => {
        const set = selected();
        const { user: saved } = await call("/api/me", { shortcutSet: set }, "PATCH");
        me = { ...me, ...saved };
        try {
          await (await shortcutSets()).sync(saved.shortcutSet);
        } catch (error) {
          return `Saved. This browser will take the ${labelOf(saved.shortcutSet)} shortcuts when the editor opens.`;
        }
        return `Saved. The ${labelOf(saved.shortcutSet)} shortcuts are on in this browser; other browsers take them when Hive opens there.`;
      }
    ),
    el("div", { class: "row" }, [reset]),
    resetError,
    resetOk,
  ]);
}

async function profileSection() {
  const { user } = await get("/api/me");
  me = { ...me, ...user };
  const name = el("input", { value: user.name, maxlength: 100 });
  const photo = el("input", { type: "file", accept: "image/png,image/jpeg,image/gif,image/webp" });
  const current = el("input", { type: "password", autocomplete: "current-password", required: true });
  const next = el("input", { type: "password", autocomplete: "new-password", required: true, minlength: 10 });
  const { sessions } = await call("/api/auth/sessions", undefined, "GET");

  const photoError = el("div", { class: "error" });
  photo.addEventListener("change", async () => {
    if (!photo.files[0]) return;
    const body = new FormData();
    body.append("file", photo.files[0]);
    const response = await fetch("/api/me/avatar", { method: "POST", body, credentials: "same-origin" });
    if (!response.ok) {
      photoError.textContent = (await response.json().catch(() => ({}))).detail || "Could not use this image.";
      return;
    }
    route();
  });

  main().replaceChildren(
    el("h2", {}, ["Profile", levelBadge()]),
    ...(isGuest() ? [guestNote()] : []),
    el("div", { class: "panel" }, [
      el("div", { class: "photo" }, [
        avatar(user, 64),
        el("div", {}, [
          el("b", {}, [user.name]),
          el("div", { class: "note" }, [`${user.username} · ${user.email}`]),
          el("div", { class: "row", style: "margin-top:0.6em" }, [
            field("", photo),
            user.avatar ? el("button", { class: "secondary", onclick: async () => { await call("/api/me/avatar", undefined, "DELETE"); route(); } }, ["Remove the photo"]) : null,
          ]),
          photoError,
        ]),
      ]),
      form([field("Your name", name, "as shown to your team")], "Save", async () => {
        await call("/api/me", { name: name.value.trim() }, "PATCH");
        return "Saved.";
      }),
    ]),
    shortcutsPanel(user),
    emailsPanel(user),
    el("div", { class: "panel" }, [
      el("h3", { style: "margin-top:0" }, ["Password"]),
      form([field("Current password", current), field("New password", next, "at least 10 characters")], "Change the password", async () => {
        await call("/api/auth/password/change", { current: current.value, password: next.value });
        current.value = next.value = "";
        return "Changed. You were signed out everywhere else.";
      }),
    ]),
    el("div", { class: "panel" }, [
      el("h3", { style: "margin-top:0" }, ["Where you are signed in"]),
      el("table", { class: "people" }, sessions.map((s) =>
        el("tr", {}, [
          el("td", {}, [s.userAgent || "Unknown browser", el("small", {}, [`last used ${new Date(s.lastUsedAt).toLocaleString()}${s.current ? " · this browser" : ""}`])]),
          el("td", {}, [s.current ? null : el("button", { class: "secondary", onclick: async () => { await call(`/api/auth/sessions/${s.id}`, undefined, "DELETE"); route(); } }, ["Sign out"])]),
        ]))),
      el("div", { class: "row", style: "margin-top:1em" }, [
        el("button", { class: "secondary", onclick: async () => { await call("/api/auth/logout-all"); location.replace("/"); } }, ["Sign out everywhere"]),
      ]),
    ])
  );
}

// --- routing ----------------------------------------------------------------------------

export function parseHash(hash) {
  const parts = hash.replace(/^#/, "").split("/").map(decodeURIComponent);
  switch (parts[0]) {
    case "":
      return { section: "projects" };
    case "new":
      return { section: "projects", view: "new" };
    case "project":
      if (parts.length === 4 && parts[3] === "comments") {
        return { section: "projects", view: "comments", project: `${parts[1]}/${parts[2]}` };
      }
      if (parts.length === 5 && parts[3] === "comments" && /^[1-9]\d*$/.test(parts[4])) {
        return { section: "projects", view: "comments", project: `${parts[1]}/${parts[2]}`, issue: Number(parts[4]) };
      }
      return parts.length === 3 ? { section: "projects", view: "project", project: `${parts[1]}/${parts[2]}` } : { section: "projects" };
    case "orgs":
      return { section: "orgs" };
    case "org":
      return { section: "orgs", view: "org", login: parts[1] };
    case "profile":
      return { section: "profile" };
    default:
      return { section: "projects" };
  }
}

// New terms of use to accept (hive-api, hive/terms.py): asked before anything
// else on the home page, once, after the opening. The same three boxes as at
// sign-up; the terms of sale come with paying.
function termsSection() {
  const terms = me.termsToAccept;
  const box = el("input", { type: "checkbox", name: "accept" });
  const privacy = el("input", { type: "checkbox", name: "privacy" });
  const age = el("input", { type: "checkbox", name: "age" });
  const link = (href, text) => el("a", { href, target: "_blank", rel: "noopener" }, [text]);
  const f = form(
    [
      el("label", { class: "check" }, [
        box,
        el("span", {}, ["I have read and I accept the ", link(`${terms.url}#en`, "terms of use"), "."]),
      ]),
      el("label", { class: "check" }, [
        privacy,
        el("span", {}, ["I have read the ", link("/privacy", "privacy policy"), "."]),
      ]),
      el("label", { class: "check" }, [age, el("span", {}, ["I certify that I am 15 or older."])]),
    ],
    "Accept and go on",
    async () => {
      if (!box.checked || !privacy.checked || !age.checked) {
        throw new Error("Tick the three boxes to go on.");
      }
      const { user } = await call("/api/me/accept-terms", {
        version: terms.version,
        readPrivacy: true,
        certifyAge: true,
      });
      me = { ...me, ...user };
      route();
    }
  );
  main().replaceChildren(
    el("div", { class: "panel terms-panel" }, [
      el("h2", { style: "margin-top:0" }, ["Terms of use"]),
      el("p", { class: "note" }, [
        terms.text,
        " ",
        el("a", { href: `${terms.url}#en`, target: "_blank", rel: "noopener" }, ["Read the terms"]),
      ]),
      f,
    ])
  );
}

async function route() {
  const where = parseHash(location.hash);
  topicCard?.dispose();
  topicCard = null;
  if (me?.termsToAccept) {
    termsSection();
    return;
  }
  for (const link of document.querySelectorAll("nav a")) {
    link.classList.toggle("current", link.dataset.section === where.section);
  }
  try {
    if (where.view === "new") await newProjectSection();
    else if (where.view === "project") await projectSection(where.project);
    else if (where.view === "comments") await commentsSection(where.project, where.issue);
    else if (where.view === "org") await orgSection(where.login);
    else if (where.section === "orgs") await orgsSection();
    else if (where.section === "profile") await profileSection();
    else await projectsSection();
  } catch (error) {
    if (error.status === 401) {
      location.replace("/");
      return;
    }
    main().replaceChildren(el("p", { class: "error" }, [error.status === 404 ? "Not found." : error.message]));
  }
}

export async function start() {
  // A tab that was an editor and came here (My projects…) is not one any
  // more: "Open glyph" must not land in this very tab.
  try {
    if (window.name.startsWith(EDITOR_TAB_PREFIX)) window.name = "";
  } catch (error) {
    // nothing to do
  }
  try {
    me = (await get("/api/me")).user;
  } catch (error) {
    location.replace("/"); // not signed in any more
    return;
  }
  if (me.billingUrl) {
    document.querySelector(".home-bar nav")?.append(el("a", { href: me.billingUrl }, ["Plan and billing"]));
  }
  window.addEventListener("hashchange", route);
  listenForGitHub();
  notice = takeGitHubNotice() || notice;
  await Promise.all([showInvitations(), route()]);
}

if (!window.__hiveHomeNoAutoStart) start();
