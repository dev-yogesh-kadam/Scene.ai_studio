"""The admin connection check uses a simulated server, never a real GPU."""
import asyncio

import httpx
import pytest

from scene.comfy import connection


@pytest.mark.parametrize("url", ["http://127.0.0.1:8188", "http://169.254.169.254", "http://8.8.8.8",
                                 "http://host", "file:///tmp", "http://name@10.1.1.1", "http://10.0.0.1/path",
                                 "http://10.0.0.1:99999", "", None])
def test_invalid_address(url):
    with pytest.raises(ValueError):
        connection.address(url)


def test_comfy_check(monkeypatch):
    url = connection.address(" http://192.168.1.50:8188/ ")
    assert url == "http://192.168.1.50:8188"
    client = httpx.AsyncClient

    def answer(request):
        assert request.url.host == "192.168.1.50"
        if request.url.path == "/system_stats":
            return httpx.Response(200, json={"system": {"comfyui_version": "0.42.3"}, "devices": [{"name": "GPU"}]})
        assert request.url.path == "/prompt"
        return httpx.Response(200, json={"exec_info": {"queue_remaining": 2}})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(answer), **kwargs))
    assert asyncio.run(connection.check(url)) == {"version": "0.42.3", "device": "GPU", "remaining": 2}
