"""Runtime loader for the local Hotone Ampero II Editor algorithm database.

Hotone's v*_alg_data.json is copyrighted by Hotone and is NOT bundled with this
repository. This module automatically locates the highest-version alg_data.json
installed on the user's machine (or via AMPERO_ALG_DB env var).
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


DEFAULT_SEARCH_DIRS = [
    Path(r"C:\Program Files\Hotone\Ampero II\data\flutter_assets\assets\data"),
    Path(r"C:\Program Files (x86)\Hotone\Ampero II\data\flutter_assets\assets\data"),
    Path(r"C:\Program Files\Hotone\Ampero II Stomp\data\flutter_assets\assets\data"),
    Path(r"C:\Program Files\Hotone\Ampero II Stage\data\flutter_assets\assets\data"),
    Path("/Applications/Ampero II.app/Contents/Frameworks/App.framework/Resources/flutter_assets/assets/data"),
]


@dataclass
class ParamSpec:
    id: int
    name: str
    default: float
    min_val: float
    max_val: float
    step: float


@dataclass
class AlgorithmSpec:
    code: int
    name: str
    module: str
    category_index: int
    classify: str = ""
    short_desc: str = ""
    full_desc: str = ""
    params: list[ParamSpec] = field(default_factory=list)

    def param_by_id(self, param_id: int) -> ParamSpec | None:
        for p in self.params:
            if p.id == param_id:
                return p
        return None

    def param_by_name(self, name: str) -> ParamSpec | None:
        target = name.strip().lower()
        for p in self.params:
            if p.name.strip().lower() == target:
                return p
        for p in self.params:
            if target in p.name.strip().lower():
                return p
        return None

    def default_param_array(self, size: int = 25) -> list[float]:
        arr = [0.0] * size
        for p in self.params:
            if 0 <= p.id < size:
                arr[p.id] = p.default
        return arr


def _parse_code(raw: str | int) -> int:
    if isinstance(raw, int):
        return raw
    s = str(raw).strip()
    if s.lower().startswith("0x"):
        return int(s, 16)
    return int(s)


def _parse_float(raw: Any, default: float = 0.0) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def find_alg_db_path(explicit_path: str | Path | None = None) -> Path | None:
    if explicit_path:
        p = Path(explicit_path)
        return p if p.is_file() else None

    env_path = os.environ.get("AMPERO_ALG_DB")
    if env_path:
        p = Path(env_path)
        if p.is_file():
            return p

    candidates: list[Path] = []
    for d in DEFAULT_SEARCH_DIRS:
        if d.is_dir():
            candidates.extend(d.glob("v*_alg_data.json"))

    if not candidates:
        return None

    def _ver_key(p: Path) -> tuple[int, ...]:
        m = re.search(r"v(\d+(?:\.\d+)*)", p.name)
        if not m:
            return (0,)
        return tuple(int(x) for x in m.group(1).split("."))

    candidates.sort(key=_ver_key, reverse=True)
    return candidates[0]


class AlgorithmDB:
    def __init__(self, path: str | Path | None = None):
        self.path: Path | None = find_alg_db_path(path)
        self.by_code: dict[int, AlgorithmSpec] = {}
        self.categories: dict[int, str] = {}
        if self.path:
            self._load(self.path)

    def _load(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        catalog = data["PluginProperties"]["Modules"]["Catalog"]
        for cat in catalog:
            cat_idx = int(cat.get("Index", 0))
            cat_name = str(cat.get("Name", ""))
            self.categories[cat_idx] = cat_name
            raw_algs = cat.get("Alg", [])
            if isinstance(raw_algs, dict):
                raw_algs = [raw_algs]
            for alg in raw_algs:
                if not isinstance(alg, dict):
                    continue
                code = _parse_code(alg["Code"])
                widgets: list[ParamSpec] = []
                raw_widgets = alg.get("Widget", [])
                if isinstance(raw_widgets, dict):
                    raw_widgets = [raw_widgets]
                for w in raw_widgets:
                    if not isinstance(w, dict):
                        continue
                    widgets.append(
                        ParamSpec(
                            id=int(w.get("ID", 0)),
                            name=str(w.get("Name", f"Param {w.get('ID', 0)}")),
                            default=_parse_float(w.get("DefaultValue"), 0.0),
                            min_val=_parse_float(w.get("DisplayMin"), 0.0),
                            max_val=_parse_float(w.get("DisplayMax"), 100.0),
                            step=_parse_float(w.get("Step"), 1.0),
                        )
                    )
                widgets.sort(key=lambda x: x.id)
                spec = AlgorithmSpec(
                    code=code,
                    name=str(alg.get("Name", f"0x{code:08x}")),
                    module=str(alg.get("Module", cat_name)),
                    category_index=cat_idx,
                    classify=str(alg.get("classify", "")),
                    short_desc=str(alg.get("desInforEN", "")),
                    full_desc=str(alg.get("descriptionEN", "")),
                    params=widgets,
                )
                self.by_code[code] = spec

    @property
    def loaded(self) -> bool:
        return len(self.by_code) > 0

    def get(self, code: int) -> AlgorithmSpec | None:
        return self.by_code.get(code)

    def search(
        self,
        query: str = "",
        module: str | None = None,
        limit: int = 25,
    ) -> list[AlgorithmSpec]:
        q = query.strip().lower()
        mod_filter = module.strip().lower() if module else None
        scored: list[tuple[int, AlgorithmSpec]] = []

        for spec in self.by_code.values():
            if mod_filter and spec.module.lower() != mod_filter:
                continue
            if not q:
                scored.append((0, spec))
                continue
            name_l = spec.name.lower()
            short_l = spec.short_desc.lower()
            full_l = spec.full_desc.lower()
            cls_l = spec.classify.lower()
            if name_l == q:
                scored.append((0, spec))
            elif q in name_l:
                scored.append((1, spec))
            elif q in short_l or q in cls_l:
                scored.append((2, spec))
            elif q in full_l:
                scored.append((3, spec))

        scored.sort(key=lambda x: (x[0], x[1].category_index, x[1].name))
        return [s for _, s in scored[:limit]]
