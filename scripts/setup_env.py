"""Generate private deployment credentials without printing secrets."""
import json
import os
import secrets
from pathlib import Path


def setup():
    root = Path(__file__).resolve().parent.parent
    path = root / ".env"
    if path.exists():
        raise SystemExit(".env уже существует; файл не изменён.")
    users = {u: secrets.token_urlsafe(20) for u in ("admin", "tester-1", "tester-2", "tester-3")}
    example = (root / ".env.example").read_text()
    lines = []
    for line in example.splitlines():
        if line.startswith("AUTH_USERS="):
            line = "AUTH_USERS='" + json.dumps(users) + "'"
        if line.startswith("POSTGRES_PASSWORD="):
            line = "POSTGRES_PASSWORD=" + secrets.token_urlsafe(32)
        lines.append(line)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(lines) + "\n")
    access = root / "data" / "ux-access.txt"
    access.parent.mkdir(exist_ok=True)
    fd = os.open(access, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("Доступ к UX-пилоту InfoSales. Передавайте участникам индивидуально.\n\n")
        for u, password in users.items():
            f.write(f"{u}: {password}\n")
    print("Созданы .env и data/ux-access.txt с правами 0600. Задайте DOMAIN и PUBLIC_ORIGIN перед публикацией.")


if __name__ == "__main__":
    setup()
