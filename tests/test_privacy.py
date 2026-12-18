"""Deze repo is bedoeld om publiek te zijn: er mag geen echte export in belanden."""
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

import maak_voorbeelden
from meerwaarde.web.app import create_app

ROOT = Path(__file__).parent.parent


def test_only_the_invented_examples_are_tracked():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    exports = {f for f in files if Path(f).suffix.lower() in {".pdf", ".csv", ".xls", ".xlsx"}}
    assert exports <= {f"voorbeelden/{name}" for name in maak_voorbeelden.examples()}


def test_the_examples_are_readable_and_invented():
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    uploads = [("files", (path.name, path.read_bytes())) for path in sorted(maak_voorbeelden.FOLDER.iterdir())]
    result = client.post("/api/bestanden", files=uploads).json()
    assert [m for m in result["messages"] if m["level"] == "fout"] == []
    assert sorted(a["platform"] for a in result["accounts"]) == ["BUX", "DEGIRO", "IBKR", "Saxo BE"]
    for name, content in maak_voorbeelden.examples().items():
        if name.endswith(".csv"):  # een pdf bevat een tijdstempel
            assert (maak_voorbeelden.FOLDER / name).read_bytes() == content
