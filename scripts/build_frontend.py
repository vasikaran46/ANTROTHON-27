"""
Cloudflare Pages build script for the ANTROTHON'27 static frontend.

Copies:
- frontend/ -> dist/
- app/static/{css,img,audio,downloads} -> dist/static/{css,img,audio,downloads}
- Generates dist/static/js/runtime-config.js using BACKEND_URL (or API_BASE_URL).
"""

import json
import os
import shutil
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    frontend_dir = root / "frontend"
    dist_dir = root / "dist"
    backend_static_dir = root / "app" / "static"

    if dist_dir.exists():
        shutil.rmtree(dist_dir)

    shutil.copytree(frontend_dir, dist_dir)

    # Sync shared assets from app/static without overwriting frontend/static/js/*
    for asset_subdir in ("css", "img", "audio", "downloads"):
        src = backend_static_dir / asset_subdir
        dst = dist_dir / "static" / asset_subdir
        if src.exists():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)

    default_cf_backend = "https://antrothon.onrender.com" if os.getenv("CF_PAGES") else ""
    api_base_url = (
        os.getenv("BACKEND_URL", "").strip()
        or os.getenv("API_BASE_URL", "").strip()
        or os.getenv("VITE_API_BASE_URL", "").strip()
        or default_cf_backend
    ).rstrip("/")

    runtime_cfg_path = dist_dir / "static" / "js" / "runtime-config.js"
    runtime_cfg_path.parent.mkdir(parents=True, exist_ok=True)
    runtime_payload = json.dumps({"API_BASE_URL": api_base_url}, indent=2)
    runtime_cfg_path.write_text(
        f"window.ANTROTHON_RUNTIME = {runtime_payload};\n",
        encoding="utf-8",
    )

    print(f"[+] Built Cloudflare Pages frontend into: {dist_dir}")
    print(f"[+] Configured API_BASE_URL: {api_base_url or '(same-origin fallback)'}")


if __name__ == "__main__":
    main()
