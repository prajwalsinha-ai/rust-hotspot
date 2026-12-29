"""Record real calls to a function, with a held-out slice.

Every Nth call (5th by default) is marked held out. The brief handed to
whoever or whatever writes the port never contains held-out calls, so the
port cannot be tuned to the exact test set. Verification still runs on
every call, held-out included.
"""
import functools
import json
from pathlib import Path

RECORDS = "hotspot-records.json"


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return repr(value)


class Recorder:
    """Wrap a function and capture real calls. Every Nth is held out."""

    def __init__(self, fn, held_out_every=5, record_exceptions=True):
        if held_out_every < 2:
            raise ValueError("held_out_every must be at least 2")
        functools.wraps(fn)(self)
        self.fn = fn
        self.calls = []
        self.held_out_every = held_out_every
        self.record_exceptions = record_exceptions

    def __call__(self, *args, **kwargs):
        held_out = (len(self.calls) + 1) % self.held_out_every == 0
        try:
            result = self.fn(*args, **kwargs)
        except Exception as exc:
            if self.record_exceptions:
                self.calls.append({
                    "args": [_jsonable(a) for a in args],
                    "kwargs": {k: _jsonable(v) for k, v in kwargs.items()},
                    "result": None,
                    "error": f"{type(exc).__name__}: {exc}",
                    "held_out": held_out,
                })
            raise
        self.calls.append({
            "args": [_jsonable(a) for a in args],
            "kwargs": {k: _jsonable(v) for k, v in kwargs.items()},
            "result": _jsonable(result),
            "held_out": held_out,
        })
        return result

    @property
    def held_out_count(self):
        return sum(1 for c in self.calls if c["held_out"])

    @property
    def visible_calls(self):
        return [c for c in self.calls if not c["held_out"]]

    def stats(self):
        return {
            "function": self.fn.__name__,
            "calls": len(self.calls),
            "held_out": self.held_out_count,
            "visible": len(self.calls) - self.held_out_count,
            "errors": sum(1 for c in self.calls if c.get("error")),
            "unique_arg_sets": len({json.dumps([c["args"], c["kwargs"]],
                                               sort_keys=True, default=str)
                                    for c in self.calls}),
        }

    def to_dict(self):
        return {"function": self.fn.__name__, "calls": self.calls,
                "held_out_count": self.held_out_count,
                "held_out_every": self.held_out_every}

    def save(self, path=RECORDS):
        data = self.to_dict()
        Path(path).write_text(json.dumps(data, indent=2, default=str),
                              encoding="utf-8")
        return data

    def brief(self):
        """What a porting agent may see. Held-out calls are never included."""
        return {"function": self.fn.__name__,
                "visible_calls": self.visible_calls,
                "held_out_hidden": self.held_out_count}


def load_records(path=RECORDS):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if "calls" not in data:
        raise ValueError(f"{path} is not a hotspot records file")
    return data


def record_calls(fn, arg_tuples, held_out_every=5):
    """Convenience: run fn over a list of arg tuples and record them."""
    rec = Recorder(fn, held_out_every=held_out_every)
    for args in arg_tuples:
        if isinstance(args, tuple):
            rec(*args)
        else:
            rec(args)
    return rec
