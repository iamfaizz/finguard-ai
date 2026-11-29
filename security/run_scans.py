"""Step 8.3 automated checks that work on Windows (no bash needed). Run from the repo root:

    python security/run_scans.py

1. secret patterns in every git-tracked file (notebooks included)   2. .env files must not be tracked
3. pip-audit on each requirements file (pip install pip-audit)
4. gitleaks (required)   5. npm audit for the frontend
Exit code: 0 = clean, 1 = a check failed, 2 = a required tool is missing (result is INCOMPLETE, not clean).
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "Google/Gemini API key": r"AIza[0-9A-Za-z_\-]{30,}",
    "Google AI Studio key (AQ. format)": r"\bAQ\.[A-Za-z0-9_\-]{30,}",
        "OpenAI/Anthropic style key": r"(?<![\w.\-])sk-(?!top-container|toggleable|estimator|text-repr|serial|parallel|item|label|container)[A-Za-z0-9_\-]{20,}",
    "private key block": r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----",
    "API key assigned in a file": r"(?i)(gemini|anthropic|openai)_api_key\s*=\s*[\"']?[A-Za-z0-9_\-\.]{20,}",
    "JWT/secret assigned a real-looking value": r"(?im)^\s*(jwt_secret(_key)?)\s*=\s*[\"']?(?!change-me|dev-secret|test-)[A-Za-z0-9_\-]{24,}",
}
# .ipynb is scanned on purpose: notebooks can hold keys in code or output cells.
SKIP_SUFFIX = (".png", ".jpg", ".pdf", ".parquet", ".pkl", ".csv", ".lock")
ACCEPTED_FILE = ROOT / "security" / "accepted_risks.txt"
VULN_ID = re.compile(r"^(PYSEC-\d{4}-\d+|CVE-\d{4}-\d{4,}|GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4})$", re.I)
MIN_REASON_CHARS = 10


def load_accepted() -> tuple[list[str], list[str]]:
    """Return (valid ids, problems). Each line must be 'VULN-ID  # written reason'."""
    ids: list[str] = []
    problems: list[str] = []
    if not ACCEPTED_FILE.exists():
        return ids, problems
    for n, line in enumerate(ACCEPTED_FILE.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.strip().startswith("#"):
            continue
        entry, _, reason = line.partition("#")
        entry, reason = entry.strip(), reason.strip()
        if not VULN_ID.match(entry):
            problems.append(f"accepted_risks.txt line {n}: '{entry}' is not a valid vulnerability ID")
        elif len(reason) < MIN_REASON_CHARS:
            problems.append(f"accepted_risks.txt line {n}: {entry} has no written reason after '#'")
        else:
            ids.append(entry)
    return ids, problems


def run(cmd: list[str], cwd: Path = ROOT):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def tracked_files() -> list[str]:
    out = run(["git", "ls-files"])
    if out.returncode != 0:
        sys.exit("not a git repository (run from the repo root)")
    return out.stdout.splitlines()


def main() -> int:
    failures = 0
    incomplete = 0
    files = tracked_files()

    print("== 1. secret patterns in tracked files ==")
    hits = []
    for f in files:
        if f.lower().endswith(SKIP_SUFFIX):
            continue
        try:
            text = (ROOT / f).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for name, pat in PATTERNS.items():
            for m in re.finditer(pat, text):
                hits.append((f, name, text.count("\n", 0, m.start()) + 1))
    for f, name, line in hits:
        print(f"FAIL  {f}:{line}  {name}")
    print("PASS  none found" if not hits else f"{len(hits)} finding(s)")
    failures += bool(hits)

    print("\n== 2. .env files must not be tracked ==")
    tracked_env = [f for f in files if Path(f).name.startswith(".env") and not f.endswith((".example", ".sample"))]
    for f in tracked_env:
        print(f"FAIL  {f} is tracked by git")
    print("PASS  no .env tracked" if not tracked_env else "")
    failures += bool(tracked_env)

    print("\n== 3. dependency audit (pip-audit) ==")
    if run([sys.executable, "-m", "pip_audit", "--version"]).returncode != 0:
        print("INCOMPLETE  pip-audit not installed (pip install pip-audit); dependencies were NOT checked")
        incomplete += 1
    else:
        accepted, problems = load_accepted()
        for p in problems:
            print(f"FAIL  {p}")
        failures += len(problems)
        ignore = [a for vid in accepted for a in ("--ignore-vuln", vid)]
        for req in sorted(ROOT.glob("*/requirements*.txt")):
            res = run([sys.executable, "-m", "pip_audit", "-r", str(req), "--progress-spinner", "off", *ignore])
            ok = res.returncode == 0
            note = f" ({len(accepted)} accepted risk id(s), see security/accepted_risks.txt)" if ok and accepted else ""
            print(f"{'PASS' if ok else 'FAIL'}  {req.relative_to(ROOT)}{note}")
            if not ok:
                print((res.stdout + res.stderr).strip()[-1500:])
            failures += not ok

    print("\n== 4. gitleaks ==")
    if shutil.which("gitleaks"):
        cfg = ROOT / "security" / ".gitleaks.toml"
        res = run(["gitleaks", "detect", "--source", ".", "--no-banner"] + (["--config", str(cfg)] if cfg.exists() else []))
        print("PASS  clean" if res.returncode == 0 else "FAIL\n" + (res.stdout + res.stderr)[-1500:])
        failures += res.returncode != 0
    else:
        print("INCOMPLETE  gitleaks not installed; git history was NOT scanned")
        incomplete += 1

    print("\n== 5. npm audit (frontend) ==")
    pkg = ROOT / "frontend" / "package.json"
    if not pkg.exists():
        print("SKIP  no frontend/package.json")
    elif not shutil.which("npm"):
        print("INCOMPLETE  npm not installed; frontend dependencies were NOT checked")
        incomplete += 1
    else:
        res = run([shutil.which("npm"), "audit", "--omit=dev", "--audit-level=high"], cwd=ROOT / "frontend")
        print("PASS  no high/critical" if res.returncode == 0 else "FAIL\n" + res.stdout[-1500:])
        failures += res.returncode != 0

    if failures:
        print(f"\nRESULT: FAIL ({failures} check(s) need attention)")
        return 1
    if incomplete:
        print(f"\nRESULT: INCOMPLETE ({incomplete} required tool(s) missing, not a clean result)")
        return 2
    print("\nRESULT: CLEAN")
    return 0


if __name__ == "__main__":
    sys.exit(main())