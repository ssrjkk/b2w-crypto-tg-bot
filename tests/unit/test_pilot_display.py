"""Test the Mini App's real, pure decimal formatter without opening a network."""

from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_exact_decimal_strings_are_not_coerced_to_binary_float():
    source = Path(__file__).resolve().parents[2] / "app" / "bot" / "mini_app" / "b2w-pilot.js"
    script = r"""
import { readFileSync } from "node:fs";
import vm from "node:vm";
import assert from "node:assert/strict";
const code=readFileSync(process.argv.at(-1),"utf8");
const from=code.indexOf("  function dollars("), to=code.indexOf("  function date(",from);
assert.ok(from>=0&&to>from);
const ctx=vm.createContext({fmt:new Intl.NumberFormat("ru-RU",{maximumFractionDigits:8})});
vm.runInContext(code.slice(from,to),ctx);
const display=expr=>vm.runInContext(expr,ctx).replace(/\s/g," ");
assert.equal(display('number("999999999999.00000001")'),"999 999 999 999,00000001");
assert.equal(display('number("-999999999999.00000001")'),"-999 999 999 999,00000001");
assert.equal(display('dollars("999999999999000000.12345678")'),"999 999 999 999 000 000,12345678 USD");
assert.equal(display('number("9.999999995")'),"10");
assert.equal(display('number("-0.000000004")'),"0");
assert.equal(display('number("-0.000000005")'),"-0,00000001");
assert.equal(display('number("0")'),"0");
assert.equal(display('dollars(null)'),"—");
assert.equal(display('dollars("bad")'),"—");
assert.equal(display('dollars(NaN)'),"—");
assert.equal(display('number(12.5)'),"12,5");
"""
    subprocess.run(
        ["node", "--input-type=module", "-", str(source)],
        input=script,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=15,
    )
