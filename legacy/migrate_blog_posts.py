"""One-time conversion of the 20 legacy blog cards to editable JSON posts."""

import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parent
BLOG = ROOT / "blog.html"
POSTS = ROOT / "blog_posts.json"
MARKER = "<!-- DYNAMIC_POSTS -->"


def text(element):
    return re.sub(r"\s+", " ", " ".join(element.stripped_strings)).strip() if element else ""


def main():
    source = BLOG.read_text(encoding="utf-8")
    existing = json.loads(POSTS.read_text(encoding="utf-8"))
    if any(str(post.get("id", "")).startswith("legacy-") for post in existing):
        raise SystemExit("Legacy posts have already been imported.")
    start = source.index(MARKER) + len(MARKER)
    legacy = source[start:]
    matches = list(re.finditer(r"<!-- POST (\d+) -->\s*(<article\b[\s\S]*?</article>)", legacy))
    if len(matches) != 20:
        raise SystemExit(f"Expected 20 legacy articles; found {len(matches)}. Nothing changed.")
    converted = []
    for match in matches:
        number, markup = match.groups()
        card = BeautifulSoup(markup, "html.parser").find("article")
        heading = card.find("h3")
        summary = card.find("p", recursive=False)
        details = card.find("details")
        details_text = "\n\n".join(text(p) for p in details.find_all("p")) if details else ""
        time_tag = card.find("time")
        display_date = text(time_tag)
        clean_date = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", r"\1", display_date)
        clean_date = re.sub(r"^(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s*", "", clean_date)
        date_value = datetime.strptime(clean_date, "%B %d, %Y").date().isoformat() if clean_date else ""
        media = []
        for element in card.find_all(["img", "video"]):
            path = element.get("src") if element.name == "img" else element.find("source").get("src")
            if not path or Path(path).name != path or not (ROOT / path).is_file():
                raise SystemExit(f"Missing or unsafe media file in post {number}: {path}")
            kind = "image/jpeg" if path.lower().endswith((".jpg", ".jpeg")) else (
                "image/png" if path.lower().endswith(".png") else "video/mp4"
            )
            media.append({"name": element.get("alt") or path, "type": kind, "url": "/" + quote(path)})
        links = [
            {"label": text(link), "url": link["href"]}
            for link in card.select(".blog-actions a[href^='https://']")
        ]
        converted.append({
            "id": f"legacy-{number}",
            "title": text(heading),
            "category": text(card.select_one(".blog-category")),
            "theme": "card-teal" if "card-teal" in card.get("class", []) else "card-sand",
            "date": date_value,
            "excerpt": text(summary),
            "body": details_text,
            "media": media,
            "links": links,
        })
    if len({post["id"] for post in converted}) != 20:
        raise SystemExit("Legacy post numbers are not unique. Nothing changed.")
    # Keep the source template and its original cards in a local archive for recovery.
    archive = ROOT / "blog-legacy-archive.txt"
    if archive.exists():
        raise SystemExit("Archive already exists. Nothing changed.")
    archive.write_text(source, encoding="utf-8")
    POSTS.write_text(json.dumps(existing + converted, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    updated = source[:start] + "\n" + legacy[matches[-1].end():]
    BLOG.write_text(updated, encoding="utf-8")
    print(f"Migrated {len(converted)} older articles. Total editable posts: {len(existing) + len(converted)}.")


if __name__ == "__main__":
    main()
