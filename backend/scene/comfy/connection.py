"""Admin-configured LAN endpoint. Connecting does not enable any workflows."""

import json
from ipaddress import IPv4Address, IPv4Network
from urllib.parse import urlsplit

import httpx

SETTING = "comfy_lan_url"
LAN = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def address(raw):
    message = "Enter the GPU PC's private IPv4 URL, for example http://192.168.1.50:8188."
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(message)
    try:
        url = urlsplit(raw.strip())
        ip = IPv4Address(url.hostname or "")
        port = url.port
    except ValueError:
        raise ValueError(message) from None
    if (url.scheme not in ("http", "https") or url.username is not None or url.query or url.fragment
            or url.path not in ("", "/") or not any(ip in network for network in LAN)
            or url.netloc.endswith(":") or port == 0):
        raise ValueError(message)
    return f"{url.scheme}://{ip}" + (f":{port}" if port else "")


async def _read(client, path):
    async with client.stream("GET", path) as response:
        response.raise_for_status()
        data = bytearray()
        async for chunk in response.aiter_bytes():
            if len(data) + len(chunk) > 512_000:
                raise ValueError("Unexpected ComfyUI response.")
            data.extend(chunk)
        return json.loads(data)


async def check(url):
    base = address(url)
    async with httpx.AsyncClient(base_url=base, timeout=4, follow_redirects=False, trust_env=False) as client:
        stats = await _read(client, "/system_stats")
        if not isinstance(stats, dict) or not isinstance(stats.get("system"), dict) or not isinstance(stats.get("devices"), list):
            raise ValueError("Expected ComfyUI system information.")
        queue = await _read(client, "/prompt")
        info = queue.get("exec_info") if isinstance(queue, dict) else None
        if not isinstance(info, dict) or type(info.get("queue_remaining")) is not int:
            raise ValueError("Expected a ComfyUI queue.")
        device = next((d.get("name") for d in stats["devices"] if isinstance(d, dict) and d.get("name")), "Unknown device")
        return {"version": str(stats["system"].get("comfyui_version") or "unknown")[:48],
                "device": str(device)[:150], "remaining": info["queue_remaining"]}
