"""One API process and bounded background executor for the pilot."""
import shutil
from pathlib import Path
import uvicorn
from app.config import ANALYTICS_PATH

if __name__ == "__main__":
    snapshot = Path("/bootstrap/analytics.duckdb")
    if not ANALYTICS_PATH.exists() and snapshot.exists():
        shutil.copyfile(snapshot, ANALYTICS_PATH)
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, workers=1, proxy_headers=False)
