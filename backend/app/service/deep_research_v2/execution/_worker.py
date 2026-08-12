"""Internal worker entry point for :mod:`sandbox_runner`.

The trusted parent launches this file in a fresh interpreter.  Do not import it
inside the FastAPI process: only this process may call ``exec`` on model code.
"""

from __future__ import annotations

import argparse
import builtins
import json
import os
import resource
import sys
from typing import Any, Dict


ALLOWED_BASE_MODULES = frozenset(
    {
        "pandas",
        "numpy",
        "matplotlib",
        "seaborn",
        "datetime",
        "math",
        "statistics",
        "json",
        "collections",
        "re",
        # Legacy compatibility with the former CodeWizard runtime.
        "wordcloud",
        "jieba",
    }
)

_MAX_ERROR_CHARS = 4000


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--result-fd", type=int, required=True)
    parser.add_argument("--memory-mb", type=int, required=True)
    parser.add_argument("--cpu-seconds", type=int, required=True)
    return parser.parse_args()


def _apply_resource_limits(memory_mb: int, cpu_seconds: int) -> None:
    memory_bytes = memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    resource.setrlimit(
        resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1)
    )
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _optional_import(name: str) -> Any:
    try:
        return builtins.__import__(name, fromlist=("*",))
    except ImportError:
        return None


def _restricted_globals() -> Dict[str, Any]:
    original_import = builtins.__import__

    def safe_import(
        name: str,
        globals: Any = None,
        locals: Any = None,
        fromlist: Any = (),
        level: int = 0,
    ) -> Any:
        if level:
            raise ImportError("Relative imports are not allowed in sandbox")
        if name.split(".", 1)[0] not in ALLOWED_BASE_MODULES:
            raise ImportError(f"Import of '{name}' is not allowed in sandbox")
        return original_import(name, globals, locals, fromlist, level)

    def disabled_open(*_args: Any, **_kwargs: Any) -> Any:
        raise PermissionError("open() is disabled in sandbox")

    def disabled_input(*_args: Any, **_kwargs: Any) -> str:
        raise EOFError("input() is disabled in sandbox")

    restricted_builtins = {
        "__import__": safe_import,
        "print": print,
        "len": len,
        "range": range,
        "enumerate": enumerate,
        "zip": zip,
        "map": map,
        "filter": filter,
        "sorted": sorted,
        "sum": sum,
        "min": min,
        "max": max,
        "abs": abs,
        "round": round,
        "int": int,
        "float": float,
        "str": str,
        "list": list,
        "dict": dict,
        "tuple": tuple,
        "set": set,
        "bool": bool,
        "True": True,
        "False": False,
        "None": None,
        "isinstance": isinstance,
        "type": type,
        "getattr": getattr,
        "setattr": setattr,
        "hasattr": hasattr,
        "callable": callable,
        "iter": iter,
        "next": next,
        "reversed": reversed,
        "slice": slice,
        "all": all,
        "any": any,
        "chr": chr,
        "ord": ord,
        "hex": hex,
        "bin": bin,
        "oct": oct,
        "pow": pow,
        "divmod": divmod,
        "format": format,
        "repr": repr,
        "hash": hash,
        "id": id,
        "input": disabled_input,
        "open": disabled_open,
    }

    pandas = _optional_import("pandas")
    numpy = _optional_import("numpy")
    matplotlib = _optional_import("matplotlib")
    pyplot = None
    if matplotlib is not None:
        matplotlib.use("Agg")
        pyplot = _optional_import("matplotlib.pyplot")

    return {
        "__builtins__": restricted_builtins,
        "pd": pandas,
        "np": numpy,
        "plt": pyplot,
        "sns": _optional_import("seaborn"),
        "pandas": pandas,
        "numpy": numpy,
        "matplotlib": matplotlib,
        "datetime": _optional_import("datetime"),
        "math": _optional_import("math"),
        "statistics": _optional_import("statistics"),
        "json": _optional_import("json"),
        "collections": _optional_import("collections"),
        "re": _optional_import("re"),
    }


def _execute(code: str, memory_mb: int, cpu_seconds: int) -> Dict[str, Any]:
    try:
        globals_for_exec = _restricted_globals()
        # Limits are applied after the compatibility libraries are initialized,
        # so their one-time loader cost does not make ordinary analysis fail.
        _apply_resource_limits(memory_mb, cpu_seconds)
        compiled = compile(code, "<sandbox>", "exec")
        exec(compiled, globals_for_exec)
        return {"success": True, "error": None}
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        return {"success": False, "error": error[:_MAX_ERROR_CHARS]}


def _write_result(result_fd: int, result: Dict[str, Any]) -> None:
    payload = json.dumps(result, ensure_ascii=False).encode("utf-8")
    view = memoryview(payload)
    while view:
        written = os.write(result_fd, view)
        view = view[written:]
    os.close(result_fd)


def main() -> None:
    args = _parse_args()
    code = sys.stdin.read()
    if not code:
        _write_result(
            args.result_fd,
            {"success": False, "error": "Sandbox worker received no code"},
        )
        return
    _write_result(
        args.result_fd,
        _execute(code, args.memory_mb, args.cpu_seconds),
    )


if __name__ == "__main__":
    main()
