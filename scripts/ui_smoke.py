from __future__ import annotations

import re
from pathlib import Path

from playwright.sync_api import sync_playwright


ROOT = Path(__file__).resolve().parents[1]
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
PORTAL = "http://127.0.0.1:8100"


def main() -> int:
    errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=str(EDGE),
            headless=True,
        )
        page = browser.new_page(viewport={"width": 1600, "height": 1100})
        page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
        page.on(
            "console",
            lambda message: (
                errors.append(f"console: {message.text}")
                if message.type == "error"
                else None
            ),
        )

        page.goto(PORTAL, wait_until="networkidle")
        page.get_by_text("服务运行正常").wait_for()
        assert page.locator(".module-card").count() == 3

        page.locator('a[href="/document"]').first.click()
        page.locator("#moduleFrame").wait_for()
        document_frame = page.frame(url=re.compile(r"127\.0\.0\.1:8102"))
        assert document_frame is not None
        document_frame.locator("body.embedded").wait_for()
        document_frame.locator("#historyList").wait_for()
        open_button = document_frame.locator("[data-history-open]").first
        open_button.wait_for()
        open_button.click()
        document_frame.locator(".classification-card").wait_for(timeout=15_000)
        assert "maintenance_request.txt" in document_frame.locator(
            ".classification-card h2"
        ).inner_text()
        document_frame.locator("#openSettingsButton").click()
        assert document_frame.locator("#settingsModal").is_visible()
        document_frame.locator("#closeSettingsButton").click()

        document_frame.locator('[data-page="upload"].nav-step').click()
        document_frame.locator("#fileInput").set_input_files(
            str(ROOT / "modules" / "document" / "samples" / "maintenance_request.txt")
        )
        document_frame.locator("#startButton").click()
        document_frame.locator(".classification-card").wait_for(timeout=30_000)
        assert document_frame.locator('[data-page="parse"].nav-step').is_enabled()

        page.locator('.portal-nav a[href="/timeseries"]').click()
        page.wait_for_timeout(1800)
        time_frame = page.frame(url=re.compile(r"127\.0\.0\.1:8103"))
        assert time_frame is not None
        assert time_frame.evaluate(
            "document.documentElement.classList.contains('embedded')"
        )
        assert time_frame.locator("#settingsModal").evaluate(
            "element => element.classList.contains('hidden')"
        )
        time_frame.locator("#openSettingsButton").click()
        assert time_frame.locator("#settingsModal").is_visible()
        time_frame.locator("#closeSettingsButton").click()

        page.locator('.portal-nav a[href="/cax"]').click()
        page.wait_for_timeout(1800)
        cax_frame = page.frame(url=re.compile(r"127\.0\.0\.1:8101"))
        assert cax_frame is not None
        assert cax_frame.evaluate(
            "document.documentElement.classList.contains('embedded')"
        )
        assert cax_frame.locator(".topbar").evaluate(
            "element => getComputedStyle(element).display === 'none'"
        )

        page.screenshot(path=str(ROOT / "runtime" / "ui-smoke-final.png"), full_page=True)
        browser.close()

    assert not errors, "\n".join(errors)
    print("UI smoke test passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
