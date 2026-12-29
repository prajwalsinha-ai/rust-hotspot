"""Per-function toggle registry.

State lives in one JSON file (hotspot.json by default). Each function is
switched on or off independently, so the rest of the app is untouched.
Switching on can be gated on a passing verify report: if the report is
missing or has mismatches, the registry refuses.
"""
import json
from pathlib import Path

from .errors import VerifyError

CONFIG = "hotspot.json"


class ToggleRegistry:
    def __init__(self, config_path=CONFIG):
        self.config_path = Path(config_path)
        self._data = {"functions": {}}
        if self.config_path.exists():
            try:
                loaded = json.loads(self.config_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise VerifyError(f"{config_path} is not valid JSON: {exc}")
            if isinstance(loaded, dict):
                self._data = loaded
                self._data.setdefault("functions", {})

    def _save(self):
        self.config_path.write_text(json.dumps(self._data, indent=2),
                                    encoding="utf-8")
        return self._data

    def is_enabled(self, name):
        return bool(self._data["functions"].get(name, {}).get("fast_enabled"))

    def set(self, name, enabled, verify_report=None, require_verify=False):
        if enabled and require_verify:
            if not verify_report or not verify_report.get("switch_on_allowed"):
                raise VerifyError(
                    f"refusing to switch on {name}: verify has not passed "
                    "on every recorded call, held-out included")
        entry = {"fast_enabled": bool(enabled)}
        if verify_report:
            entry["verified_calls"] = verify_report.get("calls_checked")
            entry["verified_held_out"] = verify_report.get("held_out_checked")
        self._data["functions"][name] = entry
        return self._save()

    def enable(self, name, verify_report=None, require_verify=False):
        return self.set(name, True, verify_report, require_verify)

    def disable(self, name):
        return self.set(name, False)

    def remove(self, name):
        self._data["functions"].pop(name, None)
        return self._save()

    def list(self):
        return {name: dict(entry)
                for name, entry in sorted(self._data["functions"].items())}

    def choose(self, name, original, fast):
        """Return the fast callable if toggled on, else the original."""
        return fast if self.is_enabled(name) else original

    def dispatch(self, name, original, fast):
        """Return a callable that checks the toggle on every call."""
        def run(*args, **kwargs):
            # re-read so a toggle from another process takes effect
            fresh = ToggleRegistry(self.config_path)
            fn = fast if fresh.is_enabled(name) else original
            return fn(*args, **kwargs)
        run.__name__ = name
        return run


def toggle(name, enabled, config_path=CONFIG, verify_report=None,
           require_verify=False):
    return ToggleRegistry(config_path).set(name, enabled, verify_report,
                                           require_verify)


def is_enabled(name, config_path=CONFIG):
    if not Path(config_path).exists():
        return False
    return ToggleRegistry(config_path).is_enabled(name)
