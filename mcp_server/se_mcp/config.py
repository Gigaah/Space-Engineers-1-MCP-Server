"""Configuration, path discovery, and installed-DLC detection for Space Engineers 1."""

from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = Path(os.environ.get("SE_MCP_CONFIG") or (PROJECT_ROOT / "config.json"))
DLC_CACHE_PATH = CONFIG_PATH.parent / ".dlc_cache.json"
MOD_CACHE_PATH = CONFIG_PATH.parent / ".mod_blocks_cache.json"

DEFAULT_STEAM_DIRS = [
    Path(r"C:\Program Files (x86)\Steam"),
    Path(r"C:\Program Files\Steam"),
    Path(r"D:\SteamLibrary"),
    Path(r"E:\SteamLibrary"),
]


def _discover_se_install_dir() -> Optional[Path]:
    env_dir = os.environ.get("SE_INSTALL_DIR")
    if env_dir and Path(env_dir).exists():
        return Path(env_dir)

    for base in DEFAULT_STEAM_DIRS:
        candidate = base / "steamapps" / "common" / "SpaceEngineers"
        if (candidate / "Bin64" / "SpaceEngineers.exe").exists():
            return candidate
        direct = base / "common" / "SpaceEngineers"
        if (direct / "Bin64" / "SpaceEngineers.exe").exists():
            return direct
    return None


def _discover_se_appdata_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "SpaceEngineers"
    return Path.home() / "AppData" / "Roaming" / "SpaceEngineers"


def _discover_steam_appmanifest(se_install_dir: Optional[Path]) -> Optional[Path]:
    if se_install_dir:
        # .../steamapps/common/SpaceEngineers -> .../steamapps/appmanifest_244850.acf
        steamapps = se_install_dir.parent.parent
        manifest = steamapps / "appmanifest_244850.acf"
        if manifest.exists():
            return manifest
    for base in DEFAULT_STEAM_DIRS:
        manifest = base / "steamapps" / "appmanifest_244850.acf"
        if manifest.exists():
            return manifest
    return None


@dataclass
class ServerConfig:
    bridge_host: str = "127.0.0.1"
    bridge_port: int = 18765
    auth_token: str = ""
    allow_unsafe_eval: bool = False
    se_install_dir: str = ""
    se_appdata_dir: str = ""
    extra_owned_dlc_subtypes: List[str] = field(default_factory=list)

    @property
    def install_path(self) -> Path:
        return Path(self.se_install_dir)

    @property
    def content_data_path(self) -> Path:
        return self.install_path / "Content" / "Data"

    @property
    def bin64_path(self) -> Path:
        return self.install_path / "Bin64"

    @property
    def appdata_path(self) -> Path:
        return Path(self.se_appdata_dir)

    @property
    def local_blueprints_path(self) -> Path:
        p = self.appdata_path / "Blueprints" / "local"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def bridge_url(self) -> str:
        return f"http://{self.bridge_host}:{self.bridge_port}"


def load_or_create_config(config_path: Path = CONFIG_PATH) -> ServerConfig:
    se_dir = _discover_se_install_dir()
    appdata_dir = _discover_se_appdata_dir()

    if config_path.exists():
        raw = json.loads(config_path.read_text(encoding="utf-8-sig"))
        env_port = os.environ.get("SE_BRIDGE_PORT")
        env_se_dir = os.environ.get("SE_INSTALL_DIR")
        cfg = ServerConfig(
            bridge_host=raw.get("bridge_host", "127.0.0.1"),
            bridge_port=int(env_port) if env_port else int(raw.get("bridge_port", 18765)),
            auth_token=raw.get("auth_token") or secrets.token_urlsafe(32),
            allow_unsafe_eval=bool(raw.get("allow_unsafe_eval", False)),
            se_install_dir=env_se_dir or raw.get("se_install_dir") or (str(se_dir) if se_dir else ""),
            se_appdata_dir=os.environ.get("SE_APPDATA_DIR") or raw.get("se_appdata_dir") or str(appdata_dir),
            extra_owned_dlc_subtypes=list(raw.get("extra_owned_dlc_subtypes", [])),
        )
        if not raw.get("auth_token"):
            save_config(cfg, config_path)
        return cfg

    cfg = ServerConfig(
        bridge_host="127.0.0.1",
        bridge_port=18765,
        auth_token=secrets.token_urlsafe(32),
        allow_unsafe_eval=False,
        se_install_dir=str(se_dir) if se_dir else "",
        se_appdata_dir=str(appdata_dir),
        extra_owned_dlc_subtypes=[],
    )
    save_config(cfg, config_path)
    return cfg


def save_config(cfg: ServerConfig, config_path: Path = CONFIG_PATH) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "bridge_host": cfg.bridge_host,
        "bridge_port": cfg.bridge_port,
        "auth_token": cfg.auth_token,
        "allow_unsafe_eval": cfg.allow_unsafe_eval,
        "se_install_dir": cfg.se_install_dir,
        "se_appdata_dir": cfg.se_appdata_dir,
        "extra_owned_dlc_subtypes": cfg.extra_owned_dlc_subtypes,
    }
    config_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def detect_installed_dlc_app_ids(cfg: ServerConfig) -> Dict[str, Set[int]]:
    """Detect installed/owned DLC Steam AppIDs from all reliable local sources.

    Returns a dictionary mapping source_name -> set of integer AppIDs:
      - 'live_cache': cached from MyAPIGateway.DLC during the most recent live game bridge connection
      - 'se_log': parsed from Space Engineers' latest startup log (Steamworks DLC verification output)
      - 'steam_manifest': parsed from Steam's appmanifest_244850.acf InstalledDepots dlcappid entries
    """
    sources: Dict[str, Set[int]] = {
        "live_cache": set(),
        "se_log": set(),
        "steam_manifest": set(),
    }

    # 1. Live bridge cache (most authoritative when game has connected)
    if DLC_CACHE_PATH.exists():
        try:
            cache_data = json.loads(DLC_CACHE_PATH.read_text(encoding="utf-8"))
            for app_id in cache_data.get("owned_app_ids", []):
                sources["live_cache"].add(int(app_id))
        except Exception:
            pass

    # 2. Space Engineers startup log (SpaceEngineers_*.log or SpaceEngineers.log)
    # SE logs each owned/installed Steam DLC after MySandboxGame.LoadData() - END as:
    # "Thread:   1 ->     Heavy Industry (1676100)"
    appdata = cfg.appdata_path
    if appdata.exists():
        logs = sorted(
            appdata.glob("SpaceEngineers*.log"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        # Inspect the most recent valid startup log that reached MySandboxGame.LoadData() - END
        dlc_line_re = re.compile(r"Thread:\s+\d+\s+->\s{4,8}([A-Za-z0-9 '&:\-]+)\s+\((\d{6,9})\)\s*$")
        for log_file in logs[:5]:
            try:
                text = log_file.read_text(encoding="utf-8", errors="ignore")
                if "MySandboxGame.LoadData() - END" not in text:
                    continue
                after_load = text.split("MySandboxGame.LoadData() - END", 1)[1]
                header_window = after_load.split("MySandboxGame.Initialize() - END", 1)[0]
                for line in header_window.splitlines():
                    m = dlc_line_re.search(line)
                    if m:
                        sources["se_log"].add(int(m.group(2)))
                break
            except Exception:
                continue

    # 3. Steam appmanifest_244850.acf
    manifest = _discover_steam_appmanifest(cfg.install_path if cfg.se_install_dir else None)
    if manifest and manifest.exists():
        try:
            content = manifest.read_text(encoding="utf-8", errors="ignore")
            for m in re.finditer(r'"dlcappid"\s+"(\d+)"', content):
                sources["steam_manifest"].add(int(m.group(1)))
        except Exception:
            pass

    return sources


def save_live_dlc_cache(owned_app_ids: List[int], owned_subtypes: List[str]) -> None:
    payload = {
        "owned_app_ids": sorted(set(int(x) for x in owned_app_ids)),
        "owned_subtypes": sorted(set(str(x) for x in owned_subtypes)),
    }
    DLC_CACHE_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
