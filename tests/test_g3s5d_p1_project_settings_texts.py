"""Lot g3-s5d, point 1: the page of a project (client/account/home.js, the page
the Projects tab opens) is called *Project settings* everywhere: its title, and
the buttons and links that lead to it. Read from the sources: no browser needed
(the pages themselves are exercised by test_home_js.py and test_views_js.py)."""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent / "src" / "fontra_hive"
HOME = (ROOT / "client" / "account" / "home.js").read_text(encoding="utf-8")
VIEWS = (ROOT / "client" / "views" / "hive-views.js").read_text(encoding="utf-8")
MANAGER = (ROOT / "projectmanager.py").read_text(encoding="utf-8")


def test_the_title_of_the_page_says_project_settings():
    assert "`${project.id} — Project settings`" in HOME


def test_the_comments_page_goes_back_to_project_settings():
    assert '["Back to Project settings"]' in HOME
    assert "Back to the project" not in HOME


def test_the_project_card_button_says_project_settings():
    card = HOME[HOME.index("function projectCard") : HOME.index("async function projectsSection")]
    assert '["Project settings"]' in card and '["Settings"]' not in card


def test_the_other_texts_that_name_the_page():
    assert "Start the GitHub connection from Project settings in Hive." in HOME
    assert '"Change in Project settings" : "See Project settings"' in VIEWS
    assert "has its own setting, in Project settings." in MANAGER


def test_no_text_calls_the_page_the_project_or_the_projects_settings():
    for name, source in (("home.js", HOME), ("hive-views.js", VIEWS), ("projectmanager.py", MANAGER)):
        for old in ("Back to the project", "the project's settings", "a project's settings in Hive"):
            strings = [m for m in re.findall(r'"[^"\n]*"|`[^`\n]*`', source) if old in m]
            assert not strings, (name, old, strings)
