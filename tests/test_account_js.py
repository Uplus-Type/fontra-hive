"""Hive with hive-api, in a headless browser: the account pages
(client/account) and the Share dialog in hive-api mode, against a mocked
server. Skipped without Playwright."""

import functools
import http.server
import json
import os
import pathlib
import threading

import pytest

playwright_sync = pytest.importorskip("playwright.sync_api")

CLIENT_DIR = pathlib.Path(__file__).parent.parent / "src" / "fontra_hive" / "client"
CHROMIUM = "/opt/pw-browsers/chromium"

# fetch answered from window.answers: {"METHOD path": [status, body]}; every
# call is recorded in window.calls. location.replace is recorded, not done.
MOCK = """
window.calls = [];
window.went = null;
window.fetch = async (url, options = {}) => {
  const parsed = new URL(url, location.href);
  const path = parsed.pathname;
  const method = options.method || "GET";
  const body = options.body ? JSON.parse(options.body) : null;
  window.calls.push({ method, path, body, query: parsed.search });
  const [status, data] = window.answers[`${method} ${path}${parsed.search}`] ||
    window.answers[`${method} ${path}`] || [404, { detail: "Not found." }];
  return new Response(data === null ? null : JSON.stringify(data), { status });
};
"""


@pytest.fixture(scope="module")
def browser_and_url():
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=os.fspath(CLIENT_DIR)
    )
    handler.log_message = lambda *args: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with playwright_sync.sync_playwright() as p:
            options = {"executable_path": CHROMIUM} if os.path.exists(CHROMIUM) else {}
            try:
                browser = p.chromium.launch(**options)
            except Exception as error:
                pytest.skip(f"no Chromium for Playwright: {error}")
            yield browser, f"http://127.0.0.1:{server.server_address[1]}"
            browser.close()
    finally:
        server.shutdown()


def account_page(browser_and_url, name, answers, fragment=""):
    """One of the account pages, its module started by hand after the mock."""
    browser, base = browser_and_url
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    html = (CLIENT_DIR / "account" / name).read_text()
    html = html.replace(
        '<script type="module" src="/hive/account/account.js"></script>',
        "<script>window.__hiveAccountNoAutoStart = true;"
        + MOCK
        + f"window.answers = {json.dumps(answers)};</script>",
    )
    page.route(
        "**/page.html*",
        lambda route: route.fulfill(content_type="text/html", body=html),
    )
    page.goto(f"{base}/page.html{fragment}")
    page.evaluate("""async () => {
        const m = await import('/account/account.js');
        window.accountModule = m;
      }""")
    page.errors = errors
    return page


def test_login_page(browser_and_url):
    answers = {
        "POST /api/auth/refresh": [401, {"detail": "Please sign in again."}],
        "POST /api/auth/login": [401, {"detail": "Incorrect username or password."}],
    }
    page = account_page(browser_and_url, "login.html", answers)
    # Run the page's code with location.replace captured.
    page.evaluate("""() => {
          const m = window.accountModule;
          window.safe = [m.safeRef('/editor.html?project=a/b'), m.safeRef('//evil.example'),
                         m.safeRef('https://evil.example'), m.safeRef(null)];
        }""")
    assert page.evaluate("window.safe") == ["/editor.html?project=a/b", "/", "/", "/"]
    # Whatever the browser makes of it, the page stays on this site: a
    # backslash reads as a slash, tabs and newlines are dropped.
    hostile = [
        "/\\evil.example",
        "/\\\\evil.example",
        "\\evil.example",
        "/\t/evil.example",
        "/\n/evil.example",
        "/%5cevil.example",
        "/ok/path",
    ]
    origins = page.evaluate(
        """(refs) => refs.map((r) => {
             const kept = window.accountModule.safeRef(r);
             return [kept, new URL(kept, location.href).origin === location.origin];
           })""",
        hostile,
    )
    assert all(same for _, same in origins), origins
    assert [kept for kept, _ in origins] == ["/"] * 6 + ["/ok/path"]
    # The unprotected check would have gone elsewhere: the test sees it.
    assert page.evaluate(
        "new URL('/\\\\evil.example', location.href).origin !== location.origin"
    )
    # Run the page itself: a second copy of the module, which starts.
    page.evaluate("""async () => {
          window.__hiveAccountNoAutoStart = false;
          await import('/account/account.js?start=1');
        }""")
    page.wait_for_selector("#login:not(.hidden)")
    page.fill("input[name=login]", "fabio")
    page.fill("#login input[name=password]", "nope")
    page.click("button[type=submit]")
    page.wait_for_function("document.querySelector('.error').textContent.length > 0")
    assert page.inner_text(".error") == "Incorrect username or password."
    login = page.evaluate("calls.find(c => c.path === '/api/auth/login')")
    assert login["body"] == {"login": "fabio", "password": "nope"}
    assert page.errors == []
    page.close()


def test_request_an_invitation_from_the_sign_in_page(browser_and_url):
    answers = {
        "POST /api/auth/refresh": [401, {"detail": "Please sign in again."}],
        "POST /api/waitlist": [202, None],
    }
    page = account_page(browser_and_url, "login.html", answers, "#request")
    page.evaluate("""async () => {
          window.__hiveAccountNoAutoStart = false;
          await import('/account/account.js?start=1');
        }""")
    # Opened directly by /#request (a link from a landing page).
    page.wait_for_selector("#request:not(.hidden)")
    assert page.evaluate("document.activeElement.name") == "email"
    # The bots' field: out of sight (account.css) and out of the tab order.
    assert page.get_attribute(".hp input", "tabindex") == "-1"
    assert page.get_attribute(".hp", "aria-hidden") == "true"
    page.fill("#request input[name=email]", "zoe@example.com")
    page.fill("#request input[name=fullname]", "Zoé")
    page.fill("#request input[name=organization]", "Zoé Type")
    page.fill("#request textarea[name=message]", "Two designers, one variable family.")
    page.click("#request button[type=submit]")
    page.wait_for_selector("#request-sent:not(.hidden)")
    assert "zoe@example.com" in page.inner_text("#request-sent")
    sent = page.evaluate("calls.find(c => c.path === '/api/waitlist')")
    assert sent["body"] == {
        "email": "zoe@example.com",
        "name": "Zoé",
        "organization": "Zoé Type",
        "message": "Two designers, one variable family.",
        "website": "",
    }
    assert page.errors == []
    page.close()


def test_invitation_page_signs_up(browser_and_url):
    answers = {
        "POST /api/invitations/lookup": [
            200,
            {
                "invitation": {
                    "email": "zoe@example.com",
                    "project": "uplustype/Mutator",
                    "organization": None,
                    "role": "observer",
                    "target": "project uplustype/Mutator",
                    "invitedBy": {"username": "jeremie", "name": "Jérémie Hornus"},
                },
                "hasAccount": False,
            },
        ],
        "GET /api/me": [401, {"detail": "Unauthorized"}],
        "POST /api/auth/refresh": [401, {"detail": "Please sign in again."}],
        "POST /api/invitations/signup": [
            422,
            {"detail": "This name is already taken."},
        ],
    }
    page = account_page(browser_and_url, "invitation.html", answers, "#tok%2Fen")
    page.evaluate("""async () => {
          document.body.dataset.page = 'invitation';
          window.__hiveAccountNoAutoStart = false;
          await import('/account/account.js?start=2');
        }""")
    page.wait_for_selector("#signup:not(.hidden)")
    assert page.inner_text(".lead") == (
        "Jérémie Hornus invited zoe@example.com to work on uplustype/Mutator as observer."
    )
    assert page.inner_text("#signup .email") == "zoe@example.com"
    lookup = page.evaluate("calls.find(c => c.path === '/api/invitations/lookup')")
    assert lookup["body"] == {"token": "tok/en"}  # from the fragment, decoded
    page.fill("#signup input[name=username]", "zoe")
    page.fill("#signup input[name=fullname]", "Zoé")
    page.fill("#signup input[name=password]", "a good passphrase")
    page.fill("#signup input[name=password2]", "another one!!")
    # Three boxes to tick (the terms of use, the privacy policy, 15 or
    # older): the browser keeps the form until they are.
    for name in ("terms", "privacy", "age"):
        page.click("#signup button[type=submit]")
        assert page.evaluate(
            f"!document.querySelector('#signup input[name={name}]').validity.valid"
        )
        assert not page.evaluate(
            "calls.some(c => c.path === '/api/invitations/signup')"
        )
        page.check(f"#signup input[name={name}]")
    page.click("#signup button[type=submit]")
    page.wait_for_function(
        "document.querySelector('#signup .error').textContent.length > 0"
    )
    assert page.inner_text("#signup .error") == "The two passwords differ."
    page.fill("#signup input[name=password2]", "a good passphrase")
    page.click("#signup button[type=submit]")
    page.wait_for_function(
        "document.querySelector('#signup .error').textContent.includes('taken')"
    )
    signup = page.evaluate("calls.find(c => c.path === '/api/invitations/signup')")
    assert signup["body"] == {
        "token": "tok/en",
        "username": "zoe",
        "name": "Zoé",
        "password": "a good passphrase",
        "acceptTerms": True,
        "readPrivacy": True,
        "certifyAge": True,
    }
    assert page.errors == []
    page.close()


# --- the Share dialog with hive-api -------------------------------------------------

VIEW_PAGE = """<!doctype html><html><head>
<script>
  window.__hiveViewsNoAutoStart = true;
  %(mock)s
  window.answers = %(answers)s;
  window.editorController = {
    sceneSettings: { selectedGlyphName: "B" },
    fontController: { backendInfo: { projectManagerFeatures: {} } },
  };
</script>
</head><body>
<div class="top-bar-container" style="display:grid;height:35px">
  <div class="menubar">Fontra</div>
  <div id="fontra-project-name">uplustype/Mutator</div>
</div>
</body></html>"""

BASE = "/api/projects/uplustype/Mutator"


def share_answers():
    return {
        "GET /api/hive/me": [
            200,
            {
                "user": {"username": "fabio", "name": "Fabio Rossi", "email": ""},
                "accounts": True,
                "source": "hive-api",
            },
        ],
        "GET /api/hive/projects/uplustype%2FMutator/access": [
            200,
            {"role": "manager", "capabilities": ["read", "edit", "invite"]},
        ],
        "POST /api/hive/projects/uplustype%2FMutator/presence": [200, {"others": []}],
        f"GET {BASE}/members": [
            200,
            {
                "members": [
                    {
                        "username": "jeremie",
                        "name": "Jérémie Hornus",
                        "email": "j@x",
                        "role": "admin",
                        "via": "organization U+Type",
                        "collaboratorRole": None,
                    },
                    {
                        "username": "fabio",
                        "name": "Fabio Rossi",
                        "email": "f@x",
                        "role": "manager",
                        "via": "collaborator",
                        "collaboratorRole": "manager",
                    },
                    {
                        "username": "ana",
                        "name": "Ana López",
                        "email": "a@x",
                        "role": "observer",
                        "via": "collaborator",
                        "collaboratorRole": "observer",
                    },
                ],
                "canManage": True,
                "you": "fabio",
                "roles": ["observer", "reviewer", "designer", "manager"],
                "accounts": True,
            },
        ],
        f"GET {BASE}/invitations": [
            200,
            {
                "invitations": [
                    {
                        "id": 7,
                        "email": "zoe@example.com",
                        "role": "designer",
                        "invitee": None,
                    }
                ]
            },
        ],
        f"PUT {BASE}/collaborators/ana": [200, {}],
        f"DELETE {BASE}/invitations/7": [204, None],
        f"POST {BASE}/invitations": [201, {"invitation": {}}],
    }


def test_share_dialog_with_hive_api(browser_and_url):
    browser, base = browser_and_url
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    html = VIEW_PAGE % {"mock": MOCK, "answers": json.dumps(share_answers())}
    page.route(
        lambda url: "/editor.html" in url,  # a glob's * stops at the "/" of owner/name
        lambda route: route.fulfill(content_type="text/html", body=html),
    )
    page.goto(f"{base}/editor.html?project=uplustype/Mutator")
    page.evaluate("""async () => {
        const m = await import('/views/hive-views.js');
        window.hive = await m.start();
        window.hiveModule = m;
      }""")
    assert page.evaluate("hive.source") == "hive-api"
    assert page.evaluate("hiveModule.hiveApiProjectPath('uplustype/Mutator')") == BASE
    page.evaluate("editorController.getFileMenuItems()[0].callback()")
    page.wait_for_selector(".hive-dialog .hive-member.pending")
    rows = page.evaluate(
        "[...document.querySelectorAll('.hive-member')]"
        ".map(r => r.innerText.replace(/\\s+/g, ' ').trim())"
    )
    assert (
        rows[0].startswith("JH Jérémie Hornus")
        and "admin · organization U+Type" in rows[0]
    )
    assert "Fabio Rossi (you)" in rows[1]
    assert "zoe@example.com" in rows[3] and "pending" in rows[3]
    # Jérémie's role comes from the organization: no menu, no ×.
    assert (
        page.evaluate(
            "document.querySelector(\".hive-member[data-username='jeremie'] select\")"
        )
        is None
    )
    page.select_option("select[aria-label='Role of Ana López']", "designer")
    page.wait_for_timeout(50)
    page.click(".hive-member[data-invitation='7'] .remove")
    page.wait_for_timeout(50)
    page.fill("input[aria-label='Username or email']", "new@example.com")
    page.select_option("select[aria-label='Role']", "reviewer")
    page.click(".hive-dialog .add button")
    page.wait_for_selector(".hive-dialog .done")
    assert (
        page.inner_text(".hive-dialog .done") == "Invitation sent to new@example.com."
    )
    page.fill("input[aria-label='Username or email']", "zoe")
    page.press("input[aria-label='Username or email']", "Enter")
    page.wait_for_timeout(50)
    writes = page.evaluate(
        "calls.filter(c => c.path.startsWith('/api/projects') && c.method !== 'GET')"
        ".map(c => [c.method, c.path, c.body])"
    )
    assert writes == [
        ["PUT", f"{BASE}/collaborators/ana", {"role": "designer"}],
        ["DELETE", f"{BASE}/invitations/7", None],
        [
            "POST",
            f"{BASE}/invitations",
            {"email": "new@example.com", "role": "reviewer"},
        ],
        ["POST", f"{BASE}/invitations", {"username": "zoe", "role": "designer"}],
    ]
    assert errors == []
    page.close()


def test_invitation_page_says_a_guest_account(browser_and_url):
    lookup = {
        "invitation": {
            "email": "zoe@example.com",
            "project": "uplustype/Mutator",
            "organization": None,
            "role": "reviewer",
            "target": "project uplustype/Mutator",
            "invitedBy": {"username": "jeremie", "name": "Jérémie Hornus"},
            "accountType": "guest",
        },
        "hasAccount": False,
    }
    answers = {
        "POST /api/invitations/lookup": [200, lookup],
        "GET /api/me": [401, {"detail": "Unauthorized"}],
        "POST /api/auth/refresh": [401, {"detail": "Please sign in again."}],
    }
    page = account_page(browser_and_url, "invitation.html", answers, "#tok")
    page.evaluate("""async () => {
          document.body.dataset.page = 'invitation';
          window.__hiveAccountNoAutoStart = false;
          await import('/account/account.js?start=3');
        }""")
    page.wait_for_selector("#signup:not(.hidden)")
    assert page.is_visible("#signup .guest")
    # True before subscriptions open (a guest account) and after (Free).
    assert "free" in page.inner_text("#signup .guest")
    assert "guest" not in page.inner_text("#signup .guest")
    assert page.is_visible("#signup a[href='/charter']")
    for name in ("terms", "privacy", "age"):
        assert page.is_visible(f"#signup label.check input[name={name}][required]")
    assert page.is_visible("#signup a[href='/privacy']")
    assert page.errors == []
    page.close()


def open_share(browser_and_url, answers):
    browser, base = browser_and_url
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    html = VIEW_PAGE % {"mock": MOCK, "answers": json.dumps(answers)}
    page.route(
        lambda url: "/editor.html" in url,
        lambda route: route.fulfill(content_type="text/html", body=html),
    )
    page.goto(f"{base}/editor.html?project=uplustype/Mutator")
    page.evaluate("""async () => {
        const m = await import('/views/hive-views.js');
        window.hiveModule = m;
        window.hive = await m.start();
      }""")
    page.evaluate("editorController.getFileMenuItems()[0].callback()")
    page.wait_for_selector(".hive-dialog .add input")
    page.errors = errors
    return page


def test_share_dialog_admins_invite_new_addresses_as_guests(browser_and_url):
    answers = share_answers()
    members = answers[f"GET {BASE}/members"][1]
    members["roles"] = ["observer", "reviewer", "designer", "manager", "admin"]
    members["inviteNew"] = ["observer", "reviewer"]
    members["members"][2]["guest"] = True  # Ana: reviewer at most (a guest, or no plan)
    members["members"].append(
        {
            "username": "tom",
            "name": "Tom Weber",
            "email": "t@x",
            "role": "designer",
            "via": "collaborator",
            "collaboratorRole": "designer",
            "guest": True,  # a designer whose role cannot be used here for now
        }
    )
    page = open_share(browser_and_url, answers)
    ana = page.inner_text(".hive-member[data-username='ana']")
    assert "reviewer at most" not in ana and "guest" not in ana  # her menu says it
    tom = page.inner_text(".hive-member[data-username='tom']")
    assert "reviewer at most" in tom
    assert page.query_selector("select[aria-label='Role of Tom Weber']") is None
    choices = page.evaluate(
        "[...document.querySelectorAll(\"select[aria-label='Role of Ana López'] option\")]"
        ".map(o => o.value)"
    )
    assert choices == ["observer", "reviewer"]
    assert page.is_hidden(".hive-dialog .guest-line")
    page.fill(".hive-dialog .add input", "new@example.com")
    page.wait_for_selector(".hive-dialog .guest-line:not([hidden])")
    # Default role designer: a new address needs reviewer or observer.
    assert "only be invited as reviewer or observer" in page.inner_text(".guest-line")
    page.select_option(".hive-dialog .add select", "reviewer")
    assert "will open a free account" in page.inner_text(".guest-line")
    page.click(".hive-dialog .add button")
    page.wait_for_function(
        f"calls.some(c => c.path === '{BASE}/invitations' && c.method === 'POST')"
    )
    post = page.evaluate(
        f"calls.find(c => c.path === '{BASE}/invitations' && c.method === 'POST')"
    )
    assert post["body"] == {"email": "new@example.com", "role": "reviewer"}
    assert page.errors == []
    page.close()


def test_share_dialog_managers_see_no_guest_line(browser_and_url):
    answers = share_answers()
    answers[f"GET {BASE}/members"][1]["inviteNew"] = []
    page = open_share(browser_and_url, answers)
    page.fill(".hive-dialog .add input", "new@example.com")
    assert page.is_hidden(".hive-dialog .guest-line")
    assert "already have a Hive account" in page.inner_text(
        ".hive-dialog .note:not(.guest-line)"
    )
    page.close()


def test_guest_badge_in_the_user_menu(browser_and_url):
    answers = share_answers()
    answers["GET /api/me"] = [
        200,
        {
            "user": {
                "username": "fabio",
                "name": "Fabio Rossi",
                "email": "f@x",
                "accountType": "guest",
            }
        },
    ]
    page = open_share(browser_and_url, answers)
    page.keyboard.press("Escape")
    page.click(".hive-chip")
    page.wait_for_selector(".hive-menu .hive-guest-badge")
    assert page.inner_text(".hive-menu .hive-guest-badge") == "Guest"
    page.close()


# --- the plan Free (hive-api from the opening of subscriptions) ----------------------


def menu_badge(browser_and_url, user):
    answers = share_answers()
    answers["GET /api/me"] = [
        200,
        {"user": {"username": "fabio", "name": "Fabio Rossi", "email": "f@x", **user}},
    ]
    page = open_share(browser_and_url, answers)
    page.keyboard.press("Escape")
    page.click(".hive-chip")
    page.wait_for_selector(".hive-menu .who")
    badge = page.query_selector(".hive-menu .hive-guest-badge")
    text = badge.inner_text() if badge else None
    page.close()
    return text


def test_plan_badges_in_the_user_menu(browser_and_url):
    # Free's alias in accountType is "guest": level comes first.
    for level, alias, badge in [
        ("free", "guest", "Free"),
        ("guest", "guest", "Guest"),
        ("solo", "full", "Solo"),
        ("studio", "full", "Studio"),
    ]:
        user = {"level": level, "accountType": alias}
        assert menu_badge(browser_and_url, user) == badge
    trial = {"level": "solo", "trial": {"daysLeft": 12, "endsAt": "2026-11-01"}}
    assert menu_badge(browser_and_url, trial) == "Trial · 12 days left"
    assert menu_badge(browser_and_url, {}) is None


FREE_LIMIT = (
    "Free includes one designer, one reviewer and one observer. "
    "Subscribe to Solo to add more."
)


def free_share_answers(free_project):
    answers = share_answers()
    answers["GET /api/me"] = [
        200,
        {
            "user": {
                "username": "fabio",
                "name": "Fabio Rossi",
                "email": "f@x",
                "level": "free",
                "accountType": "guest",
                "ownPlan": False,
                "freeProject": free_project,
                "freeProjectToChoose": False,
                "billingUrl": "/billing",
            }
        },
    ]
    answers[f"POST {BASE}/invitations"] = [403, {"detail": FREE_LIMIT}]
    return answers


def test_share_dialog_on_ones_free_project(browser_and_url):
    page = open_share(browser_and_url, free_share_answers("uplustype/Mutator"))
    # One line under the invite field: the limits replace the general one.
    assert len(page.query_selector_all(".hive-dialog .invite-legend")) == 1
    line = page.query_selector(".hive-dialog .free-line")
    assert line is not None
    # Fabio (manager: the designer's place) and Ana (observer) are collaborators;
    # the pending invitation is a designer's: the reviewer's place is left.
    assert line.inner_text() == (
        "Free includes one designer, one reviewer and one observer besides you, "
        "pending invitations included. Taken: designer, observer. "
        "Subscribe to Solo to add more. Plan and billing"
    )
    assert line.query_selector("a").get_attribute("href") == "/billing"
    assert "They receive an email" not in page.inner_text(".hive-dialog")
    # Over the limits, hive-api says no, and the dialog says why.
    page.fill(".hive-dialog .add input", "zoe")
    page.click(".hive-dialog .add button")
    page.wait_for_selector(".hive-dialog .error")
    assert page.inner_text(".hive-dialog .error") == FREE_LIMIT
    assert page.errors == []
    page.close()


def test_share_dialog_free_project_of_the_hive_team(browser_and_url):
    """The team's account may invite anyone, but not past a Free project's
    limits: the line says so, and not "Anyone"."""
    answers = free_share_answers("uplustype/Mutator")
    members = answers[f"GET {BASE}/members"][1]
    members["roles"] = ["observer", "reviewer", "designer", "manager", "admin"]
    members["inviteNew"] = list(members["roles"])
    page = open_share(browser_and_url, answers)
    legend = page.inner_text(".hive-dialog .invite-legend")
    assert "Taken: designer, observer." in legend
    assert "These limits hold for the Hive team's account too." in legend
    assert "Anyone" not in page.inner_text(".hive-dialog")
    page.close()
    # Elsewhere, the team's account may invite anyone.
    answers = share_answers()
    members = answers[f"GET {BASE}/members"][1]
    members["roles"] = ["observer", "reviewer", "designer", "manager", "admin"]
    members["inviteNew"] = list(members["roles"])
    page = open_share(browser_and_url, answers)
    assert page.inner_text(".hive-dialog .invite-legend") == (
        "Anyone, by username or email. "
        "They receive an email with a link, valid 7 days, and join when they accept."
    )
    assert page.query_selector(".hive-dialog .free-line") is None
    page.close()


def test_free_places_taken(browser_and_url):
    page = open_share(browser_and_url, share_answers())
    result = page.evaluate("""async () => {
        const m = await import('/views/hive-views.js');
        const member = (username, role) => ({ username, via: 'collaborator', collaboratorRole: role });
        const owner = { username: 'ana', via: 'owner', collaboratorRole: null };
        const legend = (data) => m.inviteLegend('ana/Font', data, { free: true });
        return {
          none: m.freePlacesTaken('ana/Font', { members: [owner], invitations: [] }),
          // the owner is never a place; a manager or an admin takes the designer's
          admin: m.freePlacesTaken('ana/Font', {
            members: [owner, { ...owner, collaboratorRole: 'designer' }, member('tom', 'admin')],
          }),
          pending: m.freePlacesTaken('ana/Font', {
            members: [owner, member('tom', 'reviewer')],
            invitations: [{ role: 'observer' }],
          }),
          noneText: legend({ members: [owner], invitations: [], roles: ['observer'] }),
          allText: legend({
            members: [owner, member('tom', 'manager'), member('zoe', 'reviewer')],
            invitations: [{ role: 'observer' }],
            roles: ['observer'],
          }),
        };
      }""")
    assert result["none"] == []
    assert result["admin"] == ["designer"]
    assert result["pending"] == ["reviewer", "observer"]
    assert "None is taken yet." in result["noneText"]
    assert "All three places are taken." in result["allText"]
    assert "Hive team" not in result["allText"]
    page.close()


def open_user_menu(browser_and_url, access):
    answers = share_answers()
    answers["GET /api/hive/projects/uplustype%2FMutator/access"] = [200, access]
    page = open_share(browser_and_url, answers)
    page.keyboard.press("Escape")
    page.click(".hive-chip")
    page.wait_for_selector(".hive-menu .who")
    return page


def test_project_settings_in_the_user_menu(browser_and_url):
    access = {"role": "admin", "capabilities": ["administer", "edit", "invite", "read"]}
    page = open_user_menu(browser_and_url, access)
    links = page.evaluate(
        "[...document.querySelectorAll('.hive-menu a')].map(a => [a.textContent, a.getAttribute('href')])"
    )
    assert links == [
        ["My projects", "/"],
        ["Profile", "/#profile"],
        ["Share…", None],
        ["Project settings", "/#project/uplustype/Mutator"],
        ["What's new", "/changelog"],
        ["Blog", "/blog"],
        ["Features", "/features"],
        ["Pricing", "/pricing"],
        ["Your fonts stay yours", "/charter"],
        ["Sign out", "/hive/logout"],
    ]
    # In an editor tab the site and the profile open in another tab: the font
    # stays where it is.
    assert page.evaluate(
        "[...document.querySelectorAll('.hive-menu a')].filter(a => a.target == '_blank').length"
    ) == 6
    assert page.evaluate(
        "hiveModule.projectSettingsURL('u+type/My Font')"
    ) == "/#project/u%2Btype/My%20Font"
    assert page.errors == []
    page.close()
    # Any role: everyone has the project's page, with what their role allows.
    access = {"role": "reviewer", "capabilities": ["comment", "read"]}
    page = open_user_menu(browser_and_url, access)
    assert "Project settings" in page.inner_text(".hive-menu")
    page.close()


def test_share_dialog_elsewhere_has_no_free_line(browser_and_url):
    page = open_share(browser_and_url, free_share_answers("fabio/Other"))
    assert page.query_selector(".hive-dialog .free-line") is None
    page.close()
    # Before subscriptions open: no Free project, no line.
    page = open_share(browser_and_url, share_answers())
    assert page.query_selector(".hive-dialog .free-line") is None
    page.close()
