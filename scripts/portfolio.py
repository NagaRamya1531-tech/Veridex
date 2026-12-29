"""Check repository-local evidence links and the documented owner gate."""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def check_page(page: Path) -> None:
    for dest in re.findall(r"\]\(([^)]+)\)", page.read_text()):
        link = urlsplit(dest)
        if link.scheme or not link.path:
            continue
        target = (page.parent / unquote(link.path)).resolve()
        if not target.is_relative_to(ROOT) or not target.exists():
            raise ValueError(f"{page.name} has invalid link {dest}")


def main() -> None:
    page = ROOT / "README.md"
    check_page(page)
    audit = ROOT / "docs/RELEASE_ASSESSMENT.md"
    check_page(audit)
    ids = re.findall(r"^\| FR-(\d+) ", audit.read_text(), re.M)
    if ids != [f"{i:02d}" for i in range(1, 16)]:
        raise ValueError("Expected one ordered assessment per functional requirement")
    check_page(ROOT / "docs/INTERVIEW.md")
    check_page(ROOT / "docs/milestones/M64.md")
    with (ROOT / "docs/images/walkthrough.webm").open("rb") as video:
        if b"webm" not in video.read(128):
            raise ValueError("Expected a WebM recording")
    check_page(ROOT / "docs/PORTFOLIO_CASE_STUDY.md")
    gates = re.findall(r"^gate-M(\d+):", (ROOT / "Makefile").read_text(), re.M)
    gate = max(map(int, gates))
    if f"`make gate-M{gate}`" not in page.read_text():
        raise ValueError("Update the owner gate in the reproduction guide")
    print(f"Verified repository links and M{gate} reproduction reference")


if __name__ == "__main__":
    main()
