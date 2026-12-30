# utils/app_config.py
"""全局配置：数据目录等"""
import json
from pathlib import Path
from utils.path_utils import get_config_path, get_app_dir


def load_config() -> dict:
    p = get_config_path()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(cfg: dict):
    get_config_path().write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def get_default_data_dir() -> Path:
    """默认数据目录：<程序目录>/数据（仅用于提示展示，不自动创建）"""
    return get_app_dir() / "数据"


def get_data_dir() -> Path | None:
    """
    用户选过的目录；没选过返回 None。
    不再自动创建默认目录，由界面引导用户选择。
    """
    d = load_config().get("data_dir")
    if d and Path(d).exists():
        return Path(d)
    return None


def set_data_dir(path: Path):
    cfg = load_config()
    cfg["data_dir"] = str(path)
    save_config(cfg)