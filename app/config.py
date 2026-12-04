"""Local settings. The trade password is never written here."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "opend_host": "127.0.0.1",
    "opend_port": 11111,
    "encrypt": False,
    "rsa_file": "",
    "ai_base_url": "",
    "ai_key": "",
    "ai_model": "",
    "update_interval_minutes": 15,
    "coverage_start": "",
    "coverage_end": "",
    "daily_loss_limit": 0,
    "up_is_red": True,
    "costs": {
        "hk_commission_rate": 0.0003,
        "hk_min_commission": 3.0,
        "hk_platform": 15.0,
        "hk_stamp_rate": 0.001,
        "hk_slippage_bps": 5,
        "us_per_share": 0.0049,
        "us_min": 0.99,
        "us_platform_per_share": 0.005,
        "us_slippage_bps": 5,
        "other_rate": 0.001,
        "other_slippage_bps": 10,
        "short_borrow_rate": 0.03,
    },
}


class Config:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else ROOT / "config.json"
        self.data = deepcopy(DEFAULTS)
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.save()
            return
        stored = json.loads(self.path.read_text(encoding="utf-8"))
        merged = deepcopy(DEFAULTS)
        for key, value in stored.items():
            if key == "costs" and isinstance(value, dict):
                merged["costs"].update(value)
            elif key in merged:
                merged[key] = value
        self.data = merged

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")

    def update(self, patch: dict) -> None:
        costs = patch.get("costs")
        for key, value in patch.items():
            if key == "costs" or key not in DEFAULTS:
                continue
            if key == "ai_key" and (value is None or value == "" or str(value).startswith("****")):
                continue
            self.data[key] = value
        if isinstance(costs, dict):
            for key, value in costs.items():
                if key in DEFAULTS["costs"] and value is not None:
                    self.data["costs"][key] = float(value)
        self.save()

    def public(self) -> dict:
        out = deepcopy(self.data)
        key = out.get("ai_key") or ""
        out["ai_key_set"] = bool(key)
        out["ai_key_masked"] = ("****" + key[-4:]) if len(key) > 4 else ("" if not key else "****")
        out.pop("ai_key", None)
        return out
