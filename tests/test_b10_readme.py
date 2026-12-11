# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B10: the README shows only commands, files and numbers that exist."""

import importlib.util
import json
import re
import shlex
import shutil
import subprocess
import sys
import zipfile

import pytest
from conftest import ROOT, load

from placerule.cli import build_parser
from placerule.validate import MESSAGES

README = (ROOT / "README.md").read_text("utf-8")


def test_every_placerule_subcommand_is_documented_and_exists():
    sub = next(a for a in build_parser()._actions if a.dest == "command")
    real = set(sub.choices)
    documented = set(re.findall(r"`placerule ([a-z-]+)", README))
    assert documented == real


def test_quick_start_commands_run(tmp_path):
    for block in re.findall(r"```bash\n(.+?)\n```", README):
        if not block.startswith(".venv/bin/placerule "):
            continue
        args = [a.replace("/tmp/placerule-door", str(tmp_path / "door")) for a in shlex.split(block)[1:]]
        r = subprocess.run([sys.executable, "-m", "placerule.cli", *args], cwd=ROOT, capture_output=True, text=True)
        assert r.returncode == 0, (block, r.stderr)
        if args[0] == "ask":
            assert json.loads(r.stdout)["effect"] == "deny"
    # a README command must never write into the repository (it once left a door/ folder that got committed)
    assert not (ROOT / "door").exists() and not (ROOT / "label.svg").exists()


def test_paths_in_readme_exist():
    for path in re.findall(r"\| `([a-z_/.-]+/[a-z_/.-]*)` \|", README):
        assert (ROOT / path).exists(), path


@pytest.mark.skipif(importlib.util.find_spec("setuptools") is None, reason="setuptools needed to build the wheel")
def test_installed_package_works_outside_the_repository(tmp_path):
    """The wheel must carry its data files (schema, context, keywords): run it from elsewhere."""
    wheel_dir, site = tmp_path / "wheel", tmp_path / "site"
    subprocess.run([sys.executable, "-m", "pip", "wheel", str(ROOT), "--no-deps", "--no-build-isolation", "--no-index", "-q",
                    "-w", str(wheel_dir)], check=True, capture_output=True, cwd=tmp_path)
    for leftover in ("build", "placerule.egg-info"):
        shutil.rmtree(ROOT / leftover, ignore_errors=True)
    with zipfile.ZipFile(next(wheel_dir.glob("*.whl"))) as z:
        z.extractall(site)
    env = {"PYTHONPATH": str(site), "PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run([sys.executable, "-I", "-c",
                        "import sys; sys.path.insert(0, sys.argv[1]); from placerule.cli import main; "
                        "sys.exit(main(['validate', sys.argv[2]]))", str(site),
                        str(ROOT / "examples" / "valid" / "pro-hotel-rhein.json")],
                       env=env, cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.startswith("OK "), r.stdout + r.stderr
    from_site = subprocess.run([sys.executable, "-I", "-c",
                                "import sys; sys.path.insert(0, sys.argv[1]); import placerule, placerule.vocab as v; "
                                "v.context(); v.zone_keywords(); "
                                "from placerule.door import render; import json; "
                                "assert render(json.load(open(sys.argv[2])), 'en').startswith('<!doctype html>'); "
                                "print(placerule.__file__)",
                                str(site), str(ROOT / "examples" / "valid" / "pro-hotel-rhein.json")],
                               cwd=tmp_path, capture_output=True, text=True)
    assert from_site.stdout.startswith(str(site)), from_site.stderr  # the door page assets are in the wheel too


def test_numbers_in_readme_match_the_repository():
    valid = len(list((ROOT / "examples" / "valid").glob("*.json")))
    invalid = len(load(ROOT / "examples" / "invalid" / "manifest.json")["cases"])
    decisions = len(load(ROOT / "examples" / "decisions.json")["cases"])
    corpus_d = len(list((ROOT / "corpus" / "placerule" / "faelle").glob("*.json")))
    corpus_v = len(list((ROOT / "corpus" / "placerule-validierung" / "faelle").glob("*.json")))
    assert f"{valid} valid and {invalid} invalid documents, {decisions} hand-written decisions" in README
    assert f"decisions: {corpus_d} cases; validation: {corpus_v} cases" in README
    assert "`HR001`–`HR125`" in README and max(c for c in MESSAGES if c.startswith("HR")) == "HR125"
