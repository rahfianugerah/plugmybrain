"""CI's audit gate: fail on a high or critical advisory in any locked package (NFR-SEC-20)."""

import json
import sys
import urllib.request
from pathlib import Path

# UNKNOWN is a severity the gate could not read, so it blocks like a high one
BLOCKING = {"HIGH", "CRITICAL", "UNKNOWN"}


def severity(ids: list[str]) -> str:
    """The GHSA severity of one advisory, found by its id or an alias; UNKNOWN without one."""
    for vuln_id in ids:
        if vuln_id.startswith("GHSA-"):
            url = f"https://api.osv.dev/v1/vulns/{vuln_id}"
            with urllib.request.urlopen(url, timeout=30) as response:
                record = json.load(response)
            return (record.get("database_specific", {}).get("severity") or "UNKNOWN").upper()
    return "UNKNOWN"


def main(reports: list[str]) -> int:
    """Grade every advisory in pip-audit's JSON reports; 1 when any of them blocks."""
    if not reports:
        sys.exit("usage: audit_gate.py <pip-audit JSON report>...")
    blocking = 0
    # pip-audit can list one advisory twice for a package, and a package sits in both locks
    seen: set[tuple[str, str, str]] = set()
    for report in reports:
        # A missing or unreadable report raises here: nothing was audited, so nothing passes
        for dependency in json.loads(Path(report).read_text(encoding="utf-8"))["dependencies"]:
            if "skip_reason" in dependency:
                print(f"{dependency['name']}: not audited, {dependency['skip_reason']}")
                blocking += 1
            for vuln in dependency.get("vulns", []):
                name, version = dependency["name"], dependency["version"]
                if (name, version, vuln["id"]) in seen:
                    continue
                seen.add((name, version, vuln["id"]))
                level = severity([vuln["id"], *vuln.get("aliases", [])])
                fixed = ", ".join(vuln.get("fix_versions", [])) or "none"
                print(f"{name} {version} {vuln['id']}: {level}, fixed in {fixed}")
                blocking += level in BLOCKING
    if blocking:
        print(
            f"{blocking} blocking finding(s). Bump the package where cognee's constraints allow, "
            "or list an advisory PlugMyBrain cannot reach as a written exception in ci.yml.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
