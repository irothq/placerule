# SPDX-FileCopyrightText: 2026 irot
# SPDX-License-Identifier: Apache-2.0
"""B2: the command line as a user and a CI job see it (real subprocess)."""

import json
import subprocess
import sys

from conftest import INVALID, ROOT, VALID

from placerule.canon import doc_hash


def run(*args, cwd=ROOT):
    return subprocess.run([sys.executable, "-m", "placerule.cli", *args], cwd=cwd, capture_output=True, text=True)


def test_validate_ok_and_exit_code():
    r = run("validate", str(VALID / "pro-hotel-rhein.json"))
    assert r.returncode == 0 and r.stdout.startswith("OK ")


def test_validate_invalid_exit_code_and_code_in_output():
    r = run("validate", str(INVALID / "HR117-contradictory-rules.json"))
    assert r.returncode == 1
    assert "HR117 /rules/14" in r.stdout


def test_validate_many_json():
    r = run("validate", "--json", str(VALID / "pro-lager.json"), str(INVALID / "HR102-unknown-zone-in-rule.json"))
    out = json.loads(r.stdout)
    assert r.returncode == 1
    assert [x["valid"] for x in out] == [True, False]
    assert out[0]["warnings"][0]["code"] == "W201"


def test_ask_cli_matches_table_case_h13():
    r = run("ask", str(VALID / "pro-hotel-rhein.json"), "--agent", "transport_robot", "--zone", "H1-EG-KUECHE",
            "--action", "enter", "--at", "2027-03-10T14:03:00+01:00")
    out = json.loads(r.stdout)
    assert r.returncode == 0
    assert (out["effect"], out["rule_id"], out["requirements"]) == ("require", "r06", {"speed_max_mps": 0.5, "announce": True})


def test_ask_cli_presence_none_vs_unknown():
    base = ["ask", str(VALID / "pro-hotel-rhein.json"), "--agent", "cleaning_robot", "--zone", "H1-OG1-101",
            "--action", "enter", "--at", "2027-03-10T14:03:00+01:00"]
    assert json.loads(run(*base, "--presence", "none").stdout)["effect"] == "allow"
    assert json.loads(run(*base).stdout)["effect"] == "deny"


def test_ask_cli_rejects_time_without_offset():
    r = run("ask", str(VALID / "pro-hotel-rhein.json"), "--agent", "drone", "--zone", "x", "--action", "enter",
            "--at", "2027-03-10T14:03:00")
    assert r.returncode == 2 and "offset" in r.stderr


def test_hash_cli():
    r = run("hash", str(VALID / "pro-hotel-rhein.json"))
    assert r.stdout.strip() == doc_hash(json.loads((VALID / "pro-hotel-rhein.json").read_text()))


def test_keygen_sign_validate_round_trip(tmp_path):
    key = tmp_path / "k.pem"
    assert run("keygen", "-o", str(key)).returncode == 0
    assert run("keygen", "-o", str(key)).returncode == 2  # never overwrites
    out = tmp_path / "signed.json"
    r = run("sign", str(VALID / "pro-buero.json"), "--key", str(key), "--kid", "test", "--signed-at",
            "2027-01-01T00:00:00+01:00", "-o", str(out))
    assert r.returncode == 0, r.stderr
    assert run("validate", str(out)).returncode == 0
    tampered = json.loads(out.read_text())
    tampered["rules"][0]["effect"] = "allow"
    out.write_text(json.dumps(tampered))
    v = run("validate", str(out))
    assert v.returncode == 1 and "HR123" in v.stdout


def test_sign_refuses_invalid_document(tmp_path):
    key = tmp_path / "k.pem"
    run("keygen", "-o", str(key))
    r = run("sign", str(INVALID / "HR101-duplicate-zone.json"), "--key", str(key), "--kid", "t", "-o",
            str(tmp_path / "x.json"))
    assert r.returncode == 1 and not (tmp_path / "x.json").exists()
