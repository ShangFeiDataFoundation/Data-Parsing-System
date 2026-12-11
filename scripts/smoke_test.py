from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx


ROOT = Path(__file__).resolve().parents[1]
PORTAL = "http://127.0.0.1:8100"
DOCUMENT = "http://127.0.0.1:8102"


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"OK  {message}")


def main() -> int:
    with httpx.Client(timeout=20, follow_redirects=True) as client:
        health = client.get(f"{PORTAL}/api/portal/health").json()
        check(health["status"] == "ok", "portal health responds")
        check(health["online_count"] == 3, "all three modules are online")

        overview = client.get(f"{PORTAL}/api/portal/overview?limit=8").json()
        check(overview["status"] == "ok", "portal overview responds")
        check(len(overview["modules"]) == 3, "overview includes all three modules")
        check(isinstance(overview["tasks"], list), "overview returns recent tasks")

        for path in ("/", "/cax", "/document", "/timeseries"):
            response = client.get(f"{PORTAL}{path}")
            check(response.status_code == 200, f"portal route {path} responds")

        document_health = client.get(f"{DOCUMENT}/health").json()
        check(document_health["service"] == "document", "document FastAPI service is active")

        sample = ROOT / "modules" / "document" / "samples" / "maintenance_request.txt"
        with sample.open("rb") as handle:
            response = client.post(
                f"{DOCUMENT}/api/v1/jobs",
                files={"files": (sample.name, handle, "text/plain")},
                data={
                    "relative_paths": f"samples/{sample.name}",
                    "engine": "native",
                    "category": "质量问题单",
                    "business_stage": "maintenance",
                    "force_reparse": "true",
                },
            )
        check(response.status_code == 202, "document parse job is accepted")
        job = response.json()
        for _ in range(60):
            job = client.get(f"{DOCUMENT}/api/v1/jobs/{job['id']}").json()
            if job["status"] in {"complete", "failed"}:
                break
            time.sleep(0.5)
        check(job["status"] == "complete", "document parse job completes")
        success = [
            item for item in job["items"] if item["status"] == "success" and item["run_id"]
        ]
        check(bool(success), "document parse produces a successful result")

        run = client.get(f"{DOCUMENT}/api/v1/runs/{success[0]['run_id']}").json()
        check(run["counts"]["blocks"] > 0, "parsed document contains structural blocks")
        check(bool(run["downloads"]), "parsed document exposes downloadable artifacts")

        response = client.post(f"{DOCUMENT}/api/v1/runs/{success[0]['run_id']}/semantics")
        if response.status_code == 400:
            check("API" in response.json().get("detail", ""), "semantic API reports missing model")
        else:
            check(response.status_code == 202, "semantic task can be accepted")

        history = client.get(f"{DOCUMENT}/api/v1/history?limit=20").json()
        check(history["total"] >= 1, "document history is readable")

    print(json.dumps({"status": "ok", "job_id": job["id"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"FAIL {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
