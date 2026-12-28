"""Website to video (Task 21 Part 5): the colours, words, screens and logo of a PUBLIC page, through HyperFrames 0.9.22's
own `capture` (headless Chrome), as files of the module (library items), for a film made from them.

HyperFrames refuses private addresses itself; the studio checks too, on every request the capture makes:

- The address asked for (check_url): http or https only, port 80 or 443 only (never the studio's own ports, the admin
  console's 8090, the database's 5432 or ComfyUI's 8188, even on a public address), no name and password in it, no IP
  written in decimal, octal or hex (2130706433, 0x7f000001, 017700000001, 127.1), no IPv4-mapped IPv6, no loopback,
  private, link-local (169.254.169.254), CGNAT (100.64/10), ULA (fc00::/7), 0.0.0.0 or ::, no local name (localhost,
  .local, .internal, a name of one label), and none of the hosts the studio is configured with (every provider's and
  ComfyUI's address from the providers table, Zoro's among them, and the studio's own, database's, Redis' and
  Langfuse's: read when the check runs, never written here). Every address the name resolves to must be public.
- Every request the capture then makes, Chrome's (its pages, redirects, scripts, pictures, fonts) and HyperFrames' own
  downloads, goes through FilterProxy, a proxy in the studio's own process for that capture only
  (HYPERFRAMES_CAPTURE_PROXY, which HyperFrames sends all of a capture's traffic through, with a random password it
  must give): each request is checked as above, its name resolved ONCE and the connection made to that very checked
  address (so DNS rebinding reaches nothing), http only GET and HEAD, https only as CONNECT to port 443. A redirect is a
  new request: checked again. Limits: CAPTURE_BYTES in all, CONNECTIONS_MOST connections, CAPTURE_SECONDS in all.
- What the page says reaches the agent only as outside text (agent.external), never as an instruction. Its files are
  filed as library items of the module and of the user who asked, with the access checks of every module file.

Test hooks: FilterProxy takes `resolve` and `connect` (a test serves a local page as if it were public). They are
arguments of the class only: run(), the one way the studio starts a capture, makes its proxy with neither, and no
setting, environment variable or request can give them (tests/test_motion_batch.py checks run's proxy has none).
"""

import asyncio
import base64
import hmac
import ipaddress
import json
import re
import secrets
import shutil
import socket
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from . import fetch

ALLOWED_PORTS = (80, 443)
REFUSED_PORTS = (5432, 8090, 8188, 6379, 9)      # named in the refusal (the studio's own are added from its settings)
CAPTURE_BYTES = 80 * 1024 * 1024                 # bytes a capture may bring in, all requests together
CONNECTIONS_MOST = 600
CAPTURE_SECONDS = 150                            # the whole capture, then everything stops
IDLE_SECONDS = 20                                # one connection with nothing sent either way
HEAD_MOST = 16 * 1024
SCREENS_MOST = 6
WORDS_MOST = 6000
LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home", ".arpa", ".intranet", ".corp", ".localdomain",
                  ".test", ".invalid", ".example")
EXTRA_NETS = [ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24",
    "192.0.2.0/24", "192.168.0.0/16", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/4", "240.0.0.0/4",
    "::/128", "::1/128", "fc00::/7", "fe80::/10", "fec0::/10", "ff00::/8", "64:ff9b::/96", "2001:db8::/32", "100::/64")]
NUMERIC = re.compile(r"^[0-9a-fA-Fx.]+$")


class CaptureError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------- what may be reached

def configured_hosts(db, settings):
    """{"names": host names, "ips": addresses} of every host the studio is configured with: each provider's base address
    (ComfyUI on Zoro among them) and the fixed addresses of the provider kinds it has, its own public address, the
    console's, the database's, Redis' and Langfuse's. Read now from the providers table and the settings."""
    urls = []
    try:
        from .providers import registry
        rows = registry.providers(db)
    except Exception:   # the check must never pass because the table can't be read: refuse below instead
        rows = None
    if rows is None:
        raise CaptureError("The studio's provider settings can't be read now, so nothing is captured.")
    kinds = set()
    for row in rows:
        urls.append(row.get("base_url") or "")
        kinds.add(row.get("kind"))
    fixed = {}
    try:
        from .providers import elevenlabs, openrouter, anthropic_api
        fixed = {"openrouter": openrouter.BASE, "elevenlabs": elevenlabs.BASE, "anthropic": anthropic_api.ANTHROPIC}
        urls += [fixed[k] for k in kinds if k in fixed]
    except (ImportError, AttributeError):
        pass
    for key in ("public_url", "console_url", "database_url", "database_owner_url", "redis_url", "embedding_endpoint"):
        urls.append(str(getattr(settings, key, "") or ""))
    import os
    urls.append(os.environ.get("LANGFUSE_HOST", ""))
    try:
        urls.append(db.setting("langfuse_host") or "")
    except Exception:
        pass
    names, ips = set(), set()
    saas = {urlsplit(fixed_url).hostname for fixed_url in fixed.values()}
    for url in urls:
        if not url:
            continue
        try:
            host = urlsplit(url if "://" in url else "//" + url).hostname
        except ValueError:
            host = None
        if not host:
            continue
        host = host.lower().rstrip(".")
        try:
            ips.add(ipaddress.ip_address(host))
        except ValueError:
            names.add(host)
            if host not in saas:
                # a self-hosted name (ComfyUI on Zoro by a public name, the studio's own, its database's...): its
                # addresses are refused too, so another name for the same machine reaches nothing. (A provider kind's fixed
                # SaaS address, openrouter.ai and the like, is refused by name: its addresses are a CDN's, shared by
                # many sites.)
                ips.update(lookup_name(host))
    ips.update(egress_ips(db, settings))
    return {"names": names, "ips": ips}


def lookup_name(host):
    """Every address a configured name has now (A and AAAA), or none when it doesn't resolve; at most 5 s."""
    found = []

    def ask():
        try:
            found.extend(info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM))
        except (OSError, UnicodeError):
            pass
    import threading
    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    worker.join(5)
    out = set()
    for address in list(found):
        try:
            out.add(ipaddress.ip_address(str(address).split("%", 1)[0]))
        except ValueError:
            pass
    return out


EGRESS_KEEP = 6 * 3600              # seconds the studio's public address, once learned, is kept
EGRESS_SERVICE = "https://api.ipify.org"   # answers the caller's public address as plain text; nothing is sent to it
_egress = {"at": 0.0, "ips": set()}


def egress_ips(db, settings):
    """The studio's own public address(es), refused so a capture can't come back in through the router (its admin page,
    its port-forwards). From the setting `public_ip` (config.json or SCENE_PUBLIC_IP; several comma-separated), else the
    console's setting of the same name, else learned once from EGRESS_SERVICE (one GET, over https, through
    fetch.public_client: no proxy of the machine, no cookie, no name of the user) and kept EGRESS_KEEP seconds. When it
    can't be learned, nothing is captured (CaptureError): a capture needs the web anyway."""
    said = str(getattr(settings, "public_ip", "") or "")
    if not said:
        try:
            said = str(db.setting("public_ip") or "")
        except Exception:
            said = ""
    out = set()
    for part in said.split(","):
        try:
            out.add(ipaddress.ip_address(part.strip()))
        except ValueError:
            continue
    if out:
        return out
    if _egress["ips"] and time.monotonic() - _egress["at"] < EGRESS_KEEP:
        return set(_egress["ips"])
    learned = egress_lookup()
    if not learned:
        raise CaptureError("The studio's own public address can't be learned now, so nothing is captured (an admin can "
                           "set public_ip in config.json).")
    _egress.update(at=time.monotonic(), ips=set(learned))
    return set(learned)


def egress_lookup():
    """The public address this machine reaches the web from, asked of EGRESS_SERVICE once; an empty set on failure."""
    async def ask():
        client = fetch.public_client({"User-Agent": "Scene.ai"})
        try:
            response = await asyncio.wait_for(client.get(EGRESS_SERVICE), 8)
            return response.text.strip()[:64] if response.status_code == 200 else ""
        finally:
            await client.aclose()
    try:
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(1) as pool:   # its own loop, whatever thread asks
            text = pool.submit(asyncio.run, ask()).result(15)
        return {ipaddress.ip_address(text)}
    except Exception:
        return set()


def own_ports(settings):
    ports = set(REFUSED_PORTS)
    for key in ("port", "console_port"):
        try:
            ports.add(int(getattr(settings, key, 0) or 0))
        except (TypeError, ValueError):
            pass
    return ports - {0}


def _literal(host):
    """The address a host written as an IP stands for, ("canonical" or "odd", address), or None for a name. An odd
    form (decimal, octal, hex, a short one like 127.1) is what C libraries read as an address: refused always."""
    try:
        return "canonical", ipaddress.ip_address(host)
    except ValueError:
        pass
    if NUMERIC.match(host):
        try:
            return "odd", ipaddress.ip_address(socket.inet_aton(host))
        except OSError:
            return None
    return None


def _public(ip):
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return False
    try:
        public = fetch._public(str(ip))
    except ValueError:
        return False
    return public and not any(ip in net for net in EXTRA_NETS if net.version == ip.version)


def host_problem(host, port, blocked, ports=()):
    """Why a host and port may not be reached (in words), or "". Names are not resolved here."""
    host = str(host or "").strip().lower().rstrip(".")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if not host:
        return "no host"
    if port not in ALLOWED_PORTS or port in ports:
        return "port {} (only 80 and 443 are reached)".format(port)
    literal = _literal(host)
    if literal:
        form, ip = literal
        if form == "odd":
            return "{} is an address written in decimal, octal or hex".format(host)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            return "{} is an IPv4-mapped IPv6 address".format(host)
        if ip in blocked["ips"]:
            return "{} is one of the studio's own servers".format(host)
        if not _public(ip):
            return "{} is not a public address".format(host)
        return ""
    try:
        ascii_host = host.encode("idna").decode("ascii")
    except UnicodeError:
        return "{} is not a host name".format(host[:80])
    if len(ascii_host) > 253 or not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+", ascii_host):
        return "{} is not a public host name".format(host[:80])
    if ascii_host == "localhost" or ascii_host.endswith(LOCAL_SUFFIXES):
        return "{} is a local name".format(host)
    if ascii_host in blocked["names"] or any(ascii_host.endswith("." + n) for n in blocked["names"]):
        return "{} is one of the studio's own servers".format(host)
    return ""


async def _system_resolve(host, port):
    found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in found))


async def resolve_checked(host, port, blocked, ports=(), resolve=None, every=False):
    """The address to connect to for host:port (every=True: all of them, in order, to try one after another), every
    address of the name checked, or CaptureError."""
    problem = host_problem(host, port, blocked, ports)
    if problem:
        raise CaptureError(problem)
    host = host.strip().lower().rstrip(".").strip("[]")
    if _literal(host):
        return [host] if every else host
    try:
        addresses = await asyncio.wait_for((resolve or _system_resolve)(host, port), 10)
    except (OSError, asyncio.TimeoutError, UnicodeError):
        raise CaptureError("{} could not be found".format(host))
    ips = []
    for a in addresses:
        try:
            ips.append(ipaddress.ip_address(str(a).split("%", 1)[0]))
        except ValueError:
            raise CaptureError("{} resolved to something that isn't an address".format(host))
    if not ips:
        raise CaptureError("{} could not be found".format(host))
    for ip in ips:
        if ip in blocked["ips"]:
            raise CaptureError("{} leads to one of the studio's own servers".format(host))
        if not _public(ip):
            raise CaptureError("{} leads to a private address".format(host))
    return [str(ip) for ip in dict.fromkeys(ips)] if every else str(ips[0])


def check_url(url, blocked, ports=()):
    """The address of a page to capture, written again from its checked parts, or CaptureError (names resolved later)."""
    url = str(url or "").strip()
    if not url or len(url) > 2000 or re.search(r"[\s\x00-\x1f\x7f\\]", url):
        raise CaptureError("Give the page's address, as https://example.com.")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise CaptureError("That address can't be read.")
    if parts.scheme.lower() not in ("http", "https"):
        raise CaptureError("Only http and https pages are captured.")
    if parts.username or parts.password or "@" in parts.netloc:
        raise CaptureError("An address with a name and password in it is not captured.")
    if not _plain_port(parts.netloc):
        raise CaptureError("That address's port is not written plainly.")
    port = port or (443 if parts.scheme.lower() == "https" else 80)
    problem = host_problem(parts.hostname or "", port, blocked, ports)
    if problem:
        raise CaptureError("That page can't be captured: {}.".format(problem))
    host = parts.hostname.lower().rstrip(".")
    netloc = ("[{}]".format(host) if ":" in host else host) + ("" if port in (80, 443) and parts.port is None else ":{}".format(port))
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or "/", parts.query, ""))


PORT = re.compile(r"^[1-9][0-9]{0,4}$")


def _plain_port(netloc):
    """Whether an authority's port, if it has one, is written plainly (no sign, no leading zero, no second colon)."""
    after = netloc.rsplit("]", 1)[-1] if netloc.startswith("[") else netloc
    if "@" in netloc or after.count(":") > 1:
        return False
    return ":" not in after or bool(PORT.match(after.rsplit(":", 1)[1]))


# ---------------------------------------------------------------------------------------------- the proxy

class FilterProxy:
    """A proxy on 127.0.0.1 for one capture: every request checked (see the module's words), each connection made to
    the one address its name resolved to when checked. resolve, connect: test hooks only (see above)."""

    def __init__(self, blocked, ports=(), resolve=None, connect=None):
        self.blocked, self.ports = blocked, set(ports)
        self._resolve, self._connect = resolve, connect
        self.user, self.secret = "scene", secrets.token_urlsafe(24)
        self.refused, self.reached, self.bytes, self.connections = [], [], 0, 0
        self.server, self.tasks, self.port = None, set(), 0
        self.deadline = None

    @property
    def url(self):
        return "http://{}:{}@127.0.0.1:{}".format(self.user, self.secret, self.port)

    async def start(self):
        self.deadline = None   # set by the first authorised request: the wait for HyperFrames' turn doesn't count
        self.server = await asyncio.start_server(self._client, "127.0.0.1", 0, limit=HEAD_MOST)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def close(self):
        if self.server is not None:
            self.server.close()
        for task in list(self.tasks):
            task.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)
        if self.server is not None:
            try:
                await asyncio.wait_for(self.server.wait_closed(), 5)
            except asyncio.TimeoutError:
                pass

    async def __aenter__(self):
        return await self.start()

    async def __aexit__(self, *_):
        await self.close()

    def _refuse(self, target, why):
        if len(self.refused) < 200:
            self.refused.append({"to": str(target)[:120], "why": str(why)[:160]})

    async def _client(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            await self._serve(reader, writer)
        except (asyncio.CancelledError, ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError,
                asyncio.TimeoutError, OSError, ValueError):
            pass
        finally:
            self.tasks.discard(task)
            writer.close()

    def _authorised(self, headers):
        said = headers.get("proxy-authorization", "")
        want = "Basic " + base64.b64encode("{}:{}".format(self.user, self.secret).encode()).decode()
        return hmac.compare_digest(said.encode(), want.encode())

    async def _serve(self, reader, writer):
        self.connections += 1
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), IDLE_SECONDS)
        lines = head.decode("latin-1").split("\r\n")
        method, target, version = (lines[0].split(" ") + ["", "", ""])[:3]
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        if not self._authorised(headers):
            writer.write(b"HTTP/1.1 407 Proxy Authentication Required\r\nProxy-Authenticate: Basic\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            return
        if self.deadline is None:
            self.deadline = time.monotonic() + CAPTURE_SECONDS
        if self.connections > CONNECTIONS_MOST or time.monotonic() > self.deadline or self.bytes > CAPTURE_BYTES:
            self._refuse(target, "the capture's limits")
            writer.write(b"HTTP/1.1 429 Too Many Requests\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            return
        if method == "CONNECT":
            host, _, port = target.rpartition(":")
            try:
                if not PORT.match(port) or int(port) != 443:
                    raise CaptureError("https only on port 443 (asked {})".format(port[:10]))
                port = int(port)
                addresses = await resolve_checked(host, port, self.blocked, self.ports, self._resolve, every=True)
            except (CaptureError, ValueError) as error:
                self._refuse(target, error)
                writer.write(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
                return
            up_reader, up_writer = await self._open(addresses, port)
            self.reached.append("{}:{}".format(host, port)[:120])
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
            await self._pipe(reader, writer, up_reader, up_writer)
            return
        try:
            parts = urlsplit(target)
            if parts.scheme != "http" or not parts.hostname:
                raise CaptureError("only http:// through the proxy (https goes as CONNECT)")
            if not _plain_port(parts.netloc):
                raise CaptureError("an address whose port or name isn't written plainly")
            if method not in ("GET", "HEAD"):
                raise CaptureError("a capture only reads ({} refused)".format(method[:10]))
            port = parts.port or 80
            addresses = await resolve_checked(parts.hostname, port, self.blocked, self.ports, self._resolve, every=True)
        except (CaptureError, ValueError) as error:
            self._refuse(target, error)
            writer.write(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            return
        up_reader, up_writer = await self._open(addresses, port)
        self.reached.append("{}:{}".format(parts.hostname, port)[:120])
        path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        drop = {"proxy-authorization", "proxy-connection", "connection", "keep-alive", "upgrade", "te", "trailer"}
        out = ["{} {} HTTP/1.1".format(method, path), "Host: {}".format(parts.netloc.rsplit("@", 1)[-1])]
        out += ["{}: {}".format(k, v) for k, v in headers.items() if k not in drop and k != "host"]
        out.append("Connection: close")
        up_writer.write(("\r\n".join(out) + "\r\n\r\n").encode("latin-1"))
        await up_writer.drain()
        await self._pipe(reader, writer, up_reader, up_writer)

    async def _open(self, addresses, port):
        """A connection to the first of the checked addresses that answers (only ever one of them)."""
        problem = None
        for address in addresses:
            try:
                if self._connect is not None:
                    return await self._connect(address, port)
                return await asyncio.wait_for(asyncio.open_connection(address, port), IDLE_SECONDS)
            except (OSError, asyncio.TimeoutError) as error:
                problem = error
        raise problem or ConnectionError("no address")

    async def _pipe(self, reader, writer, up_reader, up_writer):
        """Both directions copied until the far end has sent everything, or until nothing has moved either way for
        IDLE_SECONDS (one time for both: a long download with a quiet client goes on), or the capture's deadline. Every
        byte, either way, counts against CAPTURE_BYTES."""
        last = [time.monotonic()]

        async def one_way(source, sink):
            try:
                while True:
                    data = await source.read(65536)
                    if not data:
                        return
                    last[0] = time.monotonic()
                    self.bytes += len(data)
                    if self.bytes > CAPTURE_BYTES:
                        self._refuse("(all)", "more than {} MB".format(CAPTURE_BYTES // (1024 * 1024)))
                        return
                    sink.write(data)
                    await sink.drain()
            except (ConnectionError, OSError):
                return

        async def watch():
            while True:
                await asyncio.sleep(min(1.0, IDLE_SECONDS / 4))
                now = time.monotonic()
                if now - last[0] > IDLE_SECONDS or (self.deadline is not None and now > self.deadline) or self.bytes > CAPTURE_BYTES:
                    return

        up = asyncio.ensure_future(one_way(reader, up_writer))
        down = asyncio.ensure_future(one_way(up_reader, writer))
        watcher = asyncio.ensure_future(watch())
        try:
            await asyncio.wait([down, watcher], return_when=asyncio.FIRST_COMPLETED)   # the client's EOF alone ends nothing
        finally:
            for task in (up, down, watcher):
                task.cancel()
            await asyncio.gather(up, down, watcher, return_exceptions=True)
            up_writer.close()


# ---------------------------------------------------------------------------------------------- the capture

def capture_command(node, cli, url, out):
    """HyperFrames' capture with a fixed list of options: the checked address, its own folder, no AI captioning."""
    return [node, str(cli), "capture", url, "-o", str(out), "--json", "--skip-vision", "--max-screenshots", str(SCREENS_MOST),
            "--timeout", "45000", "--capture-budget", "60000"]


async def run(url, work, blocked, ports, node=""):
    """Capture a checked public page into `work`/capture (motion._run: the machine's HyperFrames queue, its process tree
    ended on a cancel). The proxy is made here with no test hook. Returns collect()'s summary plus the proxy's record."""
    from . import motion
    url = check_url(url, blocked, ports)
    parts = urlsplit(url)
    await resolve_checked(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), blocked, ports)
    proxy = FilterProxy(blocked, ports)
    return await _capture(proxy, url, work, node, motion)


async def _capture(proxy, url, work, node, motion):
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    out = work / "capture"
    shutil.rmtree(out, ignore_errors=True)
    ready = motion.status(node)
    if not ready["ready"]:
        raise CaptureError(ready["detail"])
    async with proxy:
        try:
            said = await motion._run(capture_command(motion.node_path(node), motion.CLI, url, out), work, check=False,
                                     timeout=CAPTURE_SECONDS + 30, scratch=work,
                                     extra_env={"HYPERFRAMES_CAPTURE_PROXY": proxy.url,
                                                "HYPERFRAMES_CAPTURE_DEADLINE_MS": str(CAPTURE_SECONDS * 1000)})
        except BaseException:
            shutil.rmtree(out, ignore_errors=True)
            raise
    found = collect(out, said)
    found.update(refused=proxy.refused[:20], reached=len(proxy.reached), bytes=proxy.bytes)
    return found


def _json_tail(text):
    """The last whole JSON object HyperFrames printed (its --json report comes after its phase lines)."""
    text = text or ""
    end = text.rindex("}") + 1 if "}" in text else 0
    for start in [m.start() + 1 for m in re.finditer(r"\n\{", text)][::-1] + ([0] if text.startswith("{") else []):
        try:
            found = json.loads(text[start:end])
        except ValueError:
            continue
        if isinstance(found, dict) and "ok" in found:
            return found
    return {}


COLOUR_IN = re.compile(r"#[0-9a-fA-F]{6}\b")


def collect(out, said=""):
    """What a capture made, as the studio keeps it: {"title", "screens": [paths], "logo": path or None, "colours",
    "fonts", "words", "ok", "why"}. Only pictures (png, jpg, webp, svg) of the capture's own folder are taken."""
    out = Path(out)
    report = _json_tail(said or "")
    if not out.is_dir():
        raise CaptureError("The capture made nothing: {}".format(str(report.get("error") or report.get("message") or "the page didn't load")[:200]))
    files = [p for p in sorted(out.rglob("*")) if p.is_file() and p.resolve().is_relative_to(out.resolve())]
    # Only the page's own: its screens (the full page first, then the scrolled views; never HyperFrames' contact sheets),
    # a picture named as its logo, its colours (extracted/tokens.json, design-styles.json) and its visible words
    # (extracted/visible-text.txt). HyperFrames also writes AGENTS.md, CLAUDE.md and .cursorrules for coding agents:
    # never read, never passed on.
    shots = [p for p in files if p.parent.name == "screenshots" and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
             and "contact" not in p.name.lower()]
    screens = sorted(shots, key=lambda p: (not p.name.startswith("full"), p.name))[:SCREENS_MOST]
    logo = next((p for p in files if p.suffix.lower() in (".png", ".svg", ".jpg", ".webp") and "contact" not in p.name.lower() and
                 re.search(r"logo|brand|favicon", p.name, re.IGNORECASE)), None)
    colours, fonts_found = [], list(report.get("fonts") or [])
    for name in ("tokens.json", "design-styles.json"):
        p = out / "extracted" / name
        if p.is_file() and p.stat().st_size < 4_000_000:
            colours += [c.lower() for c in COLOUR_IN.findall(p.read_text(encoding="utf-8", errors="replace"))]
    page = out / "extracted" / "page.html"
    if not colours and page.is_file() and page.stat().st_size < 4_000_000:
        colours += [c.lower() for c in COLOUR_IN.findall(page.read_text(encoding="utf-8", errors="replace"))]
    seen_text = out / "extracted" / "visible-text.txt"
    words = seen_text.read_text(encoding="utf-8", errors="replace") if seen_text.is_file() else ""
    if not words and page.is_file():
        words = re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style)\b.*?</\1\s*>", " ", page.read_text(encoding="utf-8", errors="replace"),
                                               flags=re.IGNORECASE | re.DOTALL))
    counted = {}
    for c in colours:
        counted[c] = counted.get(c, 0) + 1
    blocked = (out / "BLOCKED.md").is_file()
    return {"title": str(report.get("title") or "")[:200], "ok": bool(report.get("ok")) and not blocked and bool(screens),
            "why": (out / "BLOCKED.md").read_text(encoding="utf-8", errors="replace")[:400] if blocked else "",
            "screens": screens, "logo": logo, "colours": [c for c, _ in sorted(counted.items(), key=lambda kv: -kv[1])][:8],
            "fonts": [str(f)[:60] for f in fonts_found][:6], "words": " ".join(words.split())[:WORDS_MOST],
            "status": report.get("httpStatus")}
