from pathlib import Path
import os
import sys


PROJECT_ROOT = Path(__file__).resolve().parent
SRC_ROOT = PROJECT_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from document_and_text_data_resource_construction_system.ui import APP_CSS, build_app, build_theme


if __name__ == "__main__":
    # Gradio performs a local startup health check. Keep that request away from
    # corporate/system HTTP proxies that may otherwise turn localhost into 502.
    local_hosts = "127.0.0.1,localhost"
    for variable in ("NO_PROXY", "no_proxy"):
        current = os.environ.get(variable, "")
        entries = [item.strip() for item in current.split(",") if item.strip()]
        for host in local_hosts.split(","):
            if host not in entries:
                entries.append(host)
        os.environ[variable] = ",".join(entries)
    app = build_app(PROJECT_ROOT)
    app.launch(server_name="127.0.0.1", server_port=7860, inbrowser=True,
               css=APP_CSS, theme=build_theme())
