"""Local-network discovery and HTTPS refresh helpers."""

from __future__ import annotations

import ipaddress
import os
import platform
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path


def lan_addresses() -> list[str]:
    """Return private, non-loopback addresses for this host."""
    resolved: set[str] = set()
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, type=socket.SOCK_DGRAM):
            resolved.add(str(item[4][0]).split("%", 1)[0])
    except OSError:
        pass
    routed: set[str] = set()
    for family, target in ((socket.AF_INET, ("192.0.2.1", 9)), (socket.AF_INET6, ("2001:db8::1", 9))):
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as probe:
                probe.connect(target)
                routed.add(str(probe.getsockname()[0]).split("%", 1)[0])
        except OSError:
            pass

    def usable(value: str) -> bool:
        try:
            parsed = ipaddress.ip_address(value)
        except ValueError:
            return False
        return parsed.is_private and not parsed.is_loopback and not parsed.is_link_local

    candidates = routed or resolved
    return sorted(filter(usable, candidates), key=lambda item: (":" in item, item))


def local_hostname() -> str:
    hostname = socket.gethostname().strip().rstrip(".") or "trinaxai"
    return hostname.split(".", 1)[0]


def pwa_urls(addresses: list[str] | None = None, *, port: int = 3334) -> list[str]:
    addresses = lan_addresses() if addresses is None else addresses
    hostname = local_hostname()
    hosts = [*addresses, f"{hostname}.local"]
    return [f"https://{f'[{host}]' if ':' in host else host}:{port}" for host in hosts]


def cors_origins(addresses: list[str] | None = None) -> str:
    addresses = lan_addresses() if addresses is None else addresses
    hosts = ["localhost", "127.0.0.1", "::1", local_hostname(), f"{local_hostname()}.local", *addresses]
    origins: list[str] = []
    for host in hosts:
        rendered = f"[{host}]" if ":" in host else host
        for scheme in ("https", "http"):
            for port in (3334, 3335):
                origin = f"{scheme}://{rendered}:{port}"
                if origin not in origins:
                    origins.append(origin)
    return ",".join(origins)


def trust_certificate(root: Path) -> tuple[Path, str] | None:
    """Return the public certificate a LAN device must trust, if available."""
    mkcert = shutil.which("mkcert")
    if mkcert:
        try:
            result = subprocess.run(
                [mkcert, "-CAROOT"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            result = None
        if result and result.returncode == 0:
            ca_file = Path(getattr(result, "stdout", "").strip()) / "rootCA.pem"
            if ca_file.is_file():
                return ca_file, "mkcert"

    certificate = root / "chat-pwa" / "certs" / "trinaxai-local.crt"
    if certificate.is_file():
        return certificate, "self-signed"
    return None


def _assignment(raw: str) -> tuple[str, str] | None:
    """Parse one ``.env`` line the way the service manager does (indentation, ``KEY = value``, quotes)."""
    line = raw.strip()
    if not line or line.startswith("#") or "=" not in line:
        return None
    key, value = line.split("=", 1)
    key = key.strip()
    if not key:
        return None
    return key, value.strip().strip('"').strip("'")


def _is_assignment_of(raw: str, name: str) -> bool:
    parsed = _assignment(raw)
    return parsed is not None and parsed[0] == name


def update_env(root: Path, addresses: list[str]) -> None:
    path = root / ".env"
    if not path.is_file():
        raise FileNotFoundError(f"Missing TrinaxAI environment file: {path}")
    lines = path.read_text(encoding="utf-8").splitlines()
    replacement = f"TRINAXAI_CORS_ORIGINS={cors_origins(addresses)}"
    host_replacement = "TRINAXAI_PWA_HOST=0.0.0.0"
    updated = False
    host_updated = False
    for index, raw in enumerate(lines):
        if _is_assignment_of(raw, "TRINAXAI_CORS_ORIGINS") and not updated:
            lines[index] = replacement
            updated = True
        if _is_assignment_of(raw, "TRINAXAI_PWA_HOST"):
            # The network refresh explicitly enables LAN access; the API stays loopback-bound.
            lines[index] = host_replacement
            host_updated = True
    if not updated:
        lines.append(replacement)
    if not host_updated:
        lines.append(host_replacement)
    temporary = path.with_suffix(".env.tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(temporary, path.stat().st_mode & 0o777)
    os.replace(temporary, path)


_LOOPBACK_HOSTS = {"", "127.0.0.1", "localhost", "::1"}


def _env_host(root: Path) -> str | None:
    """The web app's bind address from ``.env`` (the last assignment wins)."""
    try:
        lines = (root / ".env").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    value: str | None = None
    for raw in lines:
        parsed = _assignment(raw)
        if parsed is not None and parsed[0] == "TRINAXAI_PWA_HOST":
            value = parsed[1]
    return value


def lan_access_enabled(root: Path) -> bool:
    """True when other devices on the local network may reach the web app."""
    host = _env_host(root)
    return host is not None and host.lower() not in _LOOPBACK_HOSTS


def disable_lan_access(root: Path) -> bool:
    """Bind the web app to this computer only. Returns False when it already was."""
    path = root / ".env"
    if not path.is_file():
        raise FileNotFoundError(f"Missing TrinaxAI environment file: {path}")
    if not lan_access_enabled(root):
        return False
    lines = path.read_text(encoding="utf-8").splitlines()
    lines = ["TRINAXAI_PWA_HOST=127.0.0.1" if _is_assignment_of(raw, "TRINAXAI_PWA_HOST") else raw for raw in lines]
    temporary = path.with_suffix(".env.tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(temporary, path.stat().st_mode & 0o777)
    os.replace(temporary, path)
    return True


def refresh_certificate(root: Path, addresses: list[str]) -> bool:
    """Write a fresh certificate for the current names. Returns True when mkcert signed it."""
    cert_dir = root / "chat-pwa" / "certs"
    cert_dir.mkdir(parents=True, exist_ok=True)
    names = ["localhost", local_hostname(), f"{local_hostname()}.local", "127.0.0.1", "::1", *addresses]
    names = list(dict.fromkeys(names))
    mkcert = shutil.which("mkcert")
    openssl = shutil.which("openssl")
    if not mkcert and not openssl:
        raise RuntimeError("mkcert or OpenSSL is required to refresh local HTTPS")

    with tempfile.TemporaryDirectory(dir=cert_dir) as temporary:
        temp_dir = Path(temporary)
        cert = temp_dir / "localhost.pem"
        key = temp_dir / "localhost-key.pem"
        if mkcert:
            command = [mkcert, "-cert-file", str(cert), "-key-file", str(key), *names]
        else:
            san = ",".join(f"IP:{name}" if _is_ip(name) else f"DNS:{name}" for name in names)
            command = [
                openssl or "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-sha256",
                # Apple rejects server certificates that live longer than 825 days.
                "-days",
                "825",
                "-nodes",
                "-keyout",
                str(key),
                "-out",
                str(cert),
                "-subj",
                "/CN=TrinaxAI Local HTTPS",
                "-addext",
                f"subjectAltName={san}",
                # Safari and Chrome on macOS require serverAuth; without it the trusted certificate is still refused.
                "-addext",
                "basicConstraints=critical,CA:FALSE",
                "-addext",
                "keyUsage=critical,digitalSignature,keyEncipherment",
                "-addext",
                "extendedKeyUsage=serverAuth",
            ]
        result = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
        if result.returncode != 0:
            raise RuntimeError((result.stderr or result.stdout or "certificate generation failed").strip())

        pfx: Path | None = None
        if platform.system() == "Windows" and openssl:
            pfx = temp_dir / "trinaxai-local.pfx"
            result = subprocess.run(
                [
                    openssl,
                    "pkcs12",
                    "-export",
                    "-out",
                    str(pfx),
                    "-inkey",
                    str(key),
                    "-in",
                    str(cert),
                    "-passout",
                    "pass:trinaxai-local",
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            if result.returncode != 0:
                raise RuntimeError((result.stderr or "PFX generation failed").strip())

        os.chmod(key, 0o600)
        os.chmod(cert, 0o600)
        os.replace(key, cert_dir / "localhost-key.pem")
        os.replace(cert, cert_dir / "localhost.pem")
        shutil.copy2(cert_dir / "localhost.pem", cert_dir / "trinaxai-local.crt")
        if pfx:
            os.replace(pfx, cert_dir / "trinaxai-local.pfx")
        elif platform.system() == "Windows":
            (cert_dir / "trinaxai-local.pfx").unlink(missing_ok=True)
    return bool(mkcert)


_CERT_NAME = "TrinaxAI Local HTTPS"


def _run_quiet(command: list[str], *, timeout: float) -> bool:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def trust_refreshed_certificate(root: Path, used_mkcert: bool) -> list[str]:
    """Trust the certificate written by :func:`refresh_certificate` for the current user.

    A renewed self-signed certificate is a different certificate, so the trust
    given to the previous one no longer applies and every browser would warn
    again. mkcert keeps one authority, which only needs to be installed once.
    Returns human-readable notes for the steps that need the user's attention.
    """
    certificate = root / "chat-pwa" / "certs" / "trinaxai-local.crt"
    if not certificate.is_file():
        return []
    system = platform.system()
    if used_mkcert:
        mkcert = shutil.which("mkcert")
        if mkcert and _run_quiet([mkcert, "-install"], timeout=120):
            return []
        return ["Could not trust the mkcert authority automatically. Run: mkcert -install"]
    if system == "Darwin":
        keychain = Path.home() / "Library" / "Keychains" / "login.keychain-db"
        # The user domain (no -d) needs only the login password; macOS may show a prompt.
        # Self-signed leaf server certs (CA:FALSE) need trustAsRoot rather than trustRoot.
        if _run_quiet(
            ["security", "add-trusted-cert", "-r", "trustAsRoot", "-k", str(keychain), str(certificate)], timeout=180
        ):
            return []
        return [
            "Could not trust the new certificate in the macOS keychain. Run: "
            f"security add-trusted-cert -r trustAsRoot -k ~/Library/Keychains/login.keychain-db {certificate}"
        ]
    if system == "Windows":
        escaped_certificate = str(certificate).replace("'", "''")
        command = [
            "powershell",
            "-NoProfile",
            "-Command",
            f"Import-Certificate -FilePath '{escaped_certificate}' -CertStoreLocation Cert:\\CurrentUser\\Root | Out-Null",
        ]
        if _run_quiet(command, timeout=180):
            return []
        return [
            f"Could not trust the new certificate in Windows. Import {certificate} into Trusted Root Certification Authorities."
        ]
    certutil = shutil.which("certutil")
    notes = [f"Import {certificate} into your browser or system certificate store to remove the security warning."]
    if certutil:
        database = Path.home() / ".pki" / "nssdb"
        database.mkdir(parents=True, exist_ok=True)
        if not (database / "cert9.db").exists():
            _run_quiet([certutil, "-d", f"sql:{database}", "-N", "--empty-password"], timeout=30)
        _run_quiet([certutil, "-d", f"sql:{database}", "-D", "-n", _CERT_NAME], timeout=30)
        if _run_quiet(
            [certutil, "-d", f"sql:{database}", "-A", "-t", "P,,", "-n", _CERT_NAME, "-i", str(certificate)], timeout=30
        ):
            return [
                "Chrome/Chromium trust the new certificate. For the system store and Firefox, import "
                f"{certificate} manually or run 'mkcert -install'."
            ]
    return notes


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True
