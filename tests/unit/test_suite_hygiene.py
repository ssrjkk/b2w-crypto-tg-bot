"""Гигиена самого тестового контура, а не приложения.

Два свойства, без которых зелёный прогон ничего не значит: тесты не подменяют
наблюдаемый код заглушками, и база под тестами — файл на диске. На `:memory:`
SQLAlchemy подбирает ``StaticPool`` и все сессии едут по одному соединению, так
что проверки «коммит увидел другой коннект» на ней зелёные всегда.
"""

import ast
from pathlib import Path

import pytest
from sqlalchemy import text

TESTS_DIR = Path(__file__).resolve().parents[1]

MOCK_NAMES = {"MagicMock", "AsyncMock", "PropertyMock", "Mock", "create_autospec", "patch"}


def _tree(source: Path) -> ast.Module:
    return ast.parse(source.read_text(encoding="utf-8"), filename=str(source))


def test_no_mock_library_is_imported_anywhere_in_tests():
    """Контур наблюдает настоящие БД, сокеты и HTTP; подменено в нём ничего не бывает."""
    offenders = []
    for source in sorted(TESTS_DIR.rglob("*.py")):
        if "__pycache__" in source.parts:
            continue
        for node in ast.walk(_tree(source)):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("unittest.mock"):
                offenders.append(source.relative_to(TESTS_DIR).as_posix())
            elif isinstance(node, ast.Import):
                if any(alias.name.startswith("unittest.mock") for alias in node.names):
                    offenders.append(source.relative_to(TESTS_DIR).as_posix())
    assert not offenders, f"tests import unittest.mock: {sorted(set(offenders))}"


def test_no_mock_objects_or_patching_calls():
    offenders = []
    for source in sorted(TESTS_DIR.rglob("*.py")):
        if "__pycache__" in source.parts:
            continue
        tree = _tree(source)
        used = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and node.id in MOCK_NAMES
        }
        used |= {
            node.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr in MOCK_NAMES
        }
        if used:
            offenders.append(f"{source.relative_to(TESTS_DIR).as_posix()}: {sorted(used)}")
    assert not offenders, f"mock constructs appear in the suite: {offenders}"


@pytest.mark.asyncio
async def test_sqlite_under_test_is_a_file_on_disk(real_db):
    """The commit-visibility tests are only meaningful against a shared file."""
    async with real_db() as session:
        rows = (await session.execute(text("PRAGMA database_list"))).all()

    assert rows, "the database under test reported no attached databases"
    _, _, filename = rows[0]
    assert filename, "SQLite attached an in-memory database; a second connection sees nothing"
    assert Path(filename).exists(), f"the database is not a real file: {filename}"
