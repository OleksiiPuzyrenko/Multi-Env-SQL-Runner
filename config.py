"""config.json for Multi-Env SQL Runner: environments, sets and UI settings."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import platforms

DEFAULT_GRID_ROW_LIMIT = 100
GRID_ROW_LIMIT_MIN = 1
EDITOR_FONT_SIZE_MIN, EDITOR_FONT_SIZE_MAX, DEFAULT_EDITOR_FONT_SIZE = 6, 32, 10
# Environment types and their colours (SSMS's, with Testing as Low and Staging as MF), in display order.
DEFAULT_ENV_TYPES = {"Local": "#9b6fd6", "Dev": "#3fa34d", "Low": "#e8892b", "MF": "#d86dcd", "PreDB": "#d4c23a",
                     "Prod": "#e03c3c", "Other": "#f6c3a6"}
GRID_ROW_LIMIT_MAX = 100_000
UNGROUPED_LABEL = "(Ungrouped)"
AUTH_MODES = ("windows", "sql")
ENCRYPT_MODES = ("optional", "mandatory", "strict")
ENGINES = ("mssql", "postgresql")
SSL_MODES = ("disable", "allow", "prefer", "require", "verify-ca", "verify-full")
_ENGINE_LABEL = {"mssql": "MS SQL", "postgresql": "PostgreSQL"}  # SSMS names; ODBC Encrypt=no / yes / strict
GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)(?:\+(-?\d+)\+(-?\d+))?$")  # Tk "WxH+X+Y"


class ConfigError(ValueError):
    """config.json content (or an edit to it) is not usable."""


@dataclass
class Environment:
    name: str
    server: str
    database: str
    confirm: bool = False
    group: str = ""  # "" = ungrouped
    auth: str = "windows"  # "windows" | "sql"
    user: str = ""  # SQL login; its password is never stored in config.json
    encrypt: str = "mandatory"
    trust_server_certificate: bool | None = None  # None = use the global setting
    host_name_in_certificate: str = ""
    engine: str = "mssql"  # "mssql" | "postgresql"
    port: int = 5432  # PostgreSQL
    sslmode: str = "prefer"  # PostgreSQL
    type: str = ""  # one of env_types (its colour marks it); "" = none


@dataclass
class WindowState:
    geometry: str = ""  # "WxH+X+Y"; empty = app default
    maximized: bool = False
    sash_main: int | None = None  # top area | output panel
    sash_top: int | None = None  # environment list | script editor
    active_tab: str = "mssql"  # engine tab shown on start
    # "env.<engine>" / "list.<engine>" -> column id -> width in px, for the environment and script lists
    column_widths: dict[str, dict[str, int]] = field(default_factory=dict)
    # engine -> {"top": environment list | editor, "list": script list | preview}; sash_top is the fallback
    tab_sashes: dict[str, dict[str, int]] = field(default_factory=dict)


@dataclass
class MultiScriptState:
    enabled: bool = False  # the tab shows the script list instead of the editor
    files: list[str] = field(default_factory=list)  # run order; paths only, never script text


@dataclass
class AppConfig:
    odbc_driver: str = "ODBC Driver 18 for SQL Server"
    trust_server_certificate: bool = True
    log_folder: str = ""
    last_script_folder: str = ""  # where file dialogs start until last_folders has a folder for them
    last_folders: dict[str, dict[str, str]] = field(default_factory=dict)  # engine -> script / multi -> folder
    query_timeout_sec: int = 0
    grid_row_limit: int = DEFAULT_GRID_ROW_LIMIT
    editor_font_size: int = DEFAULT_EDITOR_FONT_SIZE  # the editor, script preview and Messages (points)
    theme: str = "system"  # system (follow Windows), light, dark, slate or custom
    custom_theme: dict = field(default_factory=dict)  # role -> #rrggbb for the Custom theme, kept as written
    env_types: dict = field(default_factory=lambda: dict(DEFAULT_ENV_TYPES))  # type -> #rrggbb, kept as written
    windows_auth_outside_windows: bool = False  # macOS / Linux: offer Windows auth (needs Kerberos)
    environments: list[Environment] = field(default_factory=list)
    sets: dict[str, list[str]] = field(default_factory=dict)
    last_selected: list[str] = field(default_factory=list)
    last_sets: dict[str, str] = field(default_factory=dict)  # engine -> last chosen set on that tab
    collapsed_groups: list[str] = field(default_factory=list)
    multi_script: dict[str, MultiScriptState] = field(default_factory=dict)  # engine -> list and mode
    window: WindowState = field(default_factory=WindowState)


@dataclass
class LoadResult:
    config: AppConfig
    error: str | None = None
    warnings: list[str] = field(default_factory=list)
    can_save: bool = True  # False protects a broken config.json from being overwritten
    created_from_example: bool = False  # config.json did not exist and was copied from config_example.json


def _key(name: str) -> str:
    return name.strip().casefold()


THEME_CHOICES = ("system", "light", "dark", "slate", "custom")
_HEX_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")


def custom_theme_problems(value) -> list[str]:
    """What is wrong with config.json's custom_theme (an empty list when nothing is)."""
    if not isinstance(value, dict):
        return ["custom_theme is not an object; ignored"]
    return [f"custom_theme {role}: {colour!r} is not a #rrggbb colour; ignored"
            for role, colour in value.items() if not (isinstance(colour, str) and _HEX_COLOUR.match(colour))]


def env_types_problems(value) -> list[str]:
    """What is wrong with config.json's env_types (an empty list when nothing is)."""
    return [f"env_types {name}: {colour!r} is not a #rrggbb colour; no colour"
            for name, colour in value.items() if not (isinstance(colour, str) and _HEX_COLOUR.match(colour))]


def type_colour(config: "AppConfig", type_name: str) -> str | None:
    """The #rrggbb of an environment type; None for no type, an unknown one, or a bad colour."""
    colour = config.env_types.get(type_name) if type_name else None
    return colour if isinstance(colour, str) and _HEX_COLOUR.match(colour) else None


def valid_grid_row_limit(value) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and GRID_ROW_LIMIT_MIN <= value <= GRID_ROW_LIMIT_MAX
    )


def find_environment(config: AppConfig, name: str) -> Environment | None:
    key = _key(name)
    return next((e for e in config.environments if _key(e.name) == key), None)


def _flag(value, default: bool, what: str, warnings: list[str]) -> bool:
    """Only real JSON booleans count: bool("false") would be True."""
    if isinstance(value, bool):
        return value
    warnings.append(f"{what} must be true or false (got {value!r}); using {str(default).lower()}")
    return default


def _window_from_dict(raw, warnings: list[str]) -> WindowState:
    if raw is None:
        return WindowState()
    if not isinstance(raw, dict):
        warnings.append("window must be an object; using defaults")
        return WindowState()
    state = WindowState()
    geometry = raw.get("geometry", "")
    if isinstance(geometry, str) and (geometry == "" or GEOMETRY_RE.match(geometry)):
        state.geometry = geometry
    else:
        warnings.append(f"window.geometry {geometry!r} is not WxH+X+Y; using the default size")
    state.maximized = _flag(raw.get("maximized", False), False, "window.maximized", warnings)
    for key in ("sash_main", "sash_top"):
        value = raw.get(key)
        if value is None or (isinstance(value, int) and not isinstance(value, bool) and value >= 0):
            setattr(state, key, value)
        else:
            warnings.append(f"window.{key} {value!r} is not a non-negative number; using the default")
    tab = raw.get("active_tab", "mssql")
    if tab in ENGINES:
        state.active_tab = tab
    else:
        warnings.append(f"window.active_tab {tab!r} is not mssql or postgresql; using mssql")
    state.column_widths = _column_widths_from_dict(raw.get("column_widths"), warnings)
    state.tab_sashes = _tab_sashes_from_dict(raw.get("tab_sashes"), warnings)
    return state


TAB_SASHES = ("top", "list")


def _tab_sashes_from_dict(raw, warnings: list[str]) -> dict[str, dict[str, int]]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        warnings.append("window.tab_sashes must be an object; ignored")
        return {}
    result: dict[str, dict[str, int]] = {}
    for engine, sashes in raw.items():
        if engine not in ENGINES or not isinstance(sashes, dict):
            warnings.append(f"window.tab_sashes.{engine} is not an engine with splitter positions; ignored")
            continue
        for name, value in sashes.items():
            if name in TAB_SASHES and isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                result.setdefault(engine, {})[name] = value
            else:
                warnings.append(f"window.tab_sashes.{engine}.{name} {value!r} is not a splitter position; ignored")
    return result


def _column_widths_from_dict(raw, warnings: list[str]) -> dict[str, dict[str, int]]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        warnings.append("window.column_widths must be an object; ignored")
        return {}
    result: dict[str, dict[str, int]] = {}
    for tree, widths in raw.items():
        if not isinstance(widths, dict):
            warnings.append(f"window.column_widths.{tree} must be an object; ignored")
            continue
        for column, width in widths.items():
            if isinstance(width, int) and not isinstance(width, bool) and width >= 0:
                result.setdefault(str(tree), {})[str(column)] = width
            else:
                warnings.append(f"window.column_widths.{tree}.{column} {width!r} is not a width; ignored")
    return result


FOLDER_KINDS = ("script", "multi")  # the editor's Open / Save as, and the Multi-script list's Add


def _last_folders_from_dict(raw, warnings: list[str]) -> dict[str, dict[str, str]]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        warnings.append("last_folders must be an object; ignored")
        return {}
    result: dict[str, dict[str, str]] = {}
    for engine, value in raw.items():
        if engine not in ENGINES:
            warnings.append(f"last_folders.{engine}: unknown engine; ignored")
            continue
        if not isinstance(value, dict):
            warnings.append(f"last_folders.{engine} must be an object; ignored")
            continue
        for kind, folder in value.items():
            if kind not in FOLDER_KINDS or not isinstance(folder, str):
                warnings.append(f"last_folders.{engine}.{kind}: not a script or multi folder; ignored")
                continue
            result.setdefault(engine, {})[kind] = folder
    return result


_WINDOWS_HOME = re.compile(r"%(USERPROFILE|HOMEPATH)%", re.IGNORECASE)
_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")


def expand_folder(folder: str, system_name: str | None = None) -> str:
    """A folder from config.json with %VARIABLES% (e.g. %USERPROFILE%), $VARIABLES and ~ expanded.

    On macOS and Linux a folder written for Windows still works: %USERPROFILE% means the home folder, and
    backslashes are path separators."""
    if not folder:
        return ""
    if platforms.resolve(system_name) != platforms.WINDOWS:
        if _DRIVE.match(folder):
            return ""  # D:\... from a Windows config: not a folder here, so the default applies
        folder = _WINDOWS_HOME.sub("~", folder).replace("\\", "/")
    return os.path.expandvars(os.path.expanduser(folder))


def last_folder(config: AppConfig, engine: str, kind: str, system_name: str | None = None) -> str:
    """The folder a dialog starts in: the last one used on this tab in this mode, else last_script_folder.

    A folder that does not exist on this machine (a config copied from another one) is skipped."""
    for folder in (config.last_folders.get(engine, {}).get(kind) or "",
                   expand_folder(config.last_script_folder, system_name)):
        if folder and os.path.isdir(folder):
            return folder
    return ""


def remember_folder(config: AppConfig, engine: str, kind: str, folder: str) -> None:
    config.last_folders.setdefault(engine, {})[kind] = folder


def _multi_script_from_dict(raw, warnings: list[str]) -> dict[str, MultiScriptState]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        warnings.append("multi_script must be an object; ignored")
        return {}
    result: dict[str, MultiScriptState] = {}
    for engine, value in raw.items():
        if engine not in ENGINES:
            warnings.append(f"multi_script.{engine}: unknown engine; ignored")
            continue
        if not isinstance(value, dict):
            warnings.append(f"multi_script.{engine} must be an object; ignored")
            continue
        enabled = value.get("enabled", False)
        files = value.get("files", [])
        bad = []
        if not isinstance(enabled, bool):
            bad.append("enabled")
            enabled = False
        if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
            bad.append("files")
            files = []
        if bad:
            warnings.append(f"multi_script.{engine}: invalid {' and '.join(bad)}; using defaults")
        result[engine] = MultiScriptState(enabled, list(files))
    return result


def config_from_dict(data) -> tuple[AppConfig, list[str]]:
    if not isinstance(data, dict):
        raise ConfigError("top level must be a JSON object")
    warnings: list[str] = []

    envs: list[Environment] = []
    for i, raw in enumerate(data.get("environments", [])):
        if not isinstance(raw, dict):
            raise ConfigError(f"environments[{i}] must be an object")
        for key in ("name", "server", "database"):
            if not str(raw.get(key, "")).strip():
                raise ConfigError(f"environments[{i}]: missing '{key}'")
        group = raw.get("group", "")
        if not isinstance(group, str):
            warnings.append(f"environment '{str(raw['name']).strip()}': group must be text (got {group!r}); ungrouped")
            group = ""
        auth = raw.get("auth", "windows")
        if auth not in AUTH_MODES:
            warnings.append(f"environment '{str(raw['name']).strip()}': auth {auth!r} is not windows or sql; using windows")
            auth = "windows"
        user = str(raw.get("user", "")).strip()
        label = f"environment '{str(raw['name']).strip()}'"
        encrypt = raw.get("encrypt", "mandatory")
        if encrypt not in ENCRYPT_MODES:
            warnings.append(f"{label}: encrypt {encrypt!r} is not optional, mandatory or strict; using mandatory")
            encrypt = "mandatory"
        engine = raw.get("engine", "mssql")
        if engine not in ENGINES:
            warnings.append(f"{label}: engine {engine!r} is not mssql or postgresql; using mssql")
            engine = "mssql"
        port = raw.get("port", 5432)
        if not (isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535):
            warnings.append(f"{label}: port {port!r} is not 1-65535; using 5432")
            port = 5432
        sslmode = raw.get("sslmode", "prefer")
        if sslmode not in SSL_MODES:
            warnings.append(f"{label}: sslmode {sslmode!r} is not one of {', '.join(SSL_MODES)}; using prefer")
            sslmode = "prefer"
        if engine == "postgresql" and not user:
            raise ConfigError(f"environments[{i}]: a PostgreSQL environment needs a 'user'")
        trust = raw.get("trust_server_certificate")
        if trust is not None and not isinstance(trust, bool):
            warnings.append(f"{label}: trust_server_certificate must be true or false (got {trust!r}); using the global setting")
            trust = None
        if auth == "sql" and not user:
            raise ConfigError(f"environments[{i}]: auth 'sql' needs a 'user'")
        env_type = raw.get("type", "")
        if not isinstance(env_type, str):
            warnings.append(f"{label}: type must be text (got {env_type!r}); none")
            env_type = ""
        env = Environment(
            str(raw["name"]).strip(),
            str(raw["server"]).strip(),
            str(raw["database"]).strip(),
            _flag(raw.get("confirm", False), False, f"environment '{str(raw['name']).strip()}': confirm", warnings),
            group.strip(),
            auth,
            user,
            encrypt,
            trust,
            str(raw.get("host_name_in_certificate", "")).strip(),
            engine,
            port,
            sslmode,
            env_type.strip(),
        )
        if any(_key(e.name) == _key(env.name) for e in envs):
            raise ConfigError(f"duplicate environment name '{env.name}'")
        envs.append(env)

    limit = data.get("grid_row_limit", DEFAULT_GRID_ROW_LIMIT)
    if not valid_grid_row_limit(limit):
        warnings.append(
            f"grid_row_limit {limit!r} is not between {GRID_ROW_LIMIT_MIN} and "
            f"{GRID_ROW_LIMIT_MAX}; using {DEFAULT_GRID_ROW_LIMIT}"
        )
        limit = DEFAULT_GRID_ROW_LIMIT

    font_size = data.get("editor_font_size", DEFAULT_EDITOR_FONT_SIZE)
    if isinstance(font_size, bool) or not isinstance(font_size, int) or not (
            EDITOR_FONT_SIZE_MIN <= font_size <= EDITOR_FONT_SIZE_MAX):
        warnings.append(f"editor_font_size {font_size!r} is not a whole number between {EDITOR_FONT_SIZE_MIN} and "
                        f"{EDITOR_FONT_SIZE_MAX}; using {DEFAULT_EDITOR_FONT_SIZE}")
        font_size = DEFAULT_EDITOR_FONT_SIZE

    theme = data.get("theme", "system")
    if theme not in THEME_CHOICES:
        warnings.append(f"theme {theme!r} is not one of {', '.join(THEME_CHOICES)}; using system")
        theme = "system"

    # Kept as written, errors and all: a save must not drop the user's own entry. Drawing uses only the valid
    # colours (ui.theme.custom_palette); choosing Custom asks before replacing a broken entry.
    custom_theme = data.get("custom_theme", {})
    warnings.extend(custom_theme_problems(custom_theme))

    env_types = data.get("env_types", DEFAULT_ENV_TYPES)
    if not isinstance(env_types, dict):
        warnings.append("env_types is not an object; using the default types")
        env_types = DEFAULT_ENV_TYPES
    warnings.extend(env_types_problems(env_types))

    known = {_key(e.name) for e in envs}
    sets: dict[str, list[str]] = {}
    for set_name, members in dict(data.get("sets", {})).items():
        names = [str(m) for m in members]
        sets[str(set_name)] = names
        for m in names:
            if _key(m) not in known:
                warnings.append(f"set '{set_name}': unknown environment '{m}' ignored")

    defaults = AppConfig()
    config = AppConfig(
        odbc_driver=str(data.get("odbc_driver", defaults.odbc_driver)),
        trust_server_certificate=_flag(
            data.get("trust_server_certificate", defaults.trust_server_certificate),
            defaults.trust_server_certificate, "trust_server_certificate", warnings,
        ),
        log_folder=str(data.get("log_folder", "")),
        last_script_folder=str(data.get("last_script_folder", "")),
        query_timeout_sec=int(data.get("query_timeout_sec", 0)),
        grid_row_limit=limit,
        editor_font_size=font_size,
        theme=theme,
        custom_theme=custom_theme,
        env_types=dict(env_types),
        windows_auth_outside_windows=data.get("windows_auth_outside_windows") is True,
        environments=envs,
        sets=sets,
        last_selected=[str(n) for n in data.get("last_selected", [])],
        window=_window_from_dict(data.get("window"), warnings),
    )
    for named in {e.group for e in envs if e.group}:
        if len({e.engine for e in envs if e.group == named}) > 1:
            raise ConfigError(f"group '{named}' mixes MS SQL and PostgreSQL environments")
    last_sets: dict[str, str] = {}
    raw_last_sets = data.get("last_sets", {})
    if isinstance(raw_last_sets, dict):
        for engine, name in raw_last_sets.items():
            if engine in ENGINES and isinstance(name, str) and set_engine(config, name) == engine:
                last_sets[engine] = name
    legacy = data.get("last_set", "")  # before engine tabs: one last set for the whole window
    if isinstance(legacy, str) and legacy and set_engine(config, legacy):
        last_sets.setdefault(set_engine(config, legacy), legacy)
    config.last_sets = last_sets
    config.multi_script = _multi_script_from_dict(data.get("multi_script"), warnings)
    config.last_folders = _last_folders_from_dict(data.get("last_folders"), warnings)
    config.collapsed_groups = [str(g) for g in data.get("collapsed_groups", [])]
    normalize_groups(config)
    return config, warnings


def load_config(path, example_path) -> LoadResult:
    path = Path(path)
    created = False
    if not path.exists():
        if Path(example_path).exists():
            shutil.copyfile(example_path, path)
            created = True
        else:
            return LoadResult(AppConfig())
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        return LoadResult(
            AppConfig(),
            error=f"{path}: invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}",
            can_save=False,
        )
    except OSError as exc:
        return LoadResult(AppConfig(), error=f"{path}: {exc}", can_save=False)
    try:
        config, warnings = config_from_dict(data)
    except (ValueError, TypeError) as exc:
        return LoadResult(AppConfig(), error=f"{path}: {exc}", can_save=False)
    return LoadResult(config, warnings=warnings, created_from_example=created)


_REPLACE_ATTEMPTS = 20
_REPLACE_WAIT_SEC = 0.05  # up to about 1 s in all


def save_config(config: AppConfig, path) -> None:
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(asdict(config), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    # Windows refuses the replace while another process holds config.json for a moment (an antivirus scan,
    # the search indexer, an editor): wait and try again before giving up.
    for attempt in range(_REPLACE_ATTEMPTS):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == _REPLACE_ATTEMPTS - 1:
                raise
            time.sleep(_REPLACE_WAIT_SEC)


class ConfigStore:
    """Loaded config plus two rules: a broken file is never overwritten, and neither is an external edit."""

    def __init__(self, path, example_path):
        self.path = Path(path)
        self.example_path = Path(example_path)
        result = load_config(self.path, self.example_path)
        self.config = result.config
        self.error = result.error
        self.warnings = result.warnings
        self.can_save = result.can_save
        self.created_from_example = result.created_from_example
        self._mtime = self._disk_mtime()

    def _disk_mtime(self) -> int | None:
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return None

    def changed_on_disk(self) -> bool:
        return self._disk_mtime() != self._mtime

    def save(self) -> bool:
        if not self.can_save or self.changed_on_disk():
            return False
        save_config(self.config, self.path)
        self._mtime = self._disk_mtime()
        return True

    def reload_if_changed(self) -> str:
        """Re-read config.json after an external edit: "unchanged", "reloaded" or "error" (old config kept)."""
        if not self.changed_on_disk():
            return "unchanged"
        self._mtime = self._disk_mtime()
        result = load_config(self.path, self.example_path)
        if result.error:
            self.error = result.error
            self.can_save = False
            return "error"
        self.config = result.config
        self.error = None
        self.warnings = result.warnings
        self.can_save = True
        return "reloaded"


def ordered_targets(config: AppConfig, names) -> list[Environment]:
    """Environments whose names are in `names`, in config order (never in `names` order)."""
    wanted = {_key(n) for n in names}
    return [e for e in config.environments if _key(e.name) in wanted]


def set_members(config: AppConfig, set_name: str) -> list[str]:
    return [e.name for e in ordered_targets(config, config.sets.get(set_name, []))]


def validate_env_name(config: AppConfig, name: str, exclude: str | None = None) -> None:
    if not name.strip():
        raise ConfigError("environment name is empty")
    existing = find_environment(config, name)
    if existing and (exclude is None or _key(existing.name) != _key(exclude)):
        raise ConfigError(f"environment '{existing.name}' already exists")


def _rename_refs(config: AppConfig, old: str, new: str | None) -> None:
    """Point set and selection entries for `old` at `new`; drop them when `new` is None."""
    k = _key(old)

    def fix(names: list[str]) -> list[str]:
        return [
            (new if _key(n) == k else n)
            for n in names
            if not (_key(n) == k and new is None)
        ]

    config.sets = {s: fix(m) for s, m in config.sets.items()}
    config.last_selected = fix(config.last_selected)


def group_label(group: str) -> str:
    return group or UNGROUPED_LABEL


def group_order(config: AppConfig) -> list[str]:
    """Groups in display/run order: where each first appears in the environment list."""
    order: list[str] = []
    for e in config.environments:
        if e.group not in order:
            order.append(e.group)
    return order


def normalize_groups(config: AppConfig) -> None:
    """Keep each group's environments together as one block (stable)."""
    order = group_order(config)
    config.environments.sort(key=lambda e: order.index(e.group))


def group_members(config: AppConfig, group: str) -> list[str]:
    return [e.name for e in config.environments if e.group == group]


def target_groups(envs: list[Environment]) -> list[str]:
    groups: list[str] = []
    for e in envs:
        if e.group not in groups:
            groups.append(e.group)
    return groups


def _insert_in_group(config: AppConfig, env: Environment) -> None:
    """Add at the end of the environment's group block (a new group goes last)."""
    last = max((i for i, e in enumerate(config.environments) if e.group == env.group), default=None)
    if last is None:
        config.environments.append(env)
    else:
        config.environments.insert(last + 1, env)


def set_engine(config: AppConfig, set_name: str) -> str | None:
    """The one engine of a set's existing members; None when the set is empty or mixes engines."""
    engines = {e.engine for e in ordered_targets(config, config.sets.get(set_name, []))}
    return engines.pop() if len(engines) == 1 else None


def group_engine(config: AppConfig, group: str, exclude: str | None = None) -> str | None:
    """The engine of a named group (ignoring `exclude`), or None for an empty or ungrouped one."""
    if not group:
        return None
    for e in config.environments:
        if e.group == group and (exclude is None or _key(e.name) != _key(exclude)):
            return e.engine
    return None


def check_group_engine(config: AppConfig, env: Environment, exclude: str | None = None) -> None:
    engine = group_engine(config, env.group, exclude)
    if engine is not None and engine != env.engine:
        raise ConfigError(
            f"group '{env.group}' holds {_ENGINE_LABEL[engine]} environments: choose another group for "
            f"a {_ENGINE_LABEL[env.engine]} environment"
        )


def add_environment(config: AppConfig, env: Environment, after: str | None = None) -> None:
    """Add at the end of its group, or right after `after` when that environment is in the same group."""
    validate_env_name(config, env.name)
    check_group_engine(config, env)
    source = next((i for i, e in enumerate(config.environments)
                   if after is not None and _key(e.name) == _key(after) and e.group == env.group), None)
    if source is None:
        _insert_in_group(config, env)
    else:
        config.environments.insert(source + 1, env)


def clone_name(config: AppConfig, name: str) -> str:
    """A free name for a copy of `name`: "QA (copy)", then "QA (copy 2)", "QA (copy 3)", …"""
    taken = {_key(e.name) for e in config.environments}
    candidate, n = f"{name} (copy)", 2
    while _key(candidate) in taken:
        candidate, n = f"{name} (copy {n})", n + 1
    return candidate


def replace_environment(config: AppConfig, old_name: str, env: Environment) -> None:
    validate_env_name(config, env.name, exclude=old_name)
    check_group_engine(config, env, exclude=old_name)
    for i, e in enumerate(config.environments):
        if _key(e.name) == _key(old_name):
            if e.group == env.group:
                config.environments[i] = env
            else:
                del config.environments[i]
                _insert_in_group(config, env)
            break
    else:
        raise ConfigError(f"environment '{old_name}' not found")
    _rename_refs(config, old_name, env.name)


def check_new_group_name(name: str, existing: list[str]) -> str:
    """A new group name: not empty, not the "(Ungrouped)" label, not an existing group (any case)."""
    new = name.strip()
    if not new:
        raise ConfigError("group name is empty")
    if _key(new) == _key(UNGROUPED_LABEL):
        raise ConfigError(f"'{UNGROUPED_LABEL}' is reserved")
    for group in existing:
        if _key(group) == _key(new):
            raise ConfigError(f"group '{group}' already exists")
    return new


def validate_group_name(config: AppConfig, name: str) -> str:
    return check_new_group_name(name, [g for g in group_order(config) if g])


def move_group(config: AppConfig, group: str, delta: int, engine: str | None = None) -> None:
    """Swap the group's block with the next group in that direction (with members of `engine`, if given)."""
    order = group_order(config)
    if group not in order:
        return
    i = order.index(group)
    j = i + delta

    def shown(g: str) -> bool:
        return engine is None or any(e.group == g and e.engine == engine for e in config.environments)

    while 0 <= j < len(order) and not shown(order[j]):
        j += delta
    if 0 <= j < len(order):
        order[i], order[j] = order[j], order[i]
        config.environments.sort(key=lambda e: order.index(e.group))


def rename_group(config: AppConfig, old: str, new: str) -> None:
    new = new.strip()
    if not new:
        raise ConfigError("group name is empty")
    target, source = group_engine(config, new), group_engine(config, old)
    if target is not None and source is not None and target != source and new != old:
        raise ConfigError(
            f"group '{new}' holds {_ENGINE_LABEL[target]} environments: it cannot take "
            f"{_ENGINE_LABEL[source]} environments from '{old}'"
        )
    for e in config.environments:
        if e.group == old:
            e.group = new
    normalize_groups(config)
    collapsed = [new if g == old else g for g in config.collapsed_groups]
    config.collapsed_groups = list(dict.fromkeys(collapsed))


def dissolve_group(config: AppConfig, group: str) -> None:
    for e in config.environments:
        if e.group == group:
            e.group = ""
    normalize_groups(config)
    config.collapsed_groups = [g for g in config.collapsed_groups if g != group]


def remove_environment(config: AppConfig, name: str) -> None:
    config.environments = [e for e in config.environments if _key(e.name) != _key(name)]
    _rename_refs(config, name, None)


def move_environment(config: AppConfig, name: str, delta: int, engine: str | None = None) -> None:
    """Swap with the next environment of the same group (and, if given, the same engine) in that direction."""
    envs = config.environments
    idx = next((i for i, e in enumerate(envs) if _key(e.name) == _key(name)), None)
    if idx is None:
        return
    group = envs[idx].group
    new = idx + delta
    while engine is not None and 0 <= new < len(envs) and envs[new].group == group and envs[new].engine != engine:
        new += delta  # hidden on this tab: step over it
    if 0 <= new < len(envs) and envs[new].group == group:  # stay inside the group
        envs[idx], envs[new] = envs[new], envs[idx]
