import subprocess
from pathlib import Path


def test_passflytt():
    subprocess.run(["node", str(Path(__file__).parent / "js/passflytt_test.js")], check=True)
