import os
from pathlib import Path
import sys
import json

def getAppDataDir(app_name: str) -> Path:
    match(sys.platform):
        case "win32": base_dir = Path(os.getenv("APPDATA", Path.home() / "AppData" / "Roaming")) # windows
        case "darwin": base_dir = Path.home() / "Library" / "Application Support" # macos
        case _: base_dir = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local" / "share")) # linux
    return (base_dir / app_name).mkdir(parents=True, exist_ok=True) # app dir

# APP DEFAULT SETTINGS
BASE_DIR = Path(__file__).resolve().parents[2] # root
CONFIG_DIR = BASE_DIR / "config"
APP_CONFIG = CONFIG_DIR / "app.json"
USER_OS = os.name.upper()
DATABASE_DIR = getAppDataDir("")