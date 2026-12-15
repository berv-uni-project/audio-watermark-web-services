"""Static check: Celery tasks and their call sites carry only ``job_id`` and ``owner_id``.

**Validates: Requirements 3.6, 17.9**

The API verifies the token and passes no token, Watermark_Key, or storage path to the Worker. The
check reads the source with :mod:`ast`, so it needs no broker and imports nothing from the packages.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
TASKS_FILE = BACKEND / "worker" / "tasks.py"
SOURCE_DIRS = ("api", "worker")
ALLOWED = {"job_id", "owner_id"}
#: Names that may appear inside an argument expression besides the two identifiers.
ALLOWED_EXPR_NAMES = ALLOWED | {"str"}
#: Task names that take the two identifiers. Any other task must take no arguments.
JOB_TASKS = {"run_embed", "run_extract"}
SEND_METHODS = {"send_task", "delay", "apply_async", "apply", "s", "si", "signature", "subtask"}
TASK_DECORATORS = {"shared_task", "task"}


def _sources() -> list[Path]:
    return sorted(p for d in SOURCE_DIRS for p in (BACKEND / d).rglob("*.py"))


def _decorator_name(node: ast.expr) -> str | None:
    target = node.func if isinstance(node, ast.Call) else node
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return None


def _task_functions(tree: ast.Module) -> list[ast.FunctionDef]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
        and any(_decorator_name(d) in TASK_DECORATORS for d in node.decorator_list)
    ]


def _parameter_names(func: ast.FunctionDef) -> list[str]:
    args = func.args
    assert args.vararg is None and args.kwarg is None, f"{func.name} takes *args or **kwargs"
    names = [a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)]
    if names and names[0] == "self":  # bind=True
        names = names[1:]
    return names


def _task_name(func: ast.FunctionDef) -> str:
    for deco in func.decorator_list:
        if isinstance(deco, ast.Call):
            for kw in deco.keywords:
                if kw.arg == "name" and isinstance(kw.value, ast.Constant):
                    return str(kw.value.value)
    return func.name


def _expression_leaks(expr: ast.expr) -> list[str]:
    """Names, attributes, or string constants in ``expr`` other than the allowed identifiers."""
    leaks: list[str] = []
    for node in ast.walk(expr):
        if isinstance(node, ast.Name) and node.id not in ALLOWED_EXPR_NAMES:
            leaks.append(node.id)
        elif isinstance(node, ast.Attribute) and node.attr not in ALLOWED:
            leaks.append(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value not in ALLOWED:
                leaks.append(repr(node.value))
    return leaks


def _payload_expressions(call: ast.Call, method: str) -> list[ast.expr]:
    """The expressions that become task arguments in a call to ``method``."""
    keyword_values = {kw.arg: kw.value for kw in call.keywords}
    payload: list[ast.expr] = []
    if method == "send_task":  # send_task(name, args, kwargs, ...)
        payload += call.args[1:3]
        payload += [v for k, v in keyword_values.items() if k in {"args", "kwargs"}]
    elif method in {"apply_async", "apply"}:  # apply_async(args, kwargs, ...)
        payload += call.args[:2]
        payload += [v for k, v in keyword_values.items() if k in {"args", "kwargs"}]
    else:  # delay(*args, **kwargs), s(...), si(...), signature(...)
        payload += call.args
        payload += [kw.value for kw in call.keywords]
        for kw in call.keywords:
            if kw.arg is None:
                pytest.fail(f"line {call.lineno}: **kwargs expansion hides the arguments")
            assert kw.arg in ALLOWED, f"line {call.lineno}: keyword {kw.arg!r} is not allowed"
    return payload


def _call_sites() -> list[tuple[Path, ast.Call, str]]:
    sites: list[tuple[Path, ast.Call, str]] = []
    for path in _sources():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in SEND_METHODS:
                    sites.append((path, node, node.func.attr))
    return sites


def test_task_signatures_carry_only_job_id_and_owner_id() -> None:
    """Job tasks take job_id and owner_id; any other task takes nothing."""
    tree = ast.parse(TASKS_FILE.read_text(encoding="utf-8"))
    tasks = {_task_name(f): f for f in _task_functions(tree)}
    assert JOB_TASKS <= set(tasks), "run_embed and run_extract must be Celery tasks"
    for name, func in tasks.items():
        params = _parameter_names(func)
        if name in JOB_TASKS:
            assert params == ["job_id", "owner_id"], f"{name} takes {params}"
        else:
            assert params == [], f"task {name} takes {params}; only the job tasks take arguments"


def test_no_other_task_is_defined_outside_the_tasks_module() -> None:
    """All tasks live in worker/tasks.py."""
    for path in _sources():
        if path == TASKS_FILE:
            continue
        funcs = _task_functions(ast.parse(path.read_text(encoding="utf-8")))
        assert not funcs, f"{path.name} defines Celery tasks outside worker/tasks.py"


def test_call_sites_exist() -> None:
    """The scan finds the API enqueue call, so the other checks are not vacuous."""
    methods = {method for _, _, method in _call_sites()}
    assert "send_task" in methods, "expected the API to enqueue with send_task"


def test_call_sites_pass_only_job_id_and_owner_id() -> None:
    """No call site passes a token, key, or path."""
    for path, call, method in _call_sites():
        rel = path.relative_to(BACKEND)
        for expr in _payload_expressions(call, method):
            assert not _expression_leaks(expr), (
                f"{rel}:{call.lineno} {method} passes {_expression_leaks(expr)}"
            )


def test_send_task_passes_exactly_two_positional_arguments() -> None:
    """send_task gets a two-element args list and no kwargs."""
    for path, call, method in _call_sites():
        if method != "send_task":
            continue
        args_expr = next(
            (kw.value for kw in call.keywords if kw.arg == "args"),
            call.args[1] if len(call.args) > 1 else None,
        )
        assert isinstance(args_expr, (ast.List, ast.Tuple)), f"{path.name}:{call.lineno}"
        assert len(args_expr.elts) == 2, f"{path.name}:{call.lineno} must pass job_id, owner_id"
        assert not any(kw.arg == "kwargs" for kw in call.keywords)


def test_detector_flags_forbidden_arguments() -> None:
    """The leak check itself rejects a token, a key, and a path."""
    for source in ("[job_id, token]", "[job_id, request.watermark_key]", "[job_id, 'a/b.wav']"):
        assert _expression_leaks(ast.parse(source, mode="eval").body)
    assert not _expression_leaks(ast.parse("[str(job_id), owner_id]", mode="eval").body)
