"""The relay to hive-api (hivemanager, --proxy) leaves Fontra's own
functions to the Fontra server: POST /api/unionPath and the other path
operations, and pasting from another app (R-14: they answered 404 behind
the relay, as they did on fontrahive.com before its Caddyfile was fixed)."""

from aiohttp import web

from fontra_hive.hivemanager import FONTRA_API_FUNCTIONS, RELAYED_API_PATH


async def relay(request):
    return web.Response(text="hive-api")


async def fontra(request):
    return web.Response(text="fontra")


def router():
    """In the order the Fontra server adds them: the project manager's
    routes first, then its own POST /api/{function}."""
    app = web.Application()
    app.router.add_route("*", RELAYED_API_PATH, relay)
    app.router.add_post("/api/{function:.*}", fontra)
    return app.router


def resolve(method, path):
    from aiohttp.test_utils import make_mocked_request

    import asyncio

    request = make_mocked_request(method, path)
    match = asyncio.run(router().resolve(request))
    return match.handler


def test_fontras_functions_reach_fontra():
    for name in FONTRA_API_FUNCTIONS:
        assert resolve("POST", f"/api/{name}") is fontra, name


def test_everything_else_goes_to_hive_api():
    for method, path in [
        ("GET", "/api/me"),
        ("PATCH", "/api/me"),
        ("POST", "/api/auth/login"),
        ("POST", "/api/unionPaths"),
        ("POST", "/api/unionPath/x"),
        ("GET", "/api/projects/ana/Font"),
    ]:
        assert resolve(method, path) is relay, path


def test_the_list_is_fontras():
    try:
        from fontra.core.serverutils import apiFunctions
    except ImportError:  # skia-pathops not installed here
        return
    assert set(FONTRA_API_FUNCTIONS) <= set(apiFunctions)
