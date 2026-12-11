from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Page, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "展示截图"
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
PORTAL = "http://127.0.0.1:8100"
CAX_SOURCE = ROOT / "modules" / "cax" / "test_workspace"
DOCUMENT_JOB_ID = "job-03cf10953f4b4b39"
TIMESERIES_RUN_ID = "run_268ded04f949"


def module_frame(page: Page, port: int):
    return page.frame(url=re.compile(rf"127\.0\.0\.1:{port}"))


def wait_for_module(page: Page, port: int):
    page.wait_for_function(
        """port => Array.from(document.querySelectorAll('iframe')).some(
            frame => frame.src.includes(`:${port}`)
        )""",
        arg=port,
    )
    page.wait_for_timeout(900)
    frame = module_frame(page, port)
    if frame is None:
        raise RuntimeError(f"Module frame on port {port} was not found")
    return frame


def prepare_cax_workspace() -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = ROOT / "runtime" / f"showcase-cax-workspace-{stamp}"
    target.mkdir(parents=True, exist_ok=False)
    shutil.copy2(CAX_SOURCE / "README.md", target / "README.md")
    shutil.copytree(CAX_SOURCE / "cad", target / "cad")
    shutil.copytree(CAX_SOURCE / "cae", target / "cae")
    return target


def redact_local_paths(frame, workspace: Path | None = None) -> None:
    frame.evaluate(
        """({ workspace }) => {
            const placeholder = "D:\\\\demo\\\\workspace";
            for (const element of document.querySelectorAll("input, textarea")) {
                if (element.value && /^[A-Za-z]:\\\\/.test(element.value)) {
                    element.value = workspace ? placeholder : "[路径已脱敏]";
                    element.setAttribute("value", element.value);
                }
            }
            const walker = document.createTreeWalker(
                document.body,
                NodeFilter.SHOW_TEXT
            );
            const nodes = [];
            while (walker.nextNode()) nodes.push(walker.currentNode);
            for (const node of nodes) {
                if (!/[A-Za-z]:\\\\/.test(node.nodeValue || "")) continue;
                node.nodeValue = node.nodeValue.replace(
                    /[A-Za-z]:\\\\[^\\s·]+/g,
                    "[路径已脱敏]"
                );
            }
        }""",
        {"workspace": str(workspace) if workspace else None},
    )


def main() -> int:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=str(EDGE),
            headless=True,
        )
        page = browser.new_page(viewport={"width": 1600, "height": 1100}, device_scale_factor=1)

        page.goto(PORTAL, wait_until="networkidle")
        page.get_by_text("服务运行正常").wait_for()
        page.screenshot(path=str(OUTPUT / "01-首页.png"), full_page=True)

        cax_workspace = prepare_cax_workspace()
        page.goto(f"{PORTAL}/cax", wait_until="domcontentloaded")
        cax = wait_for_module(page, 8101)
        cax.locator("#workspace").fill(str(cax_workspace))
        cax.locator("#withVision").check()
        cax.locator("#scanBtn").click()
        cax.wait_for_function(
            """() => {
                const runText = document.querySelector('#runText')?.textContent || "";
                const tokenCard = Array.from(
                    document.querySelectorAll(".performance-card")
                ).find(card => card.textContent.includes("LLM token"));
                const tokenText = tokenCard?.querySelector("b")?.textContent || "0";
                const tokens = Number(tokenText.replaceAll(",", ""));
                return runText.includes("扫描完成")
                    && document.querySelectorAll('#recordGrid .record').length >= 7
                    && Number.isFinite(tokens) && tokens > 0;
            }""",
            timeout=180_000,
        )
        page.wait_for_timeout(1800)
        redact_local_paths(cax, cax_workspace)
        performance_text = cax.locator("#performanceCards").inner_text()
        print(performance_text.replace("\n", " | "))
        page.screenshot(path=str(OUTPUT / "02-CAX-检索与解析结果.png"), full_page=True)

        cax.locator("#matrixViewBtn").click()
        cax.locator("#matrixModal:not(.hidden)").wait_for()
        cax.locator(".matrix-table").wait_for(timeout=30_000)
        page.wait_for_timeout(900)
        redact_local_paths(cax, cax_workspace)
        page.screenshot(path=str(OUTPUT / "03-CAX-数据分类总表.png"), full_page=True)

        page.goto(
            f"{PORTAL}/document?job_id={DOCUMENT_JOB_ID}",
            wait_until="domcontentloaded",
        )
        document = wait_for_module(page, 8102)
        document.locator(".classification-card").wait_for(timeout=30_000)
        document.wait_for_function(
            "() => document.querySelectorAll('#documentList .resource-item').length === 2"
        )
        page.wait_for_timeout(800)
        redact_local_paths(document)
        page.screenshot(path=str(OUTPUT / "04-文档-批量解析结果.png"), full_page=True)

        document.locator('[data-page="semantic"].nav-step').click()
        document.locator("#semanticPage:not(.hidden)").wait_for()
        document.locator(".semantic-summary").wait_for(timeout=30_000)
        document.locator(".semantic-detail-pane").wait_for(timeout=30_000)
        document.wait_for_function(
            "() => document.querySelectorAll('#semanticDocumentList .resource-item').length === 2"
        )
        page.wait_for_timeout(1200)
        redact_local_paths(document)
        page.screenshot(path=str(OUTPUT / "05-文档-语义字段抽取.png"), full_page=True)

        page.goto(
            f"{PORTAL}/timeseries?run_id={TIMESERIES_RUN_ID}",
            wait_until="domcontentloaded",
        )
        timeseries = wait_for_module(page, 8103)
        timeseries.locator("#parsePage:not(.hidden)").wait_for(timeout=30_000)
        timeseries.wait_for_function(
            "() => document.querySelectorAll('#parseResourceList .resource-item').length === 6"
        )
        timeseries.locator("#parseDetailContent").wait_for(timeout=30_000)
        page.wait_for_timeout(1000)
        redact_local_paths(timeseries)
        page.screenshot(path=str(OUTPUT / "06-时序-解析概览.png"), full_page=True)

        timeseries.locator("#navVisual").click()
        timeseries.locator("#visualPage:not(.hidden)").wait_for()
        timeseries.wait_for_function(
            "() => document.querySelectorAll('#batchTable tbody tr').length >= 6"
        )
        timeseries.locator("#trendChart svg").wait_for(timeout=30_000)
        page.wait_for_timeout(1200)
        redact_local_paths(timeseries)
        page.screenshot(path=str(OUTPUT / "07-时序-趋势与结果汇总.png"), full_page=True)

        browser.close()

    print(f"Captured 7 screenshots in {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
