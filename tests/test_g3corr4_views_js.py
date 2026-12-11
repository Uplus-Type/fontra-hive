"""g3-corr4, point 2, the page side: a rule processing other than the
brackets' one, in a font with brackets, is refused by the server with a
warning ("Rule processing to confirm [tags]: …"). Hive's net around
Fontra's editFinal (installEditGuard) asks in a dialog of Hive's own
(Fontra's Font info is not changed): confirmed, it sends the same change
again with the rule processing confirmed (hiveEditFinalConfirmed); kept,
the change is taken back, as any refusal.

In a headless browser (skipped without Playwright and Chromium)."""

import pathlib
import sys

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from test_g3corr_views_js import module_page  # noqa: E402
from test_views_js import browser_and_url  # noqa: E402,F401

SCENARIO = """async ([answer, secondFails]) => {
  const m = window.hiveModule;
  const calls = [], said = [], external = [];
  const err = new Error("Error: ReadOnlyError('Rule processing to confirm [rclt]: the font has 1 bracket (A). With rclt, in Hive\\\\'s fonts, they will apply after the other features (rvrn applies them first); the .glyphs keeps rvrn, as GlyphsApp does for bracket layers. Change the Rule processing anyway?')");
  const fc = {
    editFinal: async () => { calls.push("editFinal"); throw err; },
    font: {
      hiveEditFinalConfirmed: async (...a) => {
        calls.push(["confirmed", a[2], a[3], a[4]]);
        if (secondFails) throw new Error("Error: ReadOnlyError('the font changed')");
        return "ok";
      },
    },
    notifyChangeListeners: () => calls.push("notified"),
  };
  const controller = { fontController: fc, externalChange: async (c) => external.push(c) };
  m.installEditGuard(controller, {
    say: (t) => said.push(t),
    ask: async (t) => (calls.push(["asked", t]), answer),
  });
  const result = await fc.editFinal({ f: "change" }, { f: "rollback" }, "rule processing", true);
  await new Promise((r) => setTimeout(r, 20));
  return { calls, said, external, result: result instanceof Error ? "error" : result };
}"""


def test_the_question_is_read(browser_and_url):  # noqa: F811
    page = module_page(browser_and_url)
    out = page.evaluate(
        """() => {
          const m = window.hiveModule;
          return [
            m.ruleProcessingQuestion("Rule processing to confirm [rclt]: the font has 2 brackets (A, dollar)."),
            m.ruleProcessingQuestion("Rule processing to confirm [calt rclt]: x"),
            m.ruleProcessingQuestion("Rule processing to confirm [none]: x"),
            m.ruleProcessingQuestion("Font settings are kept to some people on this project. Ask a manager."),
          ];
        }"""
    )
    assert out[0] == {"tags": ["rclt"], "text": "the font has 2 brackets (A, dollar)."}
    assert out[1]["tags"] == ["calt", "rclt"] and out[2]["tags"] == []
    assert out[3] is None
    assert page.errors == []


def test_confirmed_the_same_change_goes_with_the_rule_processing(browser_and_url):  # noqa: F811
    page = module_page(browser_and_url)
    out = page.evaluate(SCENARIO, [True, False])
    assert out["calls"][0] == "editFinal"
    assert out["calls"][1][0] == "asked" and out["calls"][1][1].startswith("the font has 1 bracket (A).")
    assert out["calls"][2] == ["confirmed", "rule processing", True, ["rclt"]]
    assert out["calls"][3] == "notified"
    assert out["said"] == [] and out["external"] == [] and out["result"] == "ok"


def test_kept_the_change_is_taken_back(browser_and_url):  # noqa: F811
    page = module_page(browser_and_url)
    out = page.evaluate(SCENARIO, [False, False])
    assert [c if isinstance(c, str) else c[0] for c in out["calls"]] == ["editFinal", "asked"]
    assert out["external"] == [{"f": "rollback"}] and out["said"] == [] and out["result"] == "error"


def test_refused_again_it_is_said_and_taken_back(browser_and_url):  # noqa: F811
    page = module_page(browser_and_url)
    out = page.evaluate(SCENARIO, [True, True])
    assert out["said"] == ["Not saved: the font changed"]
    assert out["external"] == [{"f": "rollback"}] and out["result"] == "error"


def test_the_dialog_asks_and_answers(browser_and_url):  # noqa: F811
    page = module_page(browser_and_url)
    page.evaluate(
        """() => { window.answer = window.hiveModule.askRuleProcessing("the font has 1 bracket (A)."); }"""
    )
    assert page.locator(".hive-rule-processing h3").inner_text() == "Change the Rule processing?"
    assert "1 bracket (A)" in page.locator(".hive-rule-processing .question").inner_text()
    page.locator(".hive-rule-processing button.change").click()
    assert page.evaluate("() => window.answer") is True
    assert page.locator(".hive-rule-processing").count() == 0
    page.evaluate(
        """() => { window.answer = window.hiveModule.askRuleProcessing("x"); }"""
    )
    page.keyboard.press("Escape")
    assert page.evaluate("() => window.answer") is False
    page.evaluate("""() => { window.answer = window.hiveModule.askRuleProcessing("x"); }""")
    page.locator(".hive-rule-processing button.keep").click()
    assert page.evaluate("() => window.answer") is False
    assert page.errors == []
