"""Build the LexGuard support skill ZIP from the files intended for distribution."""

import argparse
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SKILL_NAME = "lexguard-support"
SKILL_DIR = ROOT / "skills" / SKILL_NAME
PACKAGE_FILES = (
    "CONNECT.md",
    "INSTALL.md",
    "SKILL.md",
    "WALKTHROUGH.md",
    "codex-mcp.example.toml",
)


def build_package(output_dir: Path) -> Path:
    contents = {}
    for name in PACKAGE_FILES:
        source = SKILL_DIR / name
        if source.resolve(strict=True) != source or not source.is_file():
            raise ValueError(f"Expected a regular skill file at {name}")
        # Normalize line endings so Windows and Linux checkouts produce the same bytes.
        contents[name] = source.read_text(encoding="utf-8")

    opening, _, body = contents["SKILL.md"].partition("\n---\n")
    versions = re.findall(r'^version: "([0-9]+\.[0-9]+\.[0-9]+)"$', opening, flags=re.MULTILINE)
    if not opening.startswith("---\n") or not body.strip() or len(versions) != 1:
        raise ValueError('SKILL.md must start with frontmatter containing one version such as "0.1.0"')

    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / f"{SKILL_NAME}-{versions[0]}.zip"
    with NamedTemporaryFile(dir=output_dir, prefix=f".{SKILL_NAME}-", delete=False) as temporary:
        staging = Path(temporary.name)
    try:
        with ZipFile(staging, "w") as archive:
            for name, content in contents.items():
                entry = ZipInfo(f"{SKILL_NAME}/{name}")
                entry.create_system = 3
                entry.external_attr = 0o100644 << 16
                # A fixed timestamp and stored files avoid build-date and compression-library differences.
                archive.writestr(entry, content.encode("utf-8"), compress_type=ZIP_STORED)
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / ".local" / "releases")
    args = parser.parse_args()
    try:
        print(build_package(args.output_dir.resolve()))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Package build failed: {exc}\n")


if __name__ == "__main__":
    main()
