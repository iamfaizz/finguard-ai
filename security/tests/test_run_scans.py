import importlib.util
import subprocess
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "run_scans", Path(__file__).resolve().parents[1] / "run_scans.py"
)
rs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rs)


def write_accepted(tmp_path, monkeypatch, text):
    f = tmp_path / "accepted.txt"
    f.write_text(text, encoding="utf-8")
    monkeypatch.setattr(rs, "ACCEPTED_FILE", f)


def test_valid_entry_is_accepted(tmp_path, monkeypatch):
    write_accepted(tmp_path, monkeypatch, "PYSEC-2024-1  # no fix yet, not reachable from our code\n")
    ids, problems = rs.load_accepted()
    assert ids == ["PYSEC-2024-1"]
    assert problems == []


def test_bare_id_without_reason_is_rejected(tmp_path, monkeypatch):
    write_accepted(tmp_path, monkeypatch, "CVE-2024-12345\n")
    ids, problems = rs.load_accepted()
    assert ids == []
    assert len(problems) == 1


def test_short_reason_is_rejected(tmp_path, monkeypatch):
    write_accepted(tmp_path, monkeypatch, "CVE-2024-12345  # x\n")
    ids, problems = rs.load_accepted()
    assert ids == []
    assert len(problems) == 1


def test_malformed_id_is_rejected(tmp_path, monkeypatch):
    write_accepted(tmp_path, monkeypatch, "not-an-id  # a long enough written reason\n")
    ids, problems = rs.load_accepted()
    assert ids == []
    assert len(problems) == 1


def test_blank_and_comment_lines_are_ignored(tmp_path, monkeypatch):
    write_accepted(tmp_path, monkeypatch, "\n# just a note\n")
    assert rs.load_accepted() == ([], [])


def fake_env(monkeypatch, files=(), pip_audit=True, gitleaks=True, gitleaks_rc=0):
    monkeypatch.setattr(rs, "tracked_files", lambda: list(files))

    def fake_run(cmd, cwd=rs.ROOT):
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0 if pip_audit else 1, "", "")
        if cmd and cmd[0] == "gitleaks":
            return subprocess.CompletedProcess(cmd, gitleaks_rc, "", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(rs, "run", fake_run)
    monkeypatch.setattr(
        rs.shutil, "which",
        lambda name: ("/bin/" + name) if (name != "gitleaks" or gitleaks) else None,
    )


def test_exit_0_when_everything_present_and_clean(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "ROOT", tmp_path)
    fake_env(monkeypatch)
    assert rs.main() == 0


def test_exit_2_when_pip_audit_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "ROOT", tmp_path)
    fake_env(monkeypatch, pip_audit=False)
    assert rs.main() == 2


def test_exit_2_when_gitleaks_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "ROOT", tmp_path)
    fake_env(monkeypatch, gitleaks=False)
    assert rs.main() == 2


def test_exit_1_when_gitleaks_finds_a_leak(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "ROOT", tmp_path)
    fake_env(monkeypatch, gitleaks_rc=1)
    assert rs.main() == 1


def test_notebook_with_a_key_fails(tmp_path, monkeypatch):
    fake_key = "AIza" + "a" * 35
    (tmp_path / "nb.ipynb").write_text('{"cells": ["' + fake_key + '"]}', encoding="utf-8")
    monkeypatch.setattr(rs, "ROOT", tmp_path)
    fake_env(monkeypatch, files=["nb.ipynb"])
    assert rs.main() == 1


def test_sklearn_html_in_notebook_is_not_a_false_positive(tmp_path, monkeypatch):
    (tmp_path / "nb.ipynb").write_text(
        '{"cells": [".sk-global label.sk-toggleable__label-arrow:before"]}', encoding="utf-8"
    )
    monkeypatch.setattr(rs, "ROOT", tmp_path)
    fake_env(monkeypatch, files=["nb.ipynb"])
    assert rs.main() == 0
