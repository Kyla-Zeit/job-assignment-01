from importlib.util import find_spec


def test_uvicorn_install_includes_a_websocket_transport() -> None:
    assert find_spec("websockets") is not None or find_spec("wsproto") is not None
