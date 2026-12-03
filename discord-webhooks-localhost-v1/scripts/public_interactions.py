"""Expose only Discord interactions through an ephemeral Cloudflare tunnel."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time

import httpx

ORIGIN = "http://127.0.0.1:8000"
INTERACTIONS = "/discord/interactions"
DISCORD_APPLICATION = "https://discord.com/api/v10/applications/@me"
MAX_BODY = 65536
MAX_LOG = 256 * 1024
STARTUP_TIMEOUT = 90
POLL_INTERVAL = 0.25
PUBLIC_URL = re.compile(r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.trycloudflare\.com")


class TunnelError(Exception):
    """An error safe to display without credentials or subprocess output."""


def _resolve_tunnel_host(client: httpx.Client, hostname: str) -> str | None:
    try:
        response = client.get("https://cloudflare-dns.com/dns-query", params={"name": hostname, "type": "A"},
                              headers={"Accept": "application/dns-json"}, follow_redirects=False, timeout=2.5)
        if response.status_code != 200 or len(response.content) > MAX_BODY:
            return None
        data = response.json()
        if (not isinstance(data, dict) or type(data.get("Status")) is not int or data["Status"] != 0
                or not isinstance(data.get("Answer"), list)):
            return None
        for answer in data["Answer"]:
            if (not isinstance(answer, dict) or type(answer.get("type")) is not int or answer["type"] != 1
                    or answer.get("name") not in (hostname, hostname + ".")
                    or not isinstance(answer.get("data"), str)):
                continue
            try:
                address = IPv4Address(answer["data"])
            except ValueError:
                continue
            if address.is_global and not address.is_multicast and not address.is_reserved:
                return str(address)
    except (httpx.HTTPError, ValueError):
        pass
    return None


class _Relay(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # Request data and signatures must never reach the terminal.
        pass


class _Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(2.5)

    def log_message(self, format, *args):
        pass

    def _reply(self, status, body=b"", content_type="text/plain"):
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._reply(200, self.server.nonce)
        else:
            self._reply(404)

    def do_POST(self):
        if self.path != INTERACTIONS:
            self._reply(404)
            return
        lengths = self.headers.get_all("Content-Length", [])
        if (self.headers.get_all("Transfer-Encoding") or len(lengths) != 1
                or not re.fullmatch(r"[0-9]{1,10}", lengths[0])):
            self._reply(400)
            return
        length = int(lengths[0])
        if length > MAX_BODY:
            self._reply(413)
            return
        headers = {}
        for name in ("Content-Type", "X-Signature-Ed25519", "X-Signature-Timestamp"):
            values = self.headers.get_all(name, [])
            if len(values) > 1:
                self._reply(400)
                return
            if values:
                headers[name] = values[0]
        try:
            body = self.rfile.read(length)
            if len(body) != length:
                self._reply(400)
                return
            with self.server.client.stream("POST", ORIGIN + INTERACTIONS, content=body,
                                           headers=headers, follow_redirects=False, timeout=2.5) as response:
                result = bytearray()
                for chunk in response.iter_bytes():
                    result.extend(chunk)
                    if len(result) > MAX_BODY:
                        self._reply(502)
                        return
                self._reply(response.status_code, bytes(result), response.headers.get("Content-Type", "application/json"))
        except (httpx.HTTPError, OSError):
            self._reply(502)

    def _deny(self):
        self._reply(404)

    do_HEAD = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_CONNECT = do_TRACE = _deny


class PublicInteractions:
    def __init__(self, root: Path, binary: Path):
        self.root = root
        self.binary = binary
        self._process = None
        self._server = None
        self._thread = None
        self._log = None
        self._temporary = None

    def start(self, client: httpx.Client) -> str:
        if self._process is not None:
            raise TunnelError("HTTPS tunnel đã được khởi động.")
        try:
            directory = self.root / ".local"
            if directory.resolve() != directory.absolute():
                raise TunnelError("Thư mục .local không được là symlink hoặc junction.")
            directory.mkdir(exist_ok=True)
            self._temporary = tempfile.TemporaryDirectory(prefix="interactions-", dir=directory)
            isolated = Path(self._temporary.name)
            config = isolated / "empty.yml"
            config.write_text("{}", encoding="utf-8")
            self._log = (isolated / "cloudflared.log").open("w+b", buffering=0)
            self._server = _Relay(("127.0.0.1", 0), _Handler)
            self._server.nonce = secrets.token_hex(32).encode("ascii")
            self._server.client = httpx.Client(trust_env=False, follow_redirects=False, timeout=2.5)
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
            self._thread.start()
            relay = "http://127.0.0.1:" + str(self._server.server_port)
            allowed = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE",
                       "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"}
            env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
            env.update(HOME=str(isolated), USERPROFILE=str(isolated), APPDATA=str(isolated),
                       LOCALAPPDATA=str(isolated), TEMP=str(isolated), TMP=str(isolated))
            self._process = subprocess.Popen(
                [str(self.binary), "--no-autoupdate", "tunnel", "--config", str(config),
                 "--url", relay, "--protocol", "http2"],
                cwd=isolated, env=env, stdin=subprocess.DEVNULL, stdout=self._log,
                stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            deadline = time.monotonic() + STARTUP_TIMEOUT
            addresses = {}
            failure = "chưa nhận được địa chỉ HTTPS tunnel từ cloudflared"
            while time.monotonic() < deadline:
                # Use a separate handle so reading cannot move the child's output offset.
                with (isolated / "cloudflared.log").open("rb") as reader:
                    output = reader.read(MAX_LOG).decode("utf-8", errors="replace")
                if (self._process.poll() is not None and "quick tunnel" in output.lower()
                        and "status 429" in output):
                    raise TunnelError("Cloudflare đang giới hạn tạo HTTPS tunnel; chờ một lúc rồi chạy lại launcher.")
                self.check()
                for token in re.findall(r"https://[^\s|<>\"']+", output):
                    if not PUBLIC_URL.fullmatch(token):
                        continue
                    url = httpx.URL(token + "/health")
                    hostname = url.host
                    try:
                        # Keep certificate verification on the tunnel hostname when bypassing local DNS.
                        response = client.get(url.copy_with(host=addresses.get(hostname, hostname)),
                                              headers={"Host": hostname}, extensions={"sni_hostname": hostname},
                                              follow_redirects=False, timeout=2.5)
                        if response.status_code == 200 and response.content == self._server.nonce:
                            self.check()
                            return token
                        failure = ("mã xác minh của HTTPS tunnel không khớp" if response.status_code == 200
                                   else "HTTPS tunnel trả về HTTP " + str(response.status_code))
                    except httpx.ConnectError as error:
                        cause = error
                        while cause is not None and not isinstance(cause, socket.gaierror):
                            cause = cause.__cause__ or cause.__context__
                        failure = "không kết nối HTTP được tới HTTPS tunnel"
                        if cause is not None and hostname not in addresses:
                            failure = "DNS không phân giải được địa chỉ HTTPS tunnel"
                            address = _resolve_tunnel_host(client, hostname)
                            if address is not None:
                                addresses[hostname] = address
                    except httpx.HTTPError:
                        failure = "không kết nối HTTP được tới HTTPS tunnel"
                time.sleep(POLL_INTERVAL)
            raise TunnelError("Không xác minh được HTTPS tunnel trong 90 giây: " + failure + "; kiểm tra mạng rồi thử lại.")
        except BaseException as error:
            self.close()
            if isinstance(error, (KeyboardInterrupt, SystemExit, TunnelError)):
                raise
            raise TunnelError("Không khởi động được HTTPS tunnel; kiểm tra bản cloudflared và mạng.") from None

    def check(self) -> None:
        if self._process is None or self._process.poll() is not None:
            raise TunnelError("HTTPS tunnel đã dừng; chạy lại launcher để tạo địa chỉ mới.")
        if self._log is not None and os.fstat(self._log.fileno()).st_size > MAX_LOG:
            raise TunnelError("Log HTTPS tunnel vượt giới hạn; hãy thử lại.")

    def close(self) -> None:
        failed = False
        process, self._process = self._process, None
        if process is not None:
            try:
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=5)
            except (subprocess.TimeoutExpired, OSError):
                try:
                    process.kill()
                    process.wait(timeout=5)
                except (subprocess.TimeoutExpired, OSError):
                    failed = True
        server, self._server = self._server, None
        if server is not None:
            try:
                if self._thread is not None and self._thread.is_alive():
                    server.shutdown()
                server.server_close()
            except OSError:
                failed = True
            relay_client = getattr(server, "client", None)
            if relay_client is not None:
                try:
                    relay_client.close()
                except (httpx.HTTPError, OSError):
                    failed = True
        if self._thread is not None:
            if self._thread.ident is not None:
                self._thread.join(timeout=3)
            self._thread = None
        if self._log is not None:
            try:
                self._log.close()
            except OSError:
                failed = True
            self._log = None
        if self._temporary is not None:
            try:
                self._temporary.cleanup()
            except OSError:
                failed = True
            self._temporary = None
        if failed:
            raise TunnelError("Không dọn được toàn bộ tài nguyên HTTPS tunnel; kiểm tra tiến trình cloudflared của lần chạy này.")


def register_endpoint(config: dict, base_url: str, client: httpx.Client) -> None:
    if not PUBLIC_URL.fullmatch(base_url):
        raise TunnelError("Địa chỉ HTTPS tunnel không hợp lệ.")
    token, application_id = config.get("DISCORD_BOT_TOKEN"), config.get("DISCORD_APPLICATION_ID")
    if (not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,256}", token)
            or not isinstance(application_id, str) or not re.fullmatch(r"[0-9]{1,24}", application_id)):
        raise TunnelError("Thiếu cấu hình bot hoặc application ID đã xác minh.")
    endpoint = base_url + INTERACTIONS
    headers = {"Authorization": "Bot " + token}
    try:
        for method in ("PATCH", "GET"):
            response = client.request(method, DISCORD_APPLICATION, headers=headers,
                                      json={"interactions_endpoint_url": endpoint} if method == "PATCH" else None,
                                      follow_redirects=False, timeout=10)
            if response.status_code != 200 or len(response.content) > 1024 * 1024:
                raise ValueError
            data = response.json()
            if (not isinstance(data, dict) or data.get("id") != application_id
                    or data.get("interactions_endpoint_url") != endpoint):
                raise ValueError
    except (httpx.HTTPError, ValueError):
        raise TunnelError("Không đăng ký/xác minh được Interactions Endpoint URL trên Discord; kiểm tra bot và HTTPS tunnel.") from None
