# utils/product_map_store.py
import json
from pathlib import Path
from threading import Lock
from utils.path_utils import get_map_path

DEFAULT_MAP = {
    "1205-81324": {"规格": "DDR5 EC8 64G 2R4 6400", "颗粒料号": "1309-00025（非JG）", "PCB料号": "1501-20276"},
    "1205-81398": {"规格": "DDR5 EC8 64G 2R4 6400", "颗粒料号": "1309-00053（JG）",   "PCB料号": "1501-20276"},
    "1205-81397": {"规格": "DDR5 EC8 32G 2R8 6400", "颗粒料号": "1309-00075",         "PCB料号": "1501-20268"},
    "1205-81621": {"规格": "DDR5 EC8 32G 2R8 5600", "颗粒料号": "1309-20066",         "PCB料号": "1501-20184"},
    "1205-81632": {"规格": "DDR5 EC8 64G 2R4 6400", "颗粒料号": "1309-00025（LX）",   "PCB料号": "1501-20276"},
    "1205-81323": {"规格": "DDR5 EC8 64G 2R4 6400", "颗粒料号": "1309-00025（KT）",   "PCB料号": "1501-20276"},
    "1205-81492": {"规格": "DDR5 EC8 32G 2R8 5600", "颗粒料号": "1309-00061",         "PCB料号": "1501-20184"},
    "1205-81525": {"规格": "DDR5 EC8 96G 2R4 5600", "颗粒料号": "1309-20134",         "PCB料号": "1501-20172"},
    "1205-81357": {"规格": "DDR4 2R8 16G 2666",     "颗粒料号": "1308-00276",         "PCB料号": "1501-20113"},
    "1205-81024": {"规格": "DDR4 2R8 16G 2666",     "颗粒料号": "1308-00276",         "PCB料号": "1501-20113"},
}

_LOCK = Lock()


def _default_path() -> Path:
    return get_map_path()


def _norm_value(v) -> dict:
    if isinstance(v, dict):
        return {
            "规格": str(v.get("规格", "")).strip(),
            "颗粒料号": str(v.get("颗粒料号", "")).strip(),
            "PCB料号": str(v.get("PCB料号", "")).strip(),
        }
    if isinstance(v, (list, tuple)) and len(v) >= 3:
        return {"规格": str(v[0]).strip(),
                "颗粒料号": str(v[1]).strip(),
                "PCB料号": str(v[2]).strip()}
    return {"规格": "", "颗粒料号": "", "PCB料号": ""}


def load_map(json_path: Path | None = None) -> dict:
    path = Path(json_path) if json_path else _default_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        if not path.exists():
            path.write_text(json.dumps(DEFAULT_MAP, ensure_ascii=False, indent=2),
                            encoding="utf-8")
            return {k: _norm_value(v) for k, v in DEFAULT_MAP.items()}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("JSON 根节点必须是对象")
            return {str(k).strip(): _norm_value(v) for k, v in data.items()
                    if str(k).strip()}
        except Exception:
            bad = path.with_suffix(".bad.json")
            try:
                path.replace(bad)
            except Exception:
                pass
            path.write_text(json.dumps(DEFAULT_MAP, ensure_ascii=False, indent=2),
                            encoding="utf-8")
            return {k: _norm_value(v) for k, v in DEFAULT_MAP.items()}


def save_map(mapping: dict, json_path: Path | None = None):
    path = Path(json_path) if json_path else _default_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    norm = {}
    for k, v in mapping.items():
        k = str(k).strip()
        if k:
            norm[k] = _norm_value(v)
    with _LOCK:
        path.write_text(json.dumps(norm, ensure_ascii=False, indent=2),
                        encoding="utf-8")


def add_or_update(mapping: dict, code: str, spec: str,
                  particle: str, pcb: str) -> dict:
    code = str(code).strip()
    if not code:
        raise ValueError("料号不能为空")
    mapping[code] = {"规格": str(spec).strip(),
                     "颗粒料号": str(particle).strip(),
                     "PCB料号": str(pcb).strip()}
    save_map(mapping)
    return mapping


def delete(mapping: dict, code: str) -> dict:
    mapping.pop(str(code).strip(), None)
    save_map(mapping)   # 硬删除：直接重写 JSON
    return mapping