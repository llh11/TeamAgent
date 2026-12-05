"""Start the real Hub against an isolated MySQL namespace for Playwright."""
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from werkzeug.serving import run_simple


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "hub"), str(root)]
    if os.environ.get("TEAMAGENT_MYSQL_HOST") not in ("127.0.0.1", "localhost"):
        raise SystemExit("Playwright requires a local test MySQL server")
    with TemporaryDirectory(prefix="teamagent-e2e-") as folder:
        os.environ["CLOUDPIVOT_STORAGE"] = folder
        os.environ["TEAMAGENT_MYSQL_ISOLATE_ROOT"] = "1"
        os.environ["TEAMAGENT_OBJECT_BACKEND"] = "fs"
        os.environ["TEAMAGENT_OBJECT_DIRECTORY"] = str(Path(folder) / "objects")
        from app import app

        run_simple("127.0.0.1", 38240, app, threaded=True)


if __name__ == "__main__":
    main()
