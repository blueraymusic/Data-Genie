"""Build an allowlisted deployment bundle; never package local user data."""
import argparse
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parent.parent
FILES = (
    "azure/gunicorn.conf.py", "azure/requirements.txt", "backend/requirements-postgres.txt",
    "backend/requirements-reports.txt", "backend/assets/fonts/NotoSans-Regular.ttf",
    "backend/assets/fonts/NotoSans-Bold.ttf", "backend/assets/fonts/NotoSansSymbols2-Regular.ttf",
    "backend/assets/fonts/OFL.txt", "backend/assets/fonts/NotoSansCJK-Regular.ttf",
    "backend/assets/fonts/NotoSansCJK-OFL.txt", "backend/assets/fonts/SOURCES.txt",
    "backend/assets/certificates/supabase-prod-ca-2021.crt",
    "frontend/src/styles/design.css", "frontend/public/favicon.svg",
)


def package(destination, root=ROOT, *, release_id=None):
    if not (root / "frontend/dist/index.html").is_file():
        raise SystemExit("Build the frontend first: npm run build")
    if release_id is not None and not re.fullmatch(r"[0-9a-f]{32}", release_id):
        raise ValueError("Use a 32-character hexadecimal release ID.")
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in FILES:
            archive.write(root / name, name)
        for directory in ("backend", "frontend/dist"):
            for path in sorted((root / directory).rglob("*")):
                if not path.is_file() or path.is_symlink():
                    continue
                if directory == "backend" and (path.suffix != ".py" or "__pycache__" in path.parts):
                    continue
                archive.write(path, path.relative_to(root).as_posix())
        archive.writestr("requirements.txt", "-r azure/requirements.txt\n-r backend/requirements-postgres.txt\n")
        if release_id is not None:
            archive.writestr(f"frontend/dist/assets/release-{release_id}.js",
                             f"/* Data Genie release {release_id} */\n")
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--release-id")
    args = parser.parse_args()
    package(args.output, release_id=args.release_id)
