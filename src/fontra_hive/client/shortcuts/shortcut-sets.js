// Fontra Hive: the person's shortcut set ("Fontra", "Glyphs", "RoboFont"),
// a setting of their account (hive-api: shortcutSet in /api/me), applied in
// each browser where they open Hive.
//
// Fontra keeps its shortcuts in localStorage, one key per action,
// "fontra-actions-<actionIdentifier>", holding the action's info as JSON; of
// that, only customShortCuts counts when the page registers the action
// (fontra-core/src/actions.js: absent or null = Fontra's default, [] = no
// shortcut). Hive does not change Fontra: it writes those keys itself.
//
// A mark, "hive-shortcut-set" = "<set>@<version>", says what was applied in
// this browser (the version is a print of the set's file, which changes when
// tools/build_preset.py changes the set):
//   - another set: every "fontra-actions-*" back to customShortCuts null (as
//     Fontra's "Reset all shortcuts" does), then the set's shortcuts, then the
//     mark; for "fontra", the reset alone;
//   - the same set, another version: the set's actions only (and those the
//     previous version had and this one has not, back to Fontra's), nothing
//     else, so the person's own changes stay;
//   - the same set and version: nothing, so changes made in Fontra's
//     Shortcuts settings stay in this browser until another set is chosen;
//   - no mark yet and Fontra's set: the mark alone (shortcuts changed in
//     this browser before Hive had sets stay).
// The actions written last time are kept under "hive-shortcut-set-actions".
//
// In a Fontra page already running (the editor, when Hive's module learns the
// account's set), the page has read localStorage already: each key changed is
// then announced to it as a "storage" event, the way another tab's change
// reaches it, and Fontra reads the key again (ObservableController's
// synchronizeWithLocalStorage) — what setCustomShortCuts would do, without
// importing Fontra's modules. An action the page has not registered ignores
// it and reads the key when it registers.
//
// A classic script: loaded with <script src>, or imported for its side
// effect (import "/hive/shortcuts/shortcut-sets.js"); either way it sets
// globalThis.HiveShortcutSets. What localStorage holds is data: read with
// JSON.parse in a try, anything unexpected left alone.
//
// Copyright (c) 2026 Jérémie Hornus / U+Type — GPLv3, see LICENSE.
(function (root) {
  "use strict";

  var SETS = ["fontra", "glyphs", "robofont"];
  var DEFAULT_SET = "fontra";
  var DEFAULT_VERSION = "default"; // "fontra@default": Fontra's own shortcuts
  var PREFIX = "fontra-actions-";
  var MARK_KEY = "hive-shortcut-set";
  var ACTIONS_KEY = "hive-shortcut-set-actions";
  var BASE = "/hive/shortcuts/";
  var MODIFIERS = ["commandKey", "ctrlKey", "altKey", "shiftKey", "metaKey"];

  function isSet(name) {
    return SETS.indexOf(name) !== -1;
  }

  // A print of a set's file (FNV-1a, 32 bits, over its UTF-16 code units):
  // the same text, the same version, in the page and in the tests.
  function versionOf(text) {
    var hash = 0x811c9dc5;
    for (var i = 0; i < text.length; i++) {
      hash ^= text.charCodeAt(i);
      hash = Math.imul(hash, 0x01000193) >>> 0;
    }
    return ("0000000" + hash.toString(16)).slice(-8);
  }

  function parseJSON(text) {
    if (typeof text !== "string") return undefined;
    try {
      return JSON.parse(text);
    } catch (error) {
      return undefined;
    }
  }

  function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
  }

  // A shortcut as Fontra writes one: a string baseKey and true modifiers.
  function cleanShortCut(value) {
    if (!isObject(value) || typeof value.baseKey !== "string" || !value.baseKey) return null;
    var shortCut = { baseKey: value.baseKey };
    MODIFIERS.forEach(function (name) {
      if (value[name] === true) shortCut[name] = true;
    });
    return shortCut;
  }

  // A set's file: {actionIdentifier: [shortcut, …]}; anything else dropped.
  function cleanPreset(value) {
    var preset = {};
    if (!isObject(value)) return preset;
    Object.keys(value).forEach(function (action) {
      if (!action || !Array.isArray(value[action])) return;
      preset[action] = value[action].map(cleanShortCut).filter(Boolean);
    });
    return preset;
  }

  // "glyphs@1a2b3c4d" -> {set, version}; null when absent or not ours.
  function readMark(storage) {
    var raw;
    try {
      raw = storage.getItem(MARK_KEY);
    } catch (error) {
      return null;
    }
    if (typeof raw !== "string") return null;
    var at = raw.indexOf("@");
    var set = at === -1 ? raw : raw.slice(0, at);
    if (!isSet(set)) return null;
    return { set: set, version: at === -1 ? "" : raw.slice(at + 1) };
  }

  function markOf(set, version) {
    return set + "@" + version;
  }

  function storageKeys(storage) {
    var keys = [];
    for (var i = 0; i < storage.length; i++) {
      var k = storage.key(i);
      if (typeof k === "string") keys.push(k);
    }
    return keys;
  }

  // Write customShortCuts of one action; returns the key if it changed.
  // A key there is kept whole (Fontra wrote the action's info into it), a
  // key absent is made with customShortCuts alone; a key whose value is not
  // an object is left alone.
  function writeAction(storage, action, shortCuts) {
    var key = PREFIX + action;
    var raw = storage.getItem(key);
    var info;
    if (raw === null) {
      if (shortCuts === null) return null; // nothing stored: already Fontra's
      info = {};
    } else {
      info = parseJSON(raw);
      if (!isObject(info)) return null;
    }
    info.customShortCuts = shortCuts;
    var text = JSON.stringify(info);
    if (text === raw) return null;
    storage.setItem(key, text);
    return key;
  }

  // Every Fontra action back to its default shortcuts.
  function resetAll(storage) {
    var changed = [];
    storageKeys(storage).forEach(function (key) {
      if (key.indexOf(PREFIX) !== 0) return;
      var info = parseJSON(storage.getItem(key));
      if (!isObject(info) || info.customShortCuts == null) return;
      var done = writeAction(storage, key.slice(PREFIX.length), null);
      if (done) changed.push(done);
    });
    return changed;
  }

  function readActions(storage) {
    var list = parseJSON(storage.getItem(ACTIONS_KEY));
    return Array.isArray(list)
      ? list.filter(function (a) {
          return typeof a === "string" && a;
        })
      : [];
  }

  // What to do in this browser for ``set`` at ``version``:
  // "set" (another set), "update" (same set, another version), "none",
  // "mark" (first time, Fontra's set: only the mark is written).
  function plan(storage, set, version, force) {
    var mark = readMark(storage);
    // Hive never set anything here and Fontra's shortcuts are wanted: the
    // person's own changes, made before Hive had sets, stay.
    if (!force && !mark && set === DEFAULT_SET) return "mark";
    if (force || !mark || mark.set !== set) return "set";
    return mark.version === version ? "none" : "update";
  }

  // Apply a set to ``storage`` (localStorage, or a stand-in in the tests).
  // ``preset``: the set's {action: [shortcuts]} ({} for "fontra").
  // ``force``: as for another set (the profile's "Reset this browser").
  // Returns {action: "set" | "update" | "none", changed: [keys]}.
  function apply(storage, set, version, preset, force) {
    if (!isSet(set)) set = DEFAULT_SET;
    if (set === DEFAULT_SET) {
      preset = {};
      version = DEFAULT_VERSION;
    }
    preset = cleanPreset(preset);
    var action = plan(storage, set, version, force);
    var changed = [];
    function add(key) {
      if (key && changed.indexOf(key) === -1) changed.push(key);
    }
    if (action === "none") return { action: action, changed: changed };
    var actions = Object.keys(preset);
    if (action === "mark") {
      storage.setItem(ACTIONS_KEY, "[]");
      storage.setItem(MARK_KEY, markOf(set, version));
      return { action: action, changed: changed };
    }
    if (action === "set") {
      resetAll(storage).forEach(add);
    } else {
      // A version without an action the previous one had: back to Fontra's.
      readActions(storage).forEach(function (old) {
        if (actions.indexOf(old) === -1) add(writeAction(storage, old, null));
      });
    }
    actions.forEach(function (name) {
      add(writeAction(storage, name, preset[name]));
    });
    storage.setItem(ACTIONS_KEY, JSON.stringify(actions));
    storage.setItem(MARK_KEY, markOf(set, version));
    return { action: action, changed: changed };
  }

  // Tell a Fontra page running in this window that keys changed.
  function announce(keys, storage) {
    if (typeof root.dispatchEvent !== "function" || typeof root.StorageEvent !== "function") return;
    keys.forEach(function (key) {
      try {
        root.dispatchEvent(
          new root.StorageEvent("storage", {
            key: key,
            newValue: storage.getItem(key),
            storageArea: storage,
            url: root.location ? root.location.href : "",
          })
        );
      } catch (error) {
        // a browser without a StorageEvent constructor: read at the next page
      }
    });
  }

  // A set's file from the server: {preset, version}.
  function load(set, fetchImpl) {
    if (!isSet(set) || set === DEFAULT_SET) {
      return Promise.resolve({ preset: {}, version: DEFAULT_VERSION });
    }
    var doFetch = fetchImpl || root.fetch.bind(root);
    return doFetch(BASE + "fontra-shortcuts-" + set + ".json", { credentials: "same-origin" })
      .then(function (response) {
        if (!response.ok) throw new Error("The shortcut set could not be loaded (" + response.status + ").");
        return response.text();
      })
      .then(function (text) {
        return { preset: cleanPreset(parseJSON(text)), version: versionOf(text) };
      });
  }

  // The account's set, in this browser: load it and apply it if needed;
  // ``force`` applies it again over the person's own changes. Resolves to
  // apply()'s result ({action: "none"} without localStorage).
  function sync(set, options) {
    options = options || {};
    if (!isSet(set)) set = DEFAULT_SET;
    var storage = options.storage || safeLocalStorage();
    if (!storage) return Promise.resolve({ action: "none", changed: [] });
    return load(set, options.fetch).then(function (loaded) {
      var result = apply(storage, set, loaded.version, loaded.preset, options.force);
      if (options.announce !== false) announce(result.changed, storage);
      return result;
    });
  }

  function safeLocalStorage() {
    try {
      return root.localStorage || null;
    } catch (error) {
      return null; // storage refused (private mode, policy)
    }
  }

  function labels(fetchImpl) {
    var doFetch = fetchImpl || root.fetch.bind(root);
    return doFetch(BASE + "shortcut-labels.json", { credentials: "same-origin" })
      .then(function (response) {
        return response.ok ? response.json() : {};
      })
      .catch(function () {
        return {};
      });
  }

  // How a shortcut reads on a Mac, with Fontra's signs in Fontra's order
  // (its Shortcuts settings): e.g. "⌘⇧O", "⌘⌥P".
  var KEY_SIGNS = {
    ArrowUp: "↑",
    ArrowDown: "↓",
    ArrowLeft: "←",
    ArrowRight: "→",
    Delete: "⌦",
    Backspace: "⌫",
    Home: "Home",
    End: "End",
    Space: "Space",
  };
  function shortCutText(shortCut) {
    var text = "";
    if (shortCut.commandKey || shortCut.metaKey) text += "⌘";
    if (shortCut.shiftKey) text += "⇧";
    if (shortCut.ctrlKey) text += "⌃";
    if (shortCut.altKey) text += "⌥";
    var base = shortCut.baseKey;
    return text + (KEY_SIGNS[base] || (base.length === 1 ? base.toUpperCase() : base));
  }

  root.HiveShortcutSets = {
    SETS: SETS,
    DEFAULT_SET: DEFAULT_SET,
    DEFAULT_VERSION: DEFAULT_VERSION,
    MARK_KEY: MARK_KEY,
    ACTIONS_KEY: ACTIONS_KEY,
    PREFIX: PREFIX,
    isSet: isSet,
    versionOf: versionOf,
    readMark: readMark,
    plan: plan,
    apply: apply,
    announce: announce,
    load: load,
    sync: sync,
    labels: labels,
    shortCutText: shortCutText,
  };
})(typeof window !== "undefined" ? window : globalThis);
