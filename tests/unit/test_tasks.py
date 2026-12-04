"""Regression tests for Celery task modules.

These modules shipped with `async with` inside sync `@shared_task` bodies for a
long time while CI stayed green: flake8 and black only build an AST, and that
error class is raised by the compiler, not the parser. So the tests below compile
and import every task module instead of trusting the linter to notice.
"""

import asyncio
import importlib
import py_compile
from pathlib import Path

TASK_MODULES = [
    "app.tasks.payment_tasks",
    "app.tasks.airdrop_tasks",
    "app.tasks.risk_tasks",
    "app.tasks.dashboard_tasks",
]


def _tasks_of(module) -> dict:
    """Map the task names a module contributes to the Celery registry."""
    from app.celery_config import celery_app

    prefix = f"{module.__name__}."
    found = {}
    for attribute in vars(module).values():
        name = getattr(attribute, "name", None)
        if isinstance(name, str) and name.startswith(prefix) and name in celery_app.tasks:
            found[name] = attribute
    return found


def test_every_task_file_compiles():
    tasks_dir = Path(importlib.import_module("app.tasks").__path__[0])
    sources = sorted(tasks_dir.glob("*.py"))
    assert sources, f"no task modules found in {tasks_dir}"

    broken = []
    for source in sources:
        scratch = source.with_name(f"{source.stem}.compile-check.pyc")
        try:
            py_compile.compile(str(source), doraise=True, cfile=str(scratch))
        except py_compile.PyCompileError as exc:
            broken.append(f"{source.name}: {exc.msg.strip()}")
        finally:
            if scratch.exists():
                scratch.unlink()

    assert not broken, "task modules fail to compile: " + "; ".join(broken)


def test_task_modules_register_tasks():
    for module_name in TASK_MODULES:
        module = importlib.import_module(module_name)
        assert _tasks_of(module), f"{module_name} registered no celery tasks"


def test_registered_tasks_are_not_raw_coroutine_bodies():
    """A task returning a coroutine would have it dropped unawaited by the worker."""
    for module_name in TASK_MODULES:
        module = importlib.import_module(module_name)
        for name, task in _tasks_of(module).items():
            run = getattr(task, "run", None)
            assert run is not None, f"{name} has no runnable body"
            assert not asyncio.iscoroutinefunction(
                run
            ), f"{name} is an async task body; sync celery tasks need asyncio.run"


def test_celery_app_includes_every_task_module():
    from app.celery_config import celery_app

    included = set(celery_app.conf.include or [])
    missing = [name for name in TASK_MODULES if name not in included]
    assert not missing, f"worker would never import these task modules: {missing}"


def test_beat_schedule_targets_are_registered():
    for module_name in TASK_MODULES:
        importlib.import_module(module_name)

    from app.celery_config import celery_app

    unregistered = [
        entry["task"]
        for entry in celery_app.conf.beat_schedule.values()
        if entry["task"] not in celery_app.tasks
    ]
    assert not unregistered, f"beat entries point at unknown tasks: {unregistered}"
