"""Synchronize ERPi product metadata from erp-backbone/.erp-release."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "erp-backbone"
DOCS = ("AI_HANDOFF.md", "SESSION_HANDOFF.md", "CHANGELOG.md", "AI_CHANGELOG.md",
        "docs/guides/erpi_pro_master_handoff_roadmap.md")
MARKER = "<!-- erpi-version -->"
VERSION = r"(?:0|[1-9][0-9]*)"
RELEASE = re.compile(rf"{VERSION}\.{VERSION}\.{VERSION}")


def planned_changes():
    version = (APP / ".erp-release").read_text(encoding="utf-8").strip()
    if not RELEASE.fullmatch(version):
        raise ValueError("Expected MAJOR.MINOR.PATCH in erp-backbone/.erp-release")
    changes = {}
    for filename in ("package.json", "package-lock.json"):
        path = APP / "frontend" / filename
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        records = [data]
        if filename == "package-lock.json":
            records.append(data["packages"][""])
        if any(record["name"] != "erp-backbone-ui" for record in records):
            raise ValueError(f"Unexpected UI package in {filename}")
        if any(record["version"] != version for record in records):
            for record in records:
                record["version"] = version
            changes[path] = json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    for filename in DOCS:
        path = ROOT / filename
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        if not lines or not lines[0].startswith(MARKER):
            raise ValueError(f"Missing version marker in {filename}")
        header = f"{MARKER} **Working version | إصدار العمل**: `v{version}`\n"
        if lines[0] != header:
            changes[path] = header + "".join(lines[1:])
    return version, changes


def replace_file(path, content):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        temp = Path(output.name)
        try:
            output.write(content.encode("utf-8"))
            output.close()
            temp.chmod(stat.S_IMODE(path.stat().st_mode))
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    version, changes = planned_changes()
    for path, content in changes.items():
        print(path.relative_to(ROOT))
        if args.apply:
            replace_file(path, content)
    if changes and args.check:
        print("Version mismatch. Run python3 scripts/sync_version.py --apply", file=sys.stderr)
        return 1
    print(f"[ERPi] Working version {version} synchronized.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"Version check failed: {exc}")
