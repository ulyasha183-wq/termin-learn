from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TMP_DIR = Path(__file__).resolve().parent / "_tmp"
TMP_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = TMP_DIR / "cloud_smoke.db"


class CloudSmokeTests(unittest.TestCase):
    def test_cloud_app_renders_page(self):
        for candidate in (DB_PATH, Path(str(DB_PATH) + "-wal"), Path(str(DB_PATH) + "-shm")):
            if candidate.exists():
                candidate.unlink()

        script = f"""
import os
import sys

os.environ['TERMIN_DB'] = r'{DB_PATH}'
sys.path.insert(0, r'{ROOT / "TERMIN.LEARN-cloud"}')
import app

client = app.app.test_client()
page = client.get('/')
assert page.status_code == 200
assert b'app.js?v=1.1.0' in page.data
health = client.get('/api/health').get_json()
assert health['variant'] == 'cloud'
assert health['version'] == '1.1.0'
print('cloud smoke ok')
"""
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        result = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn("cloud smoke ok", result.stdout)

    @classmethod
    def tearDownClass(cls):
        for candidate in (DB_PATH, Path(str(DB_PATH) + "-wal"), Path(str(DB_PATH) + "-shm")):
            try:
                candidate.unlink()
            except FileNotFoundError:
                pass


if __name__ == "__main__":
    unittest.main()
