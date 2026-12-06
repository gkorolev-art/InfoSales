"""Create a portable private-server bundle, excluding credentials and UX records."""
import tarfile
from pathlib import Path
from app.config import ANALYTICS_PATH, ROOT


def package():
    output = ROOT / "dist" / "infosales-pilot.tar.gz"
    output.parent.mkdir(exist_ok=True)
    names = ["app", "scripts", "tests", "docs", "requirements.txt", "requirements-dev.txt", "Dockerfile", "compose.yaml", "Caddyfile", ".env.example", ".dockerignore", ".gitignore", "README.md", "Start InfoSales.command"]
    with tarfile.open(output, "w:gz") as archive:
        for name in names:
            archive.add(ROOT / name, arcname="infosales/" + name, filter=lambda info: None if "__pycache__" in info.name or ".pyc" in info.name else info)
        archive.add(ANALYTICS_PATH, arcname="infosales/bootstrap/analytics.duckdb")
    print(output)


if __name__ == "__main__":
    package()
