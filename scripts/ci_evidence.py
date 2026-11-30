"""Write machine-readable CI evidence for an annotated Git tag (no credentials)."""
import json
import os
from pathlib import Path

payload = {key: os.environ.get(key, "") for key in
           ("CI_KIND", "CI_STATUS", "CI_SHA", "CI_RUN_URL", "CI_ARTIFACT_URL", "QUALITY_RUN_URL")}
payload["log_tail"] = {
    str(path): path.read_text(encoding="utf-8", errors="replace").splitlines()[-60:]
    for path in Path("ci-logs").glob("*.log")
}
Path("ci-evidence.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(payload, ensure_ascii=False, indent=2))
