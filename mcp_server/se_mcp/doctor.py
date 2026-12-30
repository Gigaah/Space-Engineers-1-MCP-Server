"""Diagnostic CLI (`se-mcp-doctor`) for Space Engineers 1 MCP Server."""

from __future__ import annotations

import json
import sys

from .bridge_client import SpaceEngineersBridgeClient
from .catalog import SpaceEngineersCatalog
from .config import CONFIG_PATH, PROJECT_ROOT, load_or_create_config


def main() -> int:
    cfg = load_or_create_config()
    cat = SpaceEngineersCatalog(cfg)
    cat.ensure_loaded()
    bridge = SpaceEngineersBridgeClient(cfg)

    saved_bps: list[str] = []
    if cfg.local_blueprints_path.exists():
        saved_bps = sorted(
            d.name for d in cfg.local_blueprints_path.iterdir() if d.is_dir() and (d / "bp.sbc").exists()
        )

    dll_path = PROJECT_ROOT / "bridge_plugin" / "bin" / "Release" / "SpaceEngineersMcpBridge.dll"
    report = {
        "python_version": sys.version,
        "config_path": str(CONFIG_PATH),
        "se_install_dir": cfg.se_install_dir,
        "se_appdata_dir": cfg.se_appdata_dir,
        "bridge_url": cfg.bridge_url,
        "bridge_currently_online": bridge.is_connected(),
        "bridge_dll_compiled": dll_path.is_file(),
        "bridge_dll_path": str(dll_path),
        "catalog_blocks_indexed": len(cat.blocks_by_key),
        "catalog_components_indexed": len(cat.components),
        "installed_dlcs": [
            {"subtype_id": d.subtype_id, "app_id": d.app_id, "display_name": d.display_name}
            for d in cat.dlcs.values()
            if d.is_installed
        ],
        "local_blueprints_count": len(saved_bps),
        "sample_local_blueprints": saved_bps[:10],
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
