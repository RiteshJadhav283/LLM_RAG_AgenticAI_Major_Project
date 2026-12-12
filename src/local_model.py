"""Start the selected local inference service on demand."""
import os
import shutil
import subprocess
import time

import httpx

BASE_URL = "http://127.0.0.1:11434"
MODEL = "llama3.2:3b"


def ensure_available():
    with httpx.Client(base_url=BASE_URL, timeout=2, trust_env=False) as client:
        try:
            response = client.get("/api/tags")
        except httpx.ConnectError:
            executable = shutil.which("ollama")
            if not executable and os.path.isfile("/usr/local/bin/ollama"):
                executable = "/usr/local/bin/ollama"
            if not executable:
                raise RuntimeError("Open the Ollama app on your Mac, then click Create handoff again.") from None
            subprocess.Popen([executable, "serve"], env={**os.environ, "OLLAMA_HOST": "127.0.0.1:11434"},
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            for _ in range(24):
                time.sleep(0.25)
                try:
                    response = client.get("/api/tags")
                    break
                except httpx.ConnectError:
                    continue
            else:
                raise RuntimeError("Ollama could not start on this Mac. Run `ollama serve` in Terminal, leave it running, and click Create handoff again. Demo template also works offline.") from None
        response.raise_for_status()
        if MODEL not in {entry.get("name") for entry in response.json().get("models", [])}:
            raise RuntimeError("Ollama is running. Install the selected model with `ollama pull llama3.2:3b`, then retry.")
