"""No test reaches the real ComfyUI on Zoro (conftest.no_real_comfyui): ordinary tests once sent real picture jobs there."""

import asyncio
import os

import httpx
import pytest

from conftest import UNROUTABLE_COMFYUI, ZORO_HOSTS
from scene.providers import comfyui


def test_the_default_comfyui_address_points_nowhere_in_a_test():
    assert comfyui.DEFAULT_URL == UNROUTABLE_COMFYUI
    assert os.environ["SCENE_COMFYUI_URL"] == UNROUTABLE_COMFYUI


@pytest.mark.parametrize("host", ZORO_HOSTS)
def test_a_request_to_zoro_is_refused_before_it_leaves(host):
    with pytest.raises(RuntimeError, match="real ComfyUI"):
        httpx.Client(timeout=1).get("http://{}:8188/system_stats".format(host))

    async def ask():
        async with httpx.AsyncClient(timeout=1) as client:
            await client.get("http://{}:8188/queue".format(host))
    with pytest.raises(RuntimeError, match="real ComfyUI"):
        asyncio.run(ask())


def test_the_adapter_made_with_the_default_address_never_reaches_zoro():
    adapter = comfyui.ComfyUI(comfyui.DEFAULT_URL)
    assert not any(host in adapter.base_url for host in ZORO_HOSTS)


def test_the_test_studio_has_no_comfyui_provider_left(client):
    db = client.app.state.db
    rows = db.all("SELECT kind, base_url, active FROM providers WHERE kind = 'comfyui'")
    assert not [r for r in rows if r["active"] and any(h in (r["base_url"] or "") for h in ZORO_HOSTS)]


def test_other_addresses_still_work_through_the_guard():
    def answer(request):
        return httpx.Response(200, json={"ok": True})
    with httpx.Client(transport=httpx.MockTransport(answer)) as fake:
        assert fake.get("http://comfy.test:8188/system_stats").json() == {"ok": True}
