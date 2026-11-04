"""Import environments from SSMS Registered Servers (RegSrvr*.xml). Passwords are never read."""
from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from config import AppConfig, ConfigError, Environment, add_environment, find_environment

SSMS_FOLDER = Path("Microsoft") / "SQL Server Management Studio"
ROOT_GROUP = "DatabaseEngineServerGroup"
_SECRET_KEYS = {"password", "pwd"}
_ENCRYPT = {"false": "optional", "no": "optional", "optional": "optional",
            "true": "mandatory", "yes": "mandatory", "mandatory": "mandatory", "strict": "strict"}
_BOOL = {"true": True, "yes": True, "false": False, "no": False}


@dataclass(frozen=True)
class SsmsServer:
    name: str
    server: str
    group: str  # "Parent/Child" path below the Database Engine root; "" at the root
    database: str  # Initial Catalog, or "" when SSMS has none
    auth: str  # "windows" | "sql"
    user: str
    encrypt: str
    trust_server_certificate: bool | None


@dataclass
class ImportResult:
    added: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)


def find_regsrvr_files(appdata: Path | None = None) -> list[Path]:
    """SSMS registered-server files, newest first (SSMS 18+ writes RegSrvr17.xml / RegSrvr.xml in %APPDATA%)."""
    base = Path(appdata) if appdata else Path(os.environ.get("APPDATA", ""))
    folder = base / SSMS_FOLDER
    if not folder.is_dir():
        return []
    return sorted(folder.glob("RegSrvr*.xml"), key=lambda p: p.stat().st_mtime, reverse=True)


def parse_connection_string(text: str) -> dict[str, str]:
    """Key/value pairs with lower-case keys; password keys are dropped, never kept."""
    pairs: dict[str, str] = {}
    for part in (text or "").split(";"):
        key, sep, value = part.partition("=")
        key = key.strip().lower()
        if sep and key and key not in _SECRET_KEYS:
            pairs[key] = value.strip()
    return pairs


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child_text(element, name: str) -> str:
    for child in element:
        if _local(child.tag) == name:
            return (child.text or "").strip()
    return ""


def _group_path(server_element) -> str | None:
    """Group path below the Database Engine root; None when the server is outside it (e.g. SSMS recent connections)."""
    for child in server_element:
        if _local(child.tag) == "Parent":
            uri = next((e.text or "" for e in child.iter() if _local(e.tag) == "Uri"), "")
            parts = [p for p in uri.split("/ServerGroup/")[1:] if p]
            if not parts or parts[0] != ROOT_GROUP:
                return None
            return "/".join(parts[1:])
    return None


def parse_registered_servers(path) -> tuple[list[SsmsServer], list[tuple[str, str]]]:
    """Database Engine servers with Windows or SQL authentication; the rest is listed as skipped."""
    path = Path(path)
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise ValueError(f"{path.name}: cannot read the SSMS registered servers file ({exc})") from exc
    servers: list[SsmsServer] = []
    skipped: list[tuple[str, str]] = []
    for element in root.iter():
        if _local(element.tag) != "RegisteredServer":
            continue
        name = _child_text(element, "Name")
        server_type = _child_text(element, "ServerType")
        if server_type and server_type != "DatabaseEngine":
            skipped.append((name, f"server type {server_type} is not supported"))
            continue
        group = _group_path(element)
        if group is None:
            skipped.append((name, "an SSMS recent connection, not a registered server"))
            continue
        conn = parse_connection_string(_child_text(element, "ConnectionStringWithEncryptedPassword"))
        auth_type = _child_text(element, "AuthenticationType") or "0"
        if auth_type == "0":
            auth, user = "windows", ""
        elif auth_type == "1" and conn.get("user id"):
            auth, user = "sql", conn["user id"]
        else:
            skipped.append((name, f"authentication type {auth_type} (e.g. Microsoft Entra) is not supported"))
            continue
        servers.append(SsmsServer(
            name=name,
            server=_child_text(element, "ServerName") or conn.get("data source", ""),
            group=group,
            database=conn.get("initial catalog", ""),
            auth=auth,
            user=user,
            encrypt=_ENCRYPT.get(conn.get("encrypt", "").lower(), "mandatory"),
            trust_server_certificate=_BOOL.get(conn.get("trust server certificate", "").lower()),
        ))
    return servers, skipped


def import_servers(config: AppConfig, servers: list[SsmsServer], default_database: str) -> ImportResult:
    """Add the servers as environments; a name already in use gets " (group)" appended, else it is skipped."""
    result = ImportResult()
    for s in servers:
        database = s.database or default_database.strip()
        if not database:
            result.skipped.append((s.name, "no database: set a default database"))
            continue
        name = s.name
        if find_environment(config, name) is not None:
            alternative = f"{s.name} ({s.group})" if s.group else ""
            if not alternative or find_environment(config, alternative) is not None:
                result.skipped.append((s.name, "an environment with this name already exists"))
                continue
            name = alternative
        try:
            add_environment(config, Environment(
                name, s.server, database, False, s.group, s.auth, s.user, s.encrypt, s.trust_server_certificate,
            ))
        except ConfigError as exc:
            result.skipped.append((s.name, str(exc)))
            continue
        result.added.append(name)
    return result
