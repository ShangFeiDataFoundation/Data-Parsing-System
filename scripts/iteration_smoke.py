from __future__ import annotations

import re
from pathlib import Path

from playwright.sync_api import Page, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
PORTAL = "http://127.0.0.1:8100"


def frame_for(page: Page, port: int):
    page.wait_for_timeout(900)
    frame = page.frame(url=re.compile(rf"127\.0\.0\.1:{port}"))
    if frame is None:
        raise AssertionError(f"missing module frame on port {port}")
    return frame


def go_home(page: Page) -> None:
    page.locator('.portal-nav a[href="/"]').click()
    page.locator(".recent-task").first.wait_for()


def main() -> int:
    errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=str(EDGE),
            headless=True,
        )
        page = browser.new_page(viewport={"width": 1600, "height": 1100})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "console",
            lambda message: (
                errors.append(message.text) if message.type == "error" else None
            ),
        )

        page.goto(PORTAL, wait_until="networkidle")
        page.get_by_text("最近任务", exact=True).wait_for()
        assert page.locator(".recent-task").count() >= 3
        assert page.locator(".module-model-state").count() == 3
        assert all(
            "已配置" in page.locator(".module-model-state").nth(index).inner_text()
            for index in range(3)
        )

        page.locator('.portal-nav a[href="/tasks"]').click()
        page.locator("#tasksView:not(.hidden)").wait_for()
        assert page.locator("#taskCenterList .recent-task").count() >= 3
        page.locator("#taskModuleFilter").select_option("cax")
        assert page.locator("#taskCenterList .recent-task").count() >= 1
        page.locator("#taskModuleFilter").select_option("")

        page.locator("#openModelSettingsButton").click()
        page.locator("#modelSettingsModal:not(.hidden)").wait_for()
        page.wait_for_function(
            "() => document.querySelectorAll('.model-module-card').length === 3"
        )
        page.locator("#testAllModelsButton").click()
        page.wait_for_function(
            "() => document.querySelectorAll('.model-result-row').length === 3",
            timeout=30_000,
        )
        assert page.locator(".model-result-row.success").count() == 3
        page.locator("#closeModelSettingsButton").click()

        go_home(page)
        page.locator('.recent-task[href^="/cax?run_id="]').first.click()
        cax = frame_for(page, 8101)
        cax.wait_for_function(
            "() => document.querySelectorAll('#recordGrid .record').length >= 7",
            timeout=30_000,
        )
        assert cax.locator("#workspace").input_value()

        go_home(page)
        page.locator('.recent-task[href^="/document?run_id="]').first.click()
        document = frame_for(page, 8102)
        document.locator(".classification-card").wait_for(timeout=20_000)

        go_home(page)
        page.locator('.recent-task[href^="/timeseries?run_id="]').first.click()
        timeseries = frame_for(page, 8103)
        timeseries.locator("#parsePage:not(.hidden)").wait_for(timeout=20_000)
        timeseries.wait_for_function(
            "() => document.querySelectorAll('#parseResourceList .resource-item').length >= 1",
            timeout=20_000,
        )

        browser.close()

    assert not errors, "\n".join(errors)
    print("Iteration smoke test passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
