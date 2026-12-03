"""Run the existing web app with an isolated, persistent localhost PostgreSQL."""
import argparse
from contextlib import contextmanager
import ctypes
import errno
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import webbrowser

from dotenv import dotenv_values
import httpx

from scripts.provision_local import CHANNEL_KEYS, ProvisionError, ensure_channels
from scripts.public_interactions import PublicInteractions, TunnelError, register_endpoint

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "http://localhost:8000"
CALLBACK = BASE_URL + "/auth/discord/callback"
REQUIRED = ("WEBHOOK_URL", "BOT_TOKEN", "GUILD_ID", "OPERATOR_ROLE_IDS")
OPTIONAL = ("APPLICATION_ID", "PUBLIC_KEY", "LEAVE_CHANNEL_ID", "SHIFT_INVITATION_CHANNEL_ID") + CHANNEL_KEYS
ID = re.compile(r"[0-9]{1,24}")


class LaunchError(Exception):
    """An error safe to display without credentials or subprocess output."""


def postgres_path(path):
    value = str(path)
    if os.name != "nt" or value.isascii():
        return value
    ancestor, missing = path, []
    while not ancestor.exists() and ancestor != ancestor.parent:
        missing.insert(0, ancestor.name)
        ancestor = ancestor.parent
    short_path = ctypes.windll.kernel32.GetShortPathNameW
    short_path.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
    short_path.restype = ctypes.c_uint32
    size = short_path(str(ancestor), None, 0)
    buffer = ctypes.create_unicode_buffer(size or 1)
    if not size or not short_path(str(ancestor), buffer, size):
        raise LaunchError("Hãy giải nén gói demo vào thư mục chỉ có ký tự ASCII (không dấu).")
    value = str(Path(buffer.value).joinpath(*missing))
    if not value.isascii():
        raise LaunchError("Hãy giải nén gói demo vào thư mục chỉ có ký tự ASCII (không dấu).")
    return value


def read_config(root):
    raw = dotenv_values(root / ".env", interpolate=False, encoding="utf-8-sig")
    config = {"DISCORD_" + name: (raw.get("DISCORD_" + name) or "").strip() for name in REQUIRED + OPTIONAL}
    missing = ["DISCORD_" + name for name in REQUIRED if not config["DISCORD_" + name]]
    if missing:
        raise LaunchError("Thiếu cấu hình .env: " + ", ".join(missing))
    if raw.get("PUBLIC_BASE_URL") not in (None, "", BASE_URL):
        raise LaunchError("PUBLIC_BASE_URL phải là địa chỉ localhost được hướng dẫn.")
    for name in ("DATABASE_URL", "DATABASE_URL_UNPOOLED"):
        if raw.get(name):
            raise LaunchError("Bỏ " + name + " khỏi .env; launcher tự tạo PostgreSQL localhost.")
    for name, value in config.items():
        if (name.endswith("_ID") and value and not ID.fullmatch(value)):
            raise LaunchError("Cấu hình không hợp lệ: " + name)
    roles = config["DISCORD_OPERATOR_ROLE_IDS"].split(",")
    if (not all(ID.fullmatch(role.strip()) for role in roles)
            or config["DISCORD_GUILD_ID"] in {role.strip() for role in roles}):
        raise LaunchError("Cấu hình không hợp lệ: DISCORD_OPERATOR_ROLE_IDS")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,256}", config["DISCORD_BOT_TOKEN"]):
        raise LaunchError("Cấu hình không hợp lệ: DISCORD_BOT_TOKEN")
    if config["DISCORD_PUBLIC_KEY"] and not re.fullmatch(r"[a-fA-F0-9]{64}", config["DISCORD_PUBLIC_KEY"]):
        raise LaunchError("Cấu hình không hợp lệ: DISCORD_PUBLIC_KEY")
    try:
        url = httpx.URL(config["DISCORD_WEBHOOK_URL"])
        if (url.scheme != "https" or url.host not in {"discord.com", "discordapp.com"}
                or url.userinfo or url.port not in (None, 443) or url.query or url.fragment
                or not re.fullmatch(r"/api(?:/v10)?/webhooks/[0-9]{1,24}/[A-Za-z0-9._-]+", url.path)):
            raise ValueError
    except (httpx.InvalidURL, ValueError):
        raise LaunchError("Cấu hình không hợp lệ: DISCORD_WEBHOOK_URL") from None
    return config


def verify_discord(config, client):
    def get(path):
        try:
            response = client.get("https://discord.com/api/v10/" + path,
                                  headers={"Authorization": "Bot " + config["DISCORD_BOT_TOKEN"]})
            if response.status_code != 200 or len(response.content) > 1024 * 1024:
                raise ValueError
            result = response.json()
            if not isinstance(result, dict):
                raise ValueError
            return result
        except (httpx.HTTPError, ValueError):
            raise LaunchError("Không xác minh được Discord; kiểm tra DISCORD_BOT_TOKEN và bot trong server.") from None
    metadata = get("applications/@me")
    application_id, public_key = metadata.get("id"), metadata.get("verify_key")
    if (not isinstance(application_id, str) or not ID.fullmatch(application_id)
            or not isinstance(public_key, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", public_key)):
        raise LaunchError("Discord trả về DISCORD_APPLICATION_ID hoặc DISCORD_PUBLIC_KEY không hợp lệ.")
    for name, value in (("DISCORD_APPLICATION_ID", application_id), ("DISCORD_PUBLIC_KEY", public_key)):
        if config[name] and config[name].lower() != value.lower():
            raise LaunchError(name + " không khớp với bot trong .env.")
    redirects = metadata.get("redirect_uris")
    if not isinstance(redirects, list) or CALLBACK not in redirects:
        raise LaunchError("Đăng ký OAuth2 Redirect trong Discord Developer Portal: " + CALLBACK)
    if get("guilds/" + config["DISCORD_GUILD_ID"]).get("id") != config["DISCORD_GUILD_ID"]:
        raise LaunchError("Không xác minh được DISCORD_GUILD_ID.")
    return {**config, "DISCORD_APPLICATION_ID": application_id, "DISCORD_PUBLIC_KEY": public_key}


def runtime_environment(config, database_url):
    # Child processes receive OS essentials, never inherited credentials or Python hooks.
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "SYSTEMDRIVE",
               "USERPROFILE", "LOCALAPPDATA", "APPDATA", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    env.update({key: value for key, value in config.items() if key in {"DISCORD_" + name for name in REQUIRED + OPTIONAL}})
    env.update(DATABASE_URL=database_url, DATABASE_URL_UNPOOLED=database_url,
               PUBLIC_BASE_URL=BASE_URL, PYTHON_DOTENV_DISABLED="1", PYTHONUTF8="1")
    return env


def local_directory(root):
    directory = root / ".local"
    if directory.resolve() != directory.absolute():
        raise LaunchError("Thư mục .local không được là symlink hoặc junction.")
    directory.mkdir(exist_ok=True)
    return directory


@contextmanager
def package_lock(root):
    directory = local_directory(root)
    lock_path = directory / "launcher.lock"
    if lock_path.resolve() != lock_path.absolute():
        raise LaunchError("launcher.lock không được là symlink hoặc junction.")
    with lock_path.open("a+b") as handle:
        try:
            handle.seek(0)
            if not handle.read(1):
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise LaunchError("Bản demo này đang chạy trong cửa sổ khác.") from None
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def available_port(port=0):
    try:
        with socket.socket() as probe:
            if os.name == "nt":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("127.0.0.1", port))
            selected = probe.getsockname()[1]
        if port == 8000 and socket.has_ipv6:
            try:
                with socket.socket(socket.AF_INET6) as probe:
                    probe.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                    probe.bind(("::1", port))
            except OSError as error:
                if error.errno not in {errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT}:
                    raise
        return selected
    except OSError:
        raise LaunchError("Cổng localhost đang được sử dụng; đóng bản demo đang chạy rồi thử lại.") from None


class LocalPostgres:
    def __init__(self, root, binary):
        self.root, self.binary = root.resolve(), binary.resolve()
        postgres_path(self.root)
        postgres_path(self.binary)
        self.directory = local_directory(self.root)
        self.data = self.directory / "pgdata"
        self.started = False
        self.env = runtime_environment({}, "")
        if self.data.resolve() != self.data.absolute():
            raise LaunchError("Thư mục pgdata không được là symlink hoặc junction.")
        if not all((self.binary / name).is_file() for name in ("initdb.exe", "pg_ctl.exe")):
            raise LaunchError("Thiếu PostgreSQL portable trong --postgres-bin.")

    def command(self, executable, *arguments):
        # On Windows the daemon can inherit capture pipes and prevent communicate() from returning.
        arguments = [postgres_path(value) if isinstance(value, Path) else str(value) for value in arguments]
        return subprocess.run([postgres_path(self.binary / executable), *arguments], cwd=postgres_path(self.binary),
                              env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)

    def start(self):
        state_file = self.directory / "database.json"
        if state_file.is_symlink() or state_file.resolve() != state_file.absolute():
            raise LaunchError("database.json không được là symlink hoặc junction.")
        if state_file.exists():
            try:
                state = json.loads(state_file.read_text(encoding="utf-8"))
                if (not isinstance(state, dict) or state.get("root") != str(self.root)
                        or state.get("data") != str(self.data) or state.get("username") != "soa_local"
                        or type(state.get("port")) is not int or not 1024 <= state["port"] <= 65535
                        or not isinstance(state.get("password"), str)
                        or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", state["password"])):
                    raise ValueError
            except (ValueError, OSError):
                raise LaunchError("Trạng thái database.json không hợp lệ; không thay đổi dữ liệu hiện có.") from None
        else:
            if self.data.exists() and any(self.data.iterdir()):
                raise LaunchError("pgdata có dữ liệu chưa được launcher quản lý; không thay đổi dữ liệu.")
            state = {"root": str(self.root), "data": str(self.data), "username": "soa_local",
                     "password": secrets.token_urlsafe(32), "port": available_port()}
            descriptor = os.open(state_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(state, handle)
        version = self.data / "PG_VERSION"
        if not version.exists():
            if self.data.exists() and any(self.data.iterdir()):
                raise LaunchError("Khởi tạo pgdata chưa hoàn tất; giữ nguyên dữ liệu để kiểm tra thủ công.")
            available_port(state["port"])
            descriptor, password_path = tempfile.mkstemp(suffix=".pw", dir=self.directory)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    handle.write(state["password"])
                result = self.command("initdb.exe", "-D", self.data, "-U", "soa_local", "--encoding=UTF8",
                                      "--locale=C", "--auth=scram-sha-256", "--pwfile", Path(password_path))
                if result.returncode:
                    raise LaunchError("Không khởi tạo được PostgreSQL localhost; dữ liệu được giữ nguyên.")
            finally:
                Path(password_path).unlink(missing_ok=True)
        if version.read_text(encoding="ascii").strip() != "17":
            raise LaunchError("pgdata phải dùng PostgreSQL 17; không thay đổi dữ liệu.")
        status = self.command("pg_ctl.exe", "-D", self.data, "status").returncode
        if status != 3:
            raise LaunchError("PostgreSQL của bản demo đang chạy hoặc không xác minh được trạng thái; không tiếp quản.")
        available_port(state["port"])
        try:
            result = self.command("pg_ctl.exe", "-D", self.data, "-l", self.directory / "postgres.log", "-w",
                                  "start", "-o", "-h 127.0.0.1 -p " + str(state["port"]))
        except (OSError, subprocess.SubprocessError, KeyboardInterrupt):
            # pg_ctl can time out after creating its daemon; the caller must still stop it.
            self.started = self.command("pg_ctl.exe", "-D", self.data, "status").returncode == 0
            raise
        if result.returncode:
            self.started = self.command("pg_ctl.exe", "-D", self.data, "status").returncode == 0
            raise LaunchError("Không khởi động được PostgreSQL localhost.")
        self.started = True
        return f"postgresql://soa_local:{state['password']}@127.0.0.1:{state['port']}/postgres"

    def stop(self):
        if self.started:
            if self.command("pg_ctl.exe", "-D", self.data, "-w", "stop", "-m", "fast").returncode:
                raise LaunchError("Không dừng được PostgreSQL; dữ liệu vẫn được giữ trong .local/pgdata.")
            self.started = False


def launch(root, binary, *, client, cloudflared):
    root = root.resolve()
    config = read_config(root)
    if not (root / "frontend/dist/index.html").is_file():
        raise LaunchError("Thiếu frontend/dist; giải nén lại gói demo đầy đủ.")
    with package_lock(root):
        available_port(8000)
        config = verify_discord(config, client)
        try:
            config = ensure_channels(root, config, client)
        except ProvisionError as error:
            raise LaunchError(str(error)) from None
        postgres = LocalPostgres(root, binary)
        server = None
        tunnel = None
        try:
            env = runtime_environment(config, postgres.start())
            migrated = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=root,
                                      env=env, capture_output=True, timeout=120)
            if migrated.returncode:
                raise LaunchError("Migration thất bại; chưa khởi động web, dữ liệu vẫn được giữ nguyên.")
            server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                       "--port", "8000", "--no-access-log"], cwd=root, env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            deadline = time.monotonic() + 45
            with httpx.Client(timeout=2, trust_env=False, follow_redirects=False) as health:
                while time.monotonic() < deadline:
                    if server.poll() is not None:
                        raise LaunchError("Web không khởi động được; PostgreSQL sẽ được dừng an toàn.")
                    try:
                        response = health.get(BASE_URL + "/health")
                        if response.status_code == 200 and response.json() == {"status": "ok"}:
                            break
                    except (httpx.HTTPError, ValueError):
                        pass
                    time.sleep(0.25)
                else:
                    raise LaunchError("Web chưa sẵn sàng sau 45 giây; PostgreSQL sẽ được dừng an toàn.")
            tunnel = PublicInteractions(root, cloudflared)
            endpoint = tunnel.start(client)
            register_endpoint(config, endpoint, client)
            print(BASE_URL + "/#notifications", flush=True)
            print("Discord HTTPS: " + endpoint + "/discord/interactions", flush=True)
            try:
                webbrowser.open(BASE_URL + "/#notifications")
            except (OSError, webbrowser.Error):
                print("Mở địa chỉ trên bằng trình duyệt để sử dụng demo.")
            while True:
                tunnel.check()
                try:
                    if server.wait(timeout=0.5):
                        raise LaunchError("Web đã dừng do lỗi; PostgreSQL sẽ được dừng an toàn.")
                    break
                except subprocess.TimeoutExpired:
                    continue
        except TunnelError as error:
            raise LaunchError(str(error)) from None
        finally:
            try:
                if tunnel is not None:
                    tunnel.close()
            finally:
                try:
                    if server is not None and server.poll() is None:
                        server.terminate()
                        try:
                            server.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            server.kill()
                            server.wait(timeout=10)
                finally:
                    postgres.stop()


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres-bin", required=True, type=Path)
    parser.add_argument("--cloudflared", required=True, type=Path)
    args = parser.parse_args()
    try:
        with httpx.Client(timeout=10, trust_env=False, follow_redirects=False) as client:
            launch(ROOT, args.postgres_bin, client=client, cloudflared=args.cloudflared)
        return 0
    except KeyboardInterrupt:
        print("Đã dừng demo localhost.")
        return 0
    except (LaunchError, TunnelError) as error:
        print(str(error), file=sys.stderr)
    except (OSError, ValueError, subprocess.SubprocessError):
        print("Không khởi động được demo localhost; kiểm tra gói đã giải nén và quyền thư mục.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
