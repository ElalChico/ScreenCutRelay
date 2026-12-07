import json
import os
from pathlib import Path
from copy import deepcopy

CONFIG_DIR = Path(__file__).parent
CONFIG_PATH = CONFIG_DIR / "config.json"
DEFAULT_PATH = CONFIG_DIR / "config.example.json"

_DEFAULTS = None
_USER_CONFIG = None

DEFAULTS = {
    "firebase": {
        "databaseURL": "https://chesstransmitter-default-rtdb.firebaseio.com",
        "gameId": "partida_principal"
    },
    "video": {
        "mode": "mobile",
        "adbPath": "adb.exe",
        "scrcpyPath": "scrcpy.exe"
    },
    "display": {
        "mode": "video",
        "boardTheme": "classic",
        "fontSize": 32,
        "clockFontSize": 32,
        "pgnFontSize": 12,
        "pgnHistFontSize": 10
    },
    "names": {
        "presetIndex": 3
    },
    "game": {
        "timeMinutes": 10,
        "clocksVisible": True,
        "autoDeleteDays": 2
    },
    "pgn": {
        "captureMethod": "adb",
        "fontSize": 12
    },
    "b3": {
        "relayUrl": "ws://127.0.0.1:5892",
        "streamId": "SCREENCUT",
        "password": ""
    }
}


def deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base, returning new dict."""
    result = deepcopy(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = deepcopy(value)
    return result


def load_defaults() -> dict:
    """Load defaults from config.example.json or use built-in defaults."""
    global _DEFAULTS
    if _DEFAULTS is not None:
        return _DEFAULTS
    if DEFAULT_PATH.exists():
        try:
            with open(DEFAULT_PATH, 'r', encoding='utf-8') as f:
                _DEFAULTS = json.load(f)
        except Exception:
            _DEFAULTS = DEFAULTS
    else:
        _DEFAULTS = DEFAULTS
    return _DEFAULTS


def load_user_config() -> dict:
    """Load user config from config.json."""
    global _USER_CONFIG
    if _USER_CONFIG is not None:
        return _USER_CONFIG
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
                _USER_CONFIG = json.load(f)
        except Exception:
            _USER_CONFIG = {}
    else:
        _USER_CONFIG = {}
    return _USER_CONFIG


def get_config() -> dict:
    """Get merged config: defaults merged with user config."""
    defaults = load_defaults()
    user = load_user_config()
    return deep_merge(defaults, user)


def get(path: str, default=None):
    """Get config value by dot-path (e.g., 'firebase.databaseURL')."""
    config = get_config()
    keys = path.split('.')
    current = get_config()
    for key in keys:
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return default
    return current


def set_config(path: str, value):
    """Set config value by dot-path and save to config.json."""
    user = load_user_config()
    keys = path.split('.')
    current = user
    for key in keys[:-1]:
        if key not in current or not isinstance(current[key], dict):
            current[key] = {}
        current = current[key]
    current[keys[-1]] = value
    save_user_config(user)


def save_user_config(cfg: dict):
    """Save user config to config.json."""
    global _USER_CONFIG
    _USER_CONFIG = cfg
    try:
        with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[CONFIG] Error saving config: {e}")


def reset_config():
    """Reset user config to defaults."""
    global _USER_CONFIG
    _USER_CONFIG = {}
    if CONFIG_PATH.exists():
        CONFIG_PATH.unlink()


def get_all() -> dict:
    """Get full merged config dict."""
    return get_config()