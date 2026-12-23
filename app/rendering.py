"""Presentation helpers retaining the team's existing page designs."""
import html
import json
import re
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import quote, unquote, urlencode, urlsplit
from flask import render_template, request
from werkzeug.local import LocalProxy
from outreach_forms import FORMS as DEFAULT_FORMS, RESPONSE_NOTE
from . import store, showcase
from .media import valid_media as _valid_site_media, ALLOWED_UPLOAD_TYPES
from .db import get_db
from .pagination import normalize_text, page_offset
from .services import (_load_posts, _load_robots, _load_season_data, _load_home_data,
                       _load_about_data, _load_member_accounts, _load_outreach_responses)
FORMS = LocalProxy(lambda: store.setting('forms', DEFAULT_FORMS))
SITE_DIR = Path(__file__).resolve().parent.parent

def _escape(value: str) -> str:
    return html.escape(value, quote=True)

def _document_title(value: object, default: str) -> str:
    title = str(value or default).strip()
    title = re.sub(r'(?:\s*\|\s*(?:Surf Robotics|FTC Team))+$', '', title, flags=re.IGNORECASE).strip()
    return default if not title or title.casefold() == 'surf robotics' else title

def _display_date(iso_date: str) -> str:
    parsed = date.fromisoformat(iso_date)
    return parsed.strftime("%A, %B %d, %Y").replace(" 0", " ")


def _display_timestamp(value: object) -> str:
    raw = str(value or '')
    try:
        parsed = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(ZoneInfo('America/Los_Angeles')).strftime('%b %d, %Y · %I:%M %p %Z')
    except (TypeError, ValueError, OverflowError):
        cleaned = raw.replace('T', ' ', 1)
        return re.sub(r'(?:Z|[+-]\d{2}:?\d{2})$', '', cleaned).strip()

def _collect_editor_rows(
    form: dict[str, str], prefix: str, fields: tuple[str, ...]
) -> list[dict[str, str]]:
    pattern = re.compile(rf"^{re.escape(prefix)}__(\d+)__([a-z_]+)$")
    rows: dict[int, dict[str, str]] = {}
    for name, value in form.items():
        match = pattern.fullmatch(name)
        if match and match.group(2) in fields:
            rows.setdefault(int(match.group(1)), {})[match.group(2)] = value.strip()
    return [
        row for _, row in sorted(rows.items())
        if any(value for value in row.values())
    ]

def _paragraphs(text: str) -> str:
    blocks = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    return "\n".join(
        f"<p>{_escape(block).replace(chr(10), '<br>')}</p>" for block in blocks
    )

def _replace_dynamic_region(page: str, name: str, content: str) -> str:
    pattern = rf"<!-- DYNAMIC_{re.escape(name)}_START -->[\s\S]*?<!-- DYNAMIC_{re.escape(name)}_END -->"
    replacement = f"<!-- DYNAMIC_{name}_START -->{content}<!-- DYNAMIC_{name}_END -->"
    updated, count = re.subn(pattern, lambda _match: replacement, page, count=1)
    if count != 1:
        raise RuntimeError(f"Dynamic {name.lower()} markers are missing")
    return updated

def _safe_page_url(value: str) -> str:
    value = value.strip()
    parsed = urlsplit(value)
    if parsed.scheme == "https" and parsed.netloc and not parsed.username and not parsed.password:
        return value
    if value.startswith("/") and not value.startswith("//") and "\\" not in value:
        if all(part not in {".", ".."} for part in value.split("/")):
            return value
    return ""

def _render_home_page() -> bytes:
    from .page_editor import HOME_COPY, generated_value
    def text(key):
        return _escape(generated_value('home:' + key, HOME_COPY[key]))

    data = _load_home_data()
    season = _load_season_data()
    robots = showcase.newest_first(_load_robots())
    gallery = showcase.photos(robots)
    results = [row for row in season.get('competition_records', [])
               if isinstance(row, dict) and (row.get('result') or row.get('awards'))]
    page = render_template('index.html', event=showcase.broadcast(), results=results,
                           gallery=gallery, robots=robots)
    page = page.replace("<!-- HOME_PAGE_TITLE -->", _escape(_document_title(data.get("page_title"), "Home")), 1)

    if data.get("donation_banner_enabled"):
        donation_url = _safe_page_url(str(data.get("donation_url", "")))
        donation_link = (
            f'<a href="{_escape(donation_url)}" target="_blank" rel="noopener noreferrer" class="btn-donate">'
            f'{_escape(str(data.get("donation_button_label", "Donate Now")))}</a>'
            if donation_url else ""
        )
        donation = f'''<!-- DONATION BANNER -->
  <div class="donation-banner" id="donationBanner" role="region" aria-label="Donation request">
    <p>{_escape(str(data.get("donation_banner_text", "")))}</p>
    <div class="donation-actions">{donation_link}<button type="button" class="btn-later" id="dismissBannerBtn">{_escape(str(data.get("donation_dismiss_label", "Maybe later")))}</button></div>
  </div>'''
    else:
        donation = ""
    page = _replace_dynamic_region(page, "HOME_DONATION", donation)

    actions = []
    action_rows = data.get("hero_actions", [])
    if isinstance(action_rows, list):
        for action in action_rows:
            if not isinstance(action, dict):
                continue
            url = _safe_page_url(str(action.get("url", "")))
            label = str(action.get("label", "")).strip()
            if not url or not label:
                continue
            if action.get("season_link"):
                try:
                    short = str(_load_season_data().get("season_short", "2026–27")).strip()
                except (OSError, ValueError, json.JSONDecodeError):
                    short = "2026–27"
                label = f"{short} Season"
            style = "btn-ghost" if action.get("style") == "ghost" else "btn-primary"
            external = url.startswith("https://")
            target = ' target="_blank" rel="noopener noreferrer"' if external else ""
            actions.append(f'<a href="{_escape(url)}" class="btn {style}"{target}>{_escape(label)}</a>')
    hero_title = "<br>".join(_escape(line) for line in str(data.get("hero_title", "")).splitlines())
    default_cover = next((item for item in data.get('media', []) if isinstance(item, dict)
                          and str(item.get('type', '')).startswith('image/') and _valid_site_media(item)), None)
    cover = next((dict(url=image['url'], alt='SURF V5 robot') for image in gallery
                  if image['title'].strip().casefold() == 'surf v5'), default_cover)
    photo = ''
    if cover:
        photo = (f'<figure class="hero-photo"><img fetchpriority="high" src="{_escape(cover["url"])}" '
                 f'alt="{_escape(cover.get("alt") or "Surf Robotics robot")}"></figure>')
    hero = f'''<header class="hero">
    <div class="hero-bg"><div class="wave wave1"></div><div class="wave wave2"></div><div class="wave wave3"></div></div>
    <div class="hero-content">
      <p class="hero-eyebrow">{_escape(str(data.get("hero_eyebrow", "")))}</p>
      <h1 class="hero-title">{hero_title}</h1>
      <h2 class="hero-sub">{_escape(str(data.get("hero_subtitle", "")))}</h2>
      <div class="hero-actions">{"".join(actions)}</div>
    </div>{photo}
  </header>'''
    page = _replace_dynamic_region(page, "HOME_HERO", hero)

    media_rows = data.get("media", [])
    media_items = []
    if isinstance(media_rows, list):
        for item in media_rows:
            if not isinstance(item, dict) or item is default_cover or not _valid_site_media(item):
                continue
            if cover and item['url'] == cover['url']:
                continue
            url = _escape(str(item["url"]))
            media_type = _escape(str(item["type"]))
            alt = _escape(str(item.get("alt", "Surf Robotics media")))
            if str(item["type"]).startswith("video/"):
                element = f'<video class="responsive-media" aria-label="{alt}" controls loop playsinline preload="metadata"><source src="{url}" type="{media_type}">Your browser does not support the video tag.</video>'
            else:
                element = f'<img class="responsive-media" src="{url}" alt="{alt}" loading="lazy">'
            media_items.append(f'<div class="media-item">{element}</div>')
    media = f'<section class="home-media"><div class="container">{"".join(media_items)}</div></section>' if media_items else ""
    page = _replace_dynamic_region(page, "HOME_MEDIA", media)

    stats = data.get("stats", [])
    stat_items = []
    if isinstance(stats, list):
        for item in stats:
            if isinstance(item, dict) and (item.get("value") or item.get("label")):
                if str(item.get('label', '')).lower() == 'robots' and robots:
                    item = dict(item, label='Robot versions', value=len(robots))
                stat_items.append(f'<div class="stat"><span class="stat-num">{_escape(str(item.get("value", "")))}</span><span class="stat-label">{_escape(str(item.get("label", "")))}</span></div>')
    stats_html = '<section class="stats-bar">' + '<div class="stat-divider"></div>'.join(stat_items) + '</section>' if stat_items else ""
    page = _replace_dynamic_region(page, "HOME_STATS", stats_html)

    cards = []
    highlights = data.get("highlights", [])
    if isinstance(highlights, list):
        for index, item in enumerate(highlights):
            if isinstance(item, dict) and (item.get("title") or item.get("description")):
                card_style = "card-teal" if index % 2 == 0 else "card-sand"
                cards.append(f'<div class="card {card_style}"><div class="card-icon"></div><h3>{_escape(str(item.get("title", "")))}</h3><p>{_escape(str(item.get("description", ""))).replace(chr(10), "<br>")}</p></div>')
    highlights_title = "<br>".join(_escape(line) for line in str(data.get("highlights_title", "")).splitlines())
    highlights_html = f'<section class="section highlights"><div class="container"><p class="section-eyebrow">{_escape(str(data.get("highlights_eyebrow", "")))}</p><h2 class="section-title">{highlights_title}</h2><div class="cards-grid">{"".join(cards)}</div></div></section>'
    page = _replace_dynamic_region(page, "HOME_HIGHLIGHTS", highlights_html)

    full_years = str(season.get("season_full", "2026–2027")).split("–")
    if len(full_years) != 2:
        full_years = str(season.get("season_full", "2026-2027")).split("-")
    season_title = "<br>".join(_escape(part.strip()) for part in full_years)
    game_name = _escape(str(season.get("game_name", "")))
    season_teaser = f'<section class="section season-teaser"><div class="container season-teaser-inner"><div class="season-teaser-text"><p class="section-eyebrow">{text("current_season")}</p><h2 class="section-title">{season_title}<br>{game_name}</h2><p>{_escape(str(data.get("season_teaser_description", ""))).replace(chr(10), "<br>")}</p></div></div></section>'
    page = _replace_dynamic_region(page, "HOME_SEASON", season_teaser)

    rows = get_db().execute("SELECT payload FROM posts WHERE status='published' ORDER BY date DESC, position, id LIMIT 3").fetchall()
    cards = []
    for row in rows:
        post = json.loads(row['payload'])
        post_id = re.sub(r'[^a-zA-Z0-9_-]', '', str(post.get('id', '')))
        if not post_id:
            continue
        date_value = str(post.get('date', ''))
        try:
            date_label = _display_date(date_value) if date_value else ''
        except ValueError:
            date_label = ''
        meta = ' ? '.join(filter(None, [str(post.get('category', '')), date_label]))
        cards.append(f'''<article class="home-update-card"><p class="home-update-meta">{_escape(meta)}</p>
          <h3>{_escape(str(post.get('title', 'Untitled')))}</h3>
          <p>{_escape(str(post.get('excerpt', '')))}</p>
          <a href="/blog#post-{_escape(post_id)}">{text("read_post")} <span aria-hidden="true">&rarr;</span></a></article>''')
    empty_updates = '<p>' + text('no_posts') + '</p>'
    updates = f'''<section class="section blog-teaser" aria-labelledby="home-updates-title"><div class="container">
      <div class="blog-teaser-header"><div><p class="section-eyebrow">{_escape(str(data.get('latest_updates_eyebrow') or 'Latest Updates'))}</p><h2 class="section-title-sm" id="home-updates-title">{text("updates_title")}</h2></div>
      <a class="btn btn-primary" href="/blog">{text("view_posts")}</a></div>
      {('<div class="home-updates-grid">' + ''.join(cards) + '</div>') if cards else empty_updates}
    </div></section>'''
    page = _replace_dynamic_region(page, "HOME_UPDATES", updates)
    return page.encode("utf-8")

def _render_about_page() -> bytes:
    page = render_template("about.html")
    data = _load_about_data()
    page = page.replace("<!-- ABOUT_PAGE_TITLE -->", _escape(_document_title(data.get("page_title"), "About Us")), 1)
    page = page.replace("<!-- ABOUT_HERO_EYEBROW -->", _escape(str(data.get("hero_eyebrow", "Who We Are"))), 1)
    page = page.replace("<!-- ABOUT_HERO_TITLE -->", _escape(str(data.get("hero_title", "About Us"))), 1)

    facts = data.get("story_facts", [])
    fact_items = "".join(
        f'<div class="sv-block sv-block{(index % 3) + 1}">{_escape(str(item.get("text", "")))}</div>'
        for index, item in enumerate(facts)
        if isinstance(item, dict) and item.get("text")
    ) if isinstance(facts, list) else ""
    socials = data.get("socials", [])
    social_links = "".join(
        f'<a href="{_escape(url)}" class="btn btn-primary" target="_blank" rel="noopener noreferrer">{_escape(str(item.get("label", "Social link")))}</a>'
        for item in socials
        if isinstance(item, dict) and (url := _safe_page_url(str(item.get("url", "")))) and url.startswith("https://")
    ) if isinstance(socials, list) else ""

    def people_cards(items: object, mentors: bool = False) -> str:
        if not isinstance(items, list):
            return ""
        cards = []
        for item in items:
            if not isinstance(item, dict):
                continue
            initials = _escape(str(item.get("initials", "")))
            name = _escape(str(item.get("name", "")))
            role = _escape(str(item.get("role", "")))
            bio = _paragraphs(str(item.get("bio", "")))
            try:
                hue = max(0, min(359, int(item.get("hue", 195))))
            except (TypeError, ValueError):
                hue = 195
            avatar = f'<div class="team-avatar" style="--avatar-hue:{hue}{"; font-size:1.4rem" if mentors else ""}">{initials}</div>'
            role_html = f'<span class="team-role">{role}</span>' if role else ""
            if mentors:
                cards.append(f'<div class="mentor-card">{avatar}<div><h4>{name}</h4>{role_html}{bio}</div></div>')
            else:
                cards.append(f'<div class="team-card">{avatar}<h4>{name}</h4>{role_html}{bio}</div>')
        return "".join(cards)

    values = data.get("values", [])
    value_items = "".join(
        f'<div class="value-item"><span class="value-num">{index:02d}</span><h4>{_escape(str(item.get("title", "")))}</h4>{_paragraphs(str(item.get("description", "")))}</div>'
        for index, item in enumerate(values, 1)
        if isinstance(item, dict) and (item.get("title") or item.get("description"))
    ) if isinstance(values, list) else ""

    content = f'''<!-- STORY -->
<section class="section"><div class="container two-col"><div class="two-col-text">
  <p class="section-eyebrow">{_escape(str(data.get("story_eyebrow", "Our Story")))}</p>
  <h2 class="section-title-sm">{_escape(str(data.get("story_title", "")))}</h2>
  {_paragraphs(str(data.get("story_text", "")))}
</div><div class="two-col-visual"><div class="story-visual">{fact_items}</div></div></div></section>
<section class="section"><div class="container two-col"><div class="two-col-text">
  <h2 class="section-title-sm">{_escape(str(data.get("socials_title", "Our Socials")))}</h2>{social_links}
</div></div></section>
<section class="section section-teal"><div class="container mission-inner">
  <h2 class="mission-quote">{_escape(str(data.get("mission_quote", "")))}</h2>
  <p class="mission-sub">{_escape(str(data.get("mission_subtitle", "")))}</p>
</div></section>
<section class="section"><div class="container"><p class="section-eyebrow">{_escape(str(data.get("team_eyebrow", "The People")))}</p>
  <h2 class="section-title-sm">{_escape(str(data.get("team_title", "Meet the Team")))}</h2><div class="team-grid">{people_cards(data.get("team_members"))}</div>
</div></section>
<section class="section" id="team-photos"><div class="container">
  <h2 class="section-title-sm">Team Photos</h2>
  <div class="event-photos">
    <a href="/static/photos/surf-field.jpg"><img loading="lazy" width="1800" height="1350" src="/static/photos/surf-field.jpg" alt="SURF teammates positioning their robot on the competition field"></a>
    <a href="/static/photos/surf-team.jpg"><img loading="lazy" width="1800" height="1350" src="/static/photos/surf-team.jpg" alt="The SURF Robotics team in blue hoodies holding their robot"></a>
  </div>
</div></section>
<section class="section section-sand"><div class="container"><p class="section-eyebrow">{_escape(str(data.get("mentors_eyebrow", "Guidance")))}</p>
  <h2 class="section-title-sm">{_escape(str(data.get("mentors_title", "Our Mentors")))}</h2><div class="mentors-grid">{people_cards(data.get("mentors"), mentors=True)}</div>
</div></section>
<section class="section"><div class="container"><p class="section-eyebrow">{_escape(str(data.get("values_eyebrow", "What Drives Us")))}</p>
  <h2 class="section-title-sm">{_escape(str(data.get("values_title", "Our Values")))}</h2><div class="values-grid">{value_items}</div>
</div></section>'''
    page = _replace_dynamic_region(page, "ABOUT", content)
    return page.encode("utf-8")

def _site_editor_field(name: str, label: str, value: str = "", kind: str = "text", limit: int = 200) -> str:
    escaped_name = _escape(name)
    escaped_label = _escape(label)
    escaped_value = _escape(value)
    if kind == "checkbox":
        control = f'<input type="checkbox" name="{escaped_name}" value="1" {"checked" if value.lower() in {"1", "true", "on"} else ""}>'
    elif kind == "textarea":
        control = f'<textarea name="{escaped_name}" maxlength="{limit}" rows="4">{escaped_value}</textarea>'
    elif kind == "url":
        control = f'<input name="{escaped_name}" type="url" maxlength="{limit}" value="{escaped_value}">'
    else:
        control = f'<input name="{escaped_name}" maxlength="{limit}" value="{escaped_value}">'
    return f'<label>{escaped_label}{control}</label>'

def _site_editor_repeater(
    prefix: str,
    title: str,
    rows: object,
    fields: tuple[tuple[str, str, str, int], ...],
    add_label: str,
) -> str:
    row_data = rows if isinstance(rows, list) else []
    if not row_data:
        row_data = [{}]

    def render_row(index: str, row: object) -> str:
        source = row if isinstance(row, dict) else {}
        controls = "".join(
            _site_editor_field(
                f"{prefix}__{index}__{key}", label,
                str(source.get(key, "" if kind != "checkbox" else "0")), kind, limit
            )
            for key, label, kind, limit in fields
        )
        return f'<fieldset class="site-editor-row" data-entry-index="{_escape(index)}"><legend>{_escape(title)}</legend>{controls}<button class="site-editor-row-remove" type="button" data-remove-entry>Remove</button></fieldset>'

    actual_rows = "".join(render_row(str(index), row) for index, row in enumerate(row_data))
    template_row = render_row("__INDEX__", {})
    template_row = template_row.replace('data-entry-index="__INDEX__"', 'data-entry-index="__INDEX__"')
    return f'''<div class="site-editor-repeater"><div id="{_escape(prefix)}-entries">{actual_rows}</div>
      <button class="site-editor-button" type="button" data-add-row="{_escape(prefix)}-entries" data-row-template="{_escape(prefix)}-template">{_escape(add_label)}</button>
      <template id="{_escape(prefix)}-template">{template_row}</template></div>'''

def _render_home_editor(message: str = "", error: str = "") -> str:
    data = _load_home_data()

    def value(key: str, default: str = "") -> str:
        return _escape(str(data.get(key, default)))

    notice = f'<p class="site-editor-notice error" role="alert">{_escape(error)}</p>' if error else (
        f'<p class="site-editor-notice" role="status">{_escape(message)}</p>' if message else ""
    )
    media_rows = data.get("media", [])
    media_checkboxes = []
    if isinstance(media_rows, list):
        for index, media in enumerate(media_rows):
            if isinstance(media, dict):
                media_checkboxes.append(
                    f'<label class="site-editor-media-label"><input type="checkbox" name="home_remove_media_{index}" value="1">'
                    f'<span>{_escape(str(media.get("name", media.get("alt", media.get("url", "Media")))))} · {_escape(str(media.get("url", "")))}</span></label>'
                )
    media_list = "".join(media_checkboxes) or '<p class="site-editor-help">No media is attached yet.</p>'
    stats = _site_editor_repeater("stat", "Statistic", data.get("stats"), (
        ("value", "Number or value", "text", 60), ("label", "Label", "text", 100),
    ), "Add statistic")
    actions = _site_editor_repeater("action", "Hero button", data.get("hero_actions"), (
        ("label", "Button text", "text", 100), ("url", "Link URL", "text", 2000),
        ("style", "Button style: primary or ghost", "text", 20), ("season_link", "Use current season name", "checkbox", 1),
    ), "Add hero button")
    highlights = _site_editor_repeater("highlight", "Highlight card", data.get("highlights"), (
        ("title", "Title", "text", 100), ("description", "Description", "textarea", 1200),
    ), "Add highlight")

    content = f'''{notice}
<form class="site-editor-form" action="/save-home" method="post" enctype="multipart/form-data">
  <section class="site-editor-panel"><h2>Donation banner</h2>
    <label class="site-editor-check"><input type="checkbox" name="donation_banner_enabled" value="1" {'checked' if data.get('donation_banner_enabled') else ''}>Show donation banner</label>
    {_site_editor_field('donation_banner_text', 'Banner message', value('donation_banner_text'), 'textarea', 1200)}
    <div class="site-editor-two-col">{_site_editor_field('donation_button_label', 'Button text', value('donation_button_label'), limit=100)}{_site_editor_field('donation_url', 'Donation link URL', value('donation_url'), limit=2000)}</div>
    {_site_editor_field('donation_dismiss_label', 'Dismiss button text', value('donation_dismiss_label'), limit=100)}
  </section>
  <section class="site-editor-panel"><h2>Hero</h2>
    {_site_editor_field('page_title', 'Browser page title', value('page_title'), limit=160)}
    <div class="site-editor-two-col">{_site_editor_field('hero_eyebrow', 'Small heading', value('hero_eyebrow'), limit=160)}{_site_editor_field('hero_subtitle', 'Subtitle', value('hero_subtitle'), limit=160)}</div>
    {_site_editor_field('hero_title', 'Main heading (new line creates a line break)', value('hero_title'), 'textarea', 300)}
    <h3>Hero buttons</h3>{actions}
  </section>
  <section class="site-editor-panel"><h2>Photos and videos</h2><p>Current media is shown below. Select items to remove them. New uploads allow JPG, PNG, GIF, WebP, MP4, WebM, and MOV, up to 100 MB total.</p>
    <div class="site-editor-media-list">{media_list}</div>
    <label>Add photos or videos<input type="file" name="media" multiple accept="image/jpeg,image/png,image/gif,image/webp,video/mp4,video/webm,video/quicktime"></label>
  </section>
  <section class="site-editor-panel"><h2>Team statistics</h2>{stats}</section>
  <section class="site-editor-panel"><h2>What we do</h2>
    <div class="site-editor-two-col">{_site_editor_field('highlights_eyebrow', 'Small heading', value('highlights_eyebrow'), limit=120)}{_site_editor_field('highlights_title', 'Main heading (new line creates a line break)', value('highlights_title'), 'textarea', 240)}</div>
    {highlights}
  </section>
  <section class="site-editor-panel"><h2>Current season teaser</h2>
    <p class="site-editor-help">The season name and game are read from the season editor so they update together.</p>
    {_site_editor_field('season_teaser_description', 'Description', value('season_teaser_description'), 'textarea', 1000)}
  </section>
  <section class="site-editor-panel"><h2>Latest updates</h2>
    <p class="site-editor-help">The latest published blog posts appear automatically on the home page.</p>
    {_site_editor_field('latest_updates_eyebrow', 'Small heading', value('latest_updates_eyebrow'), limit=120)}
  </section>
  <div class="site-editor-actions"><button type="submit">Save home page</button><a class="site-editor-button" href="/">View home page</a></div>
</form>'''
    template = render_template("site-content-editor.html")
    title = "Edit home page"
    template = template.replace("<!-- SITE_EDITOR_TITLE -->", title, 1)
    template = template.replace("<!-- SITE_EDITOR_TITLE -->", title, 1)
    template = template.replace("<!-- SITE_EDITOR_SUBTITLE -->", "Update the homepage content and media.", 1)
    return template.replace("<!-- SITE_EDITOR_CONTENT -->", content, 1)

def _render_about_editor(message: str = "", error: str = "") -> str:
    data = _load_about_data()

    def value(key: str, default: str = "") -> str:
        return _escape(str(data.get(key, default)))

    notice = f'<p class="site-editor-notice error" role="alert">{_escape(error)}</p>' if error else (
        f'<p class="site-editor-notice" role="status">{_escape(message)}</p>' if message else ""
    )
    facts = _site_editor_repeater("fact", "Story fact", data.get("story_facts"), (
        ("text", "Fact text", "text", 100),
    ), "Add fact")
    socials = _site_editor_repeater("social", "Social link", data.get("socials"), (
        ("label", "Link text", "text", 100), ("url", "HTTPS URL", "url", 2000),
    ), "Add social link")
    team = _site_editor_repeater("member", "Team member", data.get("team_members"), (
        ("initials", "Avatar initials", "text", 8), ("name", "Name", "text", 120),
        ("role", "Role", "text", 120), ("bio", "Biography", "textarea", 3000), ("hue", "Avatar hue (0–359)", "text", 3),
    ), "Add team member")
    mentors = _site_editor_repeater("mentor", "Mentor", data.get("mentors"), (
        ("initials", "Avatar initials", "text", 8), ("name", "Name", "text", 120),
        ("role", "Role", "text", 160), ("bio", "Biography", "textarea", 3000), ("hue", "Avatar hue (0–359)", "text", 3),
    ), "Add mentor")
    values = _site_editor_repeater("value", "Team value", data.get("values"), (
        ("title", "Value title", "text", 120), ("description", "Description", "textarea", 1200),
    ), "Add value")

    content = f'''{notice}
<form class="site-editor-form" action="/save-about" method="post">
  <section class="site-editor-panel"><h2>Page heading</h2>
    {_site_editor_field('page_title', 'Browser page title', value('page_title'), limit=160)}
    <div class="site-editor-two-col">{_site_editor_field('hero_eyebrow', 'Small heading', value('hero_eyebrow'), limit=120)}{_site_editor_field('hero_title', 'Main heading', value('hero_title'), limit=120)}</div>
  </section>
  <section class="site-editor-panel"><h2>Our story</h2>
    <div class="site-editor-two-col">{_site_editor_field('story_eyebrow', 'Small heading', value('story_eyebrow'), limit=120)}{_site_editor_field('story_title', 'Section title', value('story_title'), limit=160)}</div>
    {_site_editor_field('story_text', 'Story (separate paragraphs with a blank line)', value('story_text'), 'textarea', 5000)}{facts}
  </section>
  <section class="site-editor-panel"><h2>Social links</h2>
    {_site_editor_field('socials_title', 'Section title', value('socials_title'), limit=120)}{socials}
  </section>
  <section class="site-editor-panel"><h2>Mission</h2>
    {_site_editor_field('mission_quote', 'Mission statement', value('mission_quote'), 'textarea', 500)}
    {_site_editor_field('mission_subtitle', 'Supporting text', value('mission_subtitle'), 'textarea', 500)}
  </section>
  <section class="site-editor-panel"><h2>Team members</h2>
    <div class="site-editor-two-col">{_site_editor_field('team_eyebrow', 'Small heading', value('team_eyebrow'), limit=120)}{_site_editor_field('team_title', 'Section title', value('team_title'), limit=120)}</div>{team}
  </section>
  <section class="site-editor-panel"><h2>Mentors</h2>
    <div class="site-editor-two-col">{_site_editor_field('mentors_eyebrow', 'Small heading', value('mentors_eyebrow'), limit=120)}{_site_editor_field('mentors_title', 'Section title', value('mentors_title'), limit=120)}</div>{mentors}
  </section>
  <section class="site-editor-panel"><h2>Team values</h2>
    <div class="site-editor-two-col">{_site_editor_field('values_eyebrow', 'Small heading', value('values_eyebrow'), limit=120)}{_site_editor_field('values_title', 'Section title', value('values_title'), limit=120)}</div>{values}
  </section>
  <div class="site-editor-actions"><button type="submit">Save About page</button><a class="site-editor-button" href="/about">View About page</a></div>
</form>'''
    template = render_template("site-content-editor.html")
    title = "Edit About page"
    template = template.replace("<!-- SITE_EDITOR_TITLE -->", title, 1)
    template = template.replace("<!-- SITE_EDITOR_TITLE -->", title, 1)
    template = template.replace("<!-- SITE_EDITOR_SUBTITLE -->", "Update the team story, profiles, mission, and values.", 1)
    return template.replace("<!-- SITE_EDITOR_CONTENT -->", content, 1)

def _render_post(post: dict, comments=()) -> str:
    from .page_editor import BLOG_COPY, generated_value
    def text(key):
        return _escape(generated_value('blog:' + key, BLOG_COPY[key]))

    title = _escape(str(post.get("title", "")))
    category = _escape(str(post.get("category", "Team News")))
    category_value = category.lower()
    theme = post.get("theme", "card-sand")
    if theme not in {"card-sand", "card-teal"}:
        theme = "card-sand"
    iso_date = str(post.get("date", ""))
    try:
        display_date = _escape(_display_date(iso_date)) if iso_date else ""
    except ValueError:
        iso_date = ""
        display_date = ""
    date_html = f'<time datetime="{_escape(iso_date)}">{display_date}</time>' if iso_date else ""
    excerpt = _escape(str(post.get("excerpt", ""))).replace("\n", "<br>")
    body = str(post.get("body", ""))
    post_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(post.get("id", ""))) or uuid.uuid4().hex
    heading_id = f"post-{post_id}"

    details = ""
    if body.strip():
        details = f"""
            <details class="blog-details">
              <summary>
                <span class="label-open">{text("read_more")}</span>
                <span class="label-close">{text("read_less")}</span>
              </summary>
              {_paragraphs(body)}
            </details>"""

    media_html = ""
    for media in post.get("media", []):
        if not isinstance(media, dict):
            continue
        media_url = str(media.get("url", ""))
        media_type = str(media.get("type", ""))
        media_name = _escape(str(media.get("name", "Uploaded media")))
        local_name = unquote(media_url.removeprefix("/"))
        stored_upload = re.fullmatch(r"/uploads/[a-f0-9]{32}\.(?:jpg|png|gif|webp|mp4|webm|mov)", media_url)
        legacy_asset = _valid_site_media(media)
        if not (stored_upload or legacy_asset):
            continue
        media_url = _escape(media_url)
        if media_type.startswith("video/"):
            media_html += f'<video class="blog-media" controls preload="none"><source src="{media_url}" type="{_escape(media_type)}">{media_name}</video>'
        elif media_type.startswith("image/"):
            media_html += f'<img class="blog-media" src="{media_url}" alt="{media_name}" loading="lazy">'
    if media_html:
        media_html = f'<div class="blog-media-grid">{media_html}</div>'
    links_html = "".join(
        f'<a class="btn btn-primary" href="{_escape(str(link["url"]))}" target="_blank" rel="noopener noreferrer">{_escape(str(link["label"]))}</a>'
        for link in post.get("links", [])
        if isinstance(link, dict) and str(link.get("url", "")).startswith("https://")
    )
    if links_html:
        links_html = f'<div class="blog-actions">{links_html}</div>'

    comment_rows = []
    for comment in comments:
        created_at = str(comment.get('created_at', ''))
        comment_date = _display_timestamp(created_at)
        reply_rows = []
        for reply in comment.get('replies', []):
            edited_label = (
                '<small class="blog-comment-edited">Edited '
                + _escape(_display_timestamp(reply.get('updated_at', ''))) + '</small>'
                if reply.get('updated_at') else ''
            )
            reply_rows.append(
                f'<div class="blog-comment-reply"><div class="blog-comment-meta"><strong>SURF Robotics Team</strong>'
                f'<time>{_escape(_display_timestamp(reply.get("created_at", "")))}</time>{edited_label}</div>'
                f'<p>{_escape(str(reply.get("body", ""))).replace(chr(10), "<br>")}</p></div>'
            )
        replies_html = ''.join(reply_rows)
        comment_rows.append(
            f'<li class="blog-comment"><div class="blog-comment-meta"><strong>{_escape(str(comment.get("display_name", "Anonymous")))}</strong>'
            f'<time datetime="{_escape(created_at)}">{_escape(comment_date)}</time></div>'
            f'<p>{_escape(str(comment.get("body", ""))).replace(chr(10), "<br>")}</p>{replies_html}</li>'
        )
    comment_count = len(comment_rows)
    comments_label = f'{comment_count} comment' + ('' if comment_count == 1 else 's')
    no_comments = '<p class="blog-no-comments">' + text('no_comments') + '</p>'
    comments_html = f'''<details class="blog-comments">
      <summary><span class="blog-comments-show">{text("show_more")}</span><span class="blog-comments-hide">{text("show_less")}</span><small>{comments_label}</small></summary>
      <div class="blog-comments-content">
      {('<ol class="blog-comment-list">' + ''.join(comment_rows) + '</ol>') if comment_rows else no_comments}
      <form action="/blog/comment" method="post" class="blog-comment-form">
        <input type="hidden" name="post_id" value="{_escape(post_id)}">
        <div class="blog-comment-honeypot" aria-hidden="true"><label>Leave this empty<input name="website" tabindex="-1" autocomplete="off"></label></div>
        <label class="blog-comment-name">{text("name")}<input name="name" maxlength="60" autocomplete="name"></label>
        <div class="blog-comment-compose"><label>{text("comment")}<textarea name="comment" minlength="2" maxlength="1200" rows="1" required></textarea></label><button type="submit">{text("submit")}</button></div>
      </form>
      </div>
    </details>'''

    return f"""
          <article class="card {theme} blog-card" aria-labelledby="{heading_id}">
            <div class="blog-meta">
              <span class="blog-category" data-category="{_escape(category_value)}">{category}</span>
              {date_html}
            </div>
            <h3 id="{heading_id}">{title}</h3>
            <p>{excerpt}</p>
            {media_html}
            {details}
            {links_html}
            {comments_html}
          </article>
"""

BLOG_PAGE_SIZE = 6


def blog_filters(args):
    mode = args.get('date_mode', 'all')
    return {
        'q': args.get('q', '')[:500],
        'topic': args.get('topic', 'all')[:120],
        'date_mode': mode if mode in ('all', 'day', 'range') else 'all',
        'day': args.get('day', '')[:10],
        'from': args.get('from', '')[:10],
        'to': args.get('to', '')[:10],
    }


def blog_page(args):
    """Fetch and render only the requested published posts and their comments."""
    filters = blog_filters(args)
    offset = page_offset(args)
    db = get_db()
    db.create_function('surf_normalize', 1, normalize_text, deterministic=True)
    where = ["status='published'"]
    params = []
    query = normalize_text(filters['q'])
    if query:
        where.append("(instr(surf_normalize(title), ?) > 0 OR instr(surf_normalize(coalesce(json_extract(payload, '$.excerpt'), '') || ' ' || coalesce(json_extract(payload, '$.body'), '')), ?) > 0)")
        params.extend((query, query))
    topic = normalize_text(filters['topic'])
    if topic != 'all':
        where.append('surf_normalize(category) = ?')
        params.append(topic)
    if filters['date_mode'] == 'day' and filters['day']:
        where.append('date = ?')
        params.append(filters['day'])
    elif filters['date_mode'] == 'range':
        if filters['from']:
            where.append('date >= ?')
            params.append(filters['from'])
        if filters['to']:
            where.append("date != '' AND date <= ?")
            params.append(filters['to'])
    clause = ' AND '.join(where)
    total = db.execute(f'SELECT COUNT(*) FROM posts WHERE {clause}', params).fetchone()[0]
    posts = [json.loads(row['payload']) for row in db.execute(
        f'SELECT payload FROM posts WHERE {clause} ORDER BY position,id LIMIT ? OFFSET ?',
        (*params, BLOG_PAGE_SIZE, offset),
    )]
    comments_by_post = {}
    post_ids = [str(post.get('id', '')) for post in posts if post.get('id')]
    if post_ids:
        placeholders = ','.join('?' for _ in post_ids)
        for row in get_db().execute(
            f"SELECT id,post_id,display_name,body,created_at FROM blog_comments WHERE status='approved' AND post_id IN ({placeholders}) ORDER BY created_at,id",
            post_ids,
        ):
            comments_by_post.setdefault(row['post_id'], []).append(dict(row))
    comment_ids = [comment['id'] for group in comments_by_post.values() for comment in group]
    if comment_ids:
        placeholders = ','.join('?' for _ in comment_ids)
        replies_by_comment = {}
        for row in get_db().execute(
            f'SELECT id,comment_id,body,created_at,updated_at FROM blog_comment_replies WHERE comment_id IN ({placeholders}) ORDER BY created_at,id',
            comment_ids,
        ):
            replies_by_comment.setdefault(row['comment_id'], []).append(dict(row))
        for group in comments_by_post.values():
            for comment in group:
                comment['replies'] = replies_by_comment.get(comment['id'], [])
    cards = ''.join(_render_post(post, comments_by_post.get(str(post.get('id', '')), ())) for post in posts)
    next_offset = offset + len(posts) if posts and offset + len(posts) < total else None
    return {'html': cards, 'total': total, 'next_offset': next_offset, 'offset': offset, 'filters': filters}


def _render_blog() -> bytes:
    result = blog_page(request.args)
    categories = ['Software', 'Hardware', 'Design', 'Website']
    known = {category.casefold() for category in categories}
    extras = {str(row['category']).strip() for row in get_db().execute(
        "SELECT DISTINCT category FROM posts WHERE status='published'"
    ) if str(row['category']).strip() and str(row['category']).strip().casefold() not in known}
    categories.extend(sorted(extras, key=str.casefold))
    params = dict(result['filters'], offset=result['next_offset'])
    next_url = '/blog?' + urlencode(params) if result['next_offset'] is not None else ''
    template = render_template('blog.html', page_meta=store.page('blog'), blog_page=result,
                               blog_categories=categories, blog_next_url=next_url)
    marker = '<!-- DYNAMIC_POSTS -->'
    if marker not in template:
        raise RuntimeError('The dynamic post marker is missing from blog.html')
    return template.replace(marker, result['html'], 1).encode('utf-8')

def _robot_media_html(media: dict) -> str:
    media_url = str(media.get("url", ""))
    media_type = str(media.get("type", ""))
    if media_type not in ALLOWED_UPLOAD_TYPES:
        return ""
    local_name = unquote(media_url.removeprefix("/"))
    stored_upload = re.fullmatch(
        r"/uploads/[a-f0-9]{32}\.(?:jpg|png|gif|webp|mp4|webm|mov)",
        media_url,
    )
    legacy_asset = _valid_site_media(media)
    if not (stored_upload or legacy_asset):
        return ""

    safe_url = _escape(media_url)
    name = _escape(str(media.get("name", "Robot media")))
    caption = str(media.get("caption", "")).strip()
    if media_type.startswith("video/"):
        element = (
            f'<video class="robot-record-media-element" controls muted playsinline preload="metadata">'
            f'<source src="{safe_url}" type="{_escape(media_type)}">Your browser does not support HTML video.</video>'
        )
    else:
        element = f'<img class="robot-record-media-element" src="{safe_url}" alt="{name}" loading="lazy">'
    caption_html = f'<figcaption>{_escape(caption)}</figcaption>' if caption else ""
    return f'<figure class="robot-record-figure">{element}{caption_html}</figure>'

def _render_robot_page() -> bytes:
    robots = showcase.newest_first(_load_robots())
    for robot in robots:
        description = _paragraphs(str(robot.get("description", "")))
        robot["description_html"] = re.sub(
            r"(<p>|<br>)(Problem|Change|Result):", r'\1<strong class="robot-\2">\2:</strong>', description
        )
        media = robot.get("media", [])
        robot["media_html"] = "".join(
            _robot_media_html(item) for item in media if isinstance(item, dict)
        ) if isinstance(media, list) else ""
    return render_template("robot.html", page_meta=store.page("robot"), robots=robots).encode("utf-8")

def _render_season_page() -> bytes:
    from .page_editor import SEASON_COPY, generated_value
    def text(key):
        return _escape(generated_value('season:' + key, SEASON_COPY[key]))

    page = render_template("season.html")
    data = _load_season_data()
    short = str(data.get("season_short", "2026–27")).strip() or "2026–27"
    full = str(data.get("season_full", "2026–2027")).strip() or "2026–2027"
    hero_title = str(data.get("hero_title", "This Season")).strip() or "This Season"
    hero_subtitle = str(data.get("hero_subtitle", "")).strip()
    game_name = str(data.get("game_name", "")).strip()
    game_description = _paragraphs(str(data.get("game_description", "")))
    design_title = str(data.get("design_title", "Design Process")).strip() or "Design Process"
    design_intro = _paragraphs(str(data.get("design_intro", "")))

    process_entries = data.get("process_entries", [])
    timeline = []
    if isinstance(process_entries, list):
        for index, entry in enumerate(process_entries, 1):
            if not isinstance(entry, dict):
                continue
            title = _escape(str(entry.get("title", "")).strip())
            entry_date = _escape(str(entry.get("date", "")).strip())
            description = _paragraphs(str(entry.get("description", "")))
            if not (title or entry_date or description):
                continue
            timeline.append(
                f'<div class="tl-item"><div class="tl-marker">{index:02d}</div>'
                f'<div class="tl-content"><h4>{title or text("team_update")}</h4>'
                f'<span class="tl-date">{entry_date}</span>{description}</div></div>'
            )
    timeline_html = "".join(timeline) or '<p class="season-empty">' + text('no_design') + '</p>'

    records = data.get("competition_records", [])
    record_cards = []
    if isinstance(records, list):
        for record in records:
            if not isinstance(record, dict):
                continue
            event = _escape(str(record.get("event", "Competition")))
            event_date = _escape(str(record.get("date", "")))
            result = _escape(str(record.get("result", "")))
            record_text = _escape(str(record.get("record", "")))
            awards = _escape(str(record.get("awards", "")))
            event_date_html = f"<time>{event_date}</time>" if event_date else ""
            details = "".join(
                f'<p class="season-result-detail">{label}: {value}</p>'
                for label, value in ((text('result'), result), (text('record'), record_text), (text('awards'), awards))
                if value
            )
            record_cards.append(
                f'<article class="season-result-card"><div class="season-result-meta">'
                f'<h3>{event}</h3>{event_date_html}'
                f'</div>{details}</article>'
            )
    record_html = "".join(record_cards)
    competition_note = _paragraphs(str(data.get("competition_note", "")))
    if record_html:
        competition_html = f'<div class="season-results-grid">{record_html}</div>{competition_note}'
    else:
        competition_html = competition_note or '<p class="season-empty">' + text('no_results') + '</p>'

    notebook_title = _escape(str(data.get("notebook_title", "Engineering Notebook")))
    notebook_description = _paragraphs(str(data.get("notebook_description", "")))
    notebook_url = str(data.get("notebook_url", "")).strip()
    notebook_label = _escape(str(data.get("notebook_label", "Open notebook")))
    notebook_button = ""
    if notebook_url.startswith("https://") and urlsplit(notebook_url).netloc:
        notebook_button = (
            f'<a href="{_escape(notebook_url)}" class="btn btn-primary" '
            'target="_blank" rel="noopener noreferrer">'
            f'{notebook_label}</a>'
        )

    game_suffix = f" — {_escape(game_name)}" if game_name else ""
    content = f'''<section class="section">
  <div class="container season-content-block">
    <div class="two-col-text"><p class="section-eyebrow">{text("challenge")}</p>
      <h2 class="section-title-sm">{_escape(short)} {text("game")}{game_suffix}</h2>
      {game_description}<a class="btn btn-primary" href="/robot">{text("view_robots")}</a>
    </div>
  </div>
</section>
<section class="section">
  <div class="container">
    <p class="section-eyebrow">{text("design_history")}</p><h2 class="section-title-sm">{_escape(design_title)}</h2>
    {design_intro}<div class="timeline">{timeline_html}</div>
  </div>
</section>
<section class="section section-sand">
  <div class="container"><p class="section-eyebrow">{text("record_heading")}</p>
    <h2 class="section-title-sm">{text("results_heading")}</h2>{competition_html}
  </div>
</section>
<section class="section">
  <div class="container cta-block"><div class="cta-inner">
    <p class="section-eyebrow">{text("documentation")}</p><h2 class="section-title-sm">{notebook_title}</h2>
    {notebook_description}{notebook_button}
  </div></div>
</section>'''

    replacements = {
        "<!-- CURRENT_SEASON_TITLE -->": _escape(_document_title(f"{short} Season", "Season")),
        "<!-- CURRENT_SEASON_NAV -->": f"{_escape(short)} Season",
        "<!-- CURRENT_SEASON_FULL -->": _escape(full),
        "<!-- CURRENT_SEASON_HERO_TITLE -->": _escape(hero_title),
        "<!-- CURRENT_SEASON_HERO_SUBTITLE -->": _escape(hero_subtitle),
    }
    for marker, value in replacements.items():
        page = page.replace(marker, value, 1)
    marker_pattern = r"<!-- DYNAMIC_SEASON_START -->[\s\S]*?<!-- DYNAMIC_SEASON_END -->"
    if not re.search(marker_pattern, page):
        raise RuntimeError("The dynamic season markers are missing from season.html")
    page = re.sub(marker_pattern, lambda _match: content, page, count=1)
    year_match = re.match(r"\s*(\d{4})", full)
    copyright_year = year_match.group(1) if year_match else "2026"
    page = page.replace("© 2026 Surf Robotics", f"© {copyright_year} Surf Robotics")
    return page.encode("utf-8")

def _render_robot_editor(selected_id: str = "", message: str = "", error: str = "") -> str:
    robots = _load_robots()
    selected = next((robot for robot in robots if robot.get("id") == selected_id), None)

    def value(key: str) -> str:
        return _escape(str(selected.get(key, "") if selected else ""))

    media_rows = ""
    selected_media = selected.get("media", []) if selected else []
    if isinstance(selected_media, list):
        labels = []
        for index, media in enumerate(selected_media):
            if not isinstance(media, dict):
                continue
            url = str(media.get("url", ""))
            media_name = str(media.get("name", "Robot media"))
            caption = str(media.get("caption", ""))
            media_type = str(media.get("type", ""))
            caption_text = f" — {_escape(caption)}" if caption else ""
            labels.append(
                f'<label><input type="checkbox" name="remove_media_{index}" value="{_escape(url)}"> '
                f'{_escape(media_name)}{caption_text} '
                f'<span class="manage-help">({_escape(media_type)})</span></label>'
            )
        if labels:
            media_rows = '<fieldset class="existing-media"><legend>Attached media</legend>' + "".join(labels) + '</fieldset>'

    robot_rows = []
    for robot in robots:
        robot_id = _escape(str(robot.get("id", "")))
        title = _escape(str(robot.get("title", "Untitled robot")))
        robot_rows.append(
            f'<article class="robot-row"><div class="robot-row-head"><h3>{title}</h3>'
            f'<div class="robot-row-actions"><a class="manage-button" href="/robot/edit?edit={robot_id}">Edit</a>'
            f'<form action="/delete-robot" method="post" onsubmit="return confirm(\'Delete this robot entry?\')">'
            f'<input type="hidden" name="id" value="{robot_id}"><button class="manage-button danger" type="submit">Delete</button></form>'
            f'</div></div></article>'
        )
    rows_html = "".join(robot_rows) or '<p class="manage-empty">No robot entries yet.</p>'
    notice = f'<p class="manage-notice" role="status">{_escape(message)}</p>' if message else ""
    error_notice = f'<p class="manage-notice" role="alert">{_escape(error)}</p>' if error else ""
    content = f'''{notice}{error_notice}
<section class="manage-panel" aria-labelledby="robot-form-title">
  <h2 id="robot-form-title">{'Edit robot' if selected else 'Add a robot'}</h2>
  <form class="manage-form" action="/save-robot" method="post" enctype="multipart/form-data">
    <input type="hidden" name="id" value="{value('id')}">
    <label>Robot name<input name="title" maxlength="120" required value="{value('title')}"></label>
    <label>Description<textarea name="description" maxlength="10000" rows="7" required>{value('description')}</textarea></label>
    {media_rows}
    <label>Add photos or videos<input name="media" type="file" accept="image/jpeg,image/png,image/gif,image/webp,video/mp4,video/webm,video/quicktime" multiple></label>
    <p class="manage-help">Up to 100 MB of photos and videos per save. Existing media stays attached unless selected for removal.</p>
    <label>Caption for new media<input name="media_caption" maxlength="300" value=""></label>
    <div class="manage-actions"><button type="submit">{'Save robot changes' if selected else 'Add robot'}</button>{'<a class="manage-button" href="/robot/edit">Cancel</a>' if selected else ''}</div>
  </form>
</section>
<section class="manage-panel" aria-labelledby="robot-list-title"><h2 id="robot-list-title">Robot entries</h2>{rows_html}</section>'''
    template = render_template("robot-editor.html")
    return template.replace("<!-- ROBOT_EDITOR_CONTENT -->", content, 1)

def _render_season_editor(message: str = "", error: str = "") -> str:
    data = _load_season_data()

    def value(key: str, default: str = "") -> str:
        return _escape(str(data.get(key, default)))

    def text_area(name: str, label: str, key: str, rows: int = 5) -> str:
        return (
            f'<label>{label}<textarea name="{name}" rows="{rows}">'
            f'{value(key)}</textarea></label>'
        )

    process_rows = []
    process_entries = data.get("process_entries", [])
    if isinstance(process_entries, list):
        for index, entry in enumerate(process_entries):
            if not isinstance(entry, dict):
                continue
            process_rows.append(f'''<fieldset class="season-entry" data-entry-index="{index}"><legend>Process update</legend>
  <div class="season-two-col"><label>Stage or milestone<input name="process__{index}__title" maxlength="120" value="{_escape(str(entry.get('title', '')))}"></label>
    <label>Date or time period<input name="process__{index}__date" maxlength="100" value="{_escape(str(entry.get('date', '')))}"></label></div>
  <label>Update<textarea name="process__{index}__description" maxlength="5000" rows="4">{_escape(str(entry.get('description', '')))}</textarea></label>
  <button class="season-entry-remove" type="button" data-remove-entry>Remove update</button>
</fieldset>''')

    competition_rows = []
    competition_records = data.get("competition_records", [])
    if isinstance(competition_records, list):
        for index, record in enumerate(competition_records):
            if not isinstance(record, dict):
                continue
            competition_rows.append(f'''<fieldset class="season-entry" data-entry-index="{index}"><legend>Competition</legend>
  <div class="season-two-col"><label>Event<input name="competition__{index}__event" maxlength="160" value="{_escape(str(record.get('event', '')))}"></label>
    <label>Date<input name="competition__{index}__date" maxlength="100" value="{_escape(str(record.get('date', '')))}"></label></div>
  <div class="season-two-col"><label>Result or placement<input name="competition__{index}__result" maxlength="180" value="{_escape(str(record.get('result', '')))}"></label>
    <label>Team record<input name="competition__{index}__record" maxlength="100" value="{_escape(str(record.get('record', '')))}"></label></div>
  <label>Awards or notes<textarea name="competition__{index}__awards" maxlength="1200" rows="3">{_escape(str(record.get('awards', '')))}</textarea></label>
  <button class="season-entry-remove" type="button" data-remove-entry>Remove competition</button>
</fieldset>''')

    notice = f'<p class="season-editor-notice" role="status">{_escape(message)}</p>' if message else ""
    error_notice = f'<p class="season-editor-notice error" role="alert">{_escape(error)}</p>' if error else ""
    content = f'''{notice}{error_notice}
<form class="season-form" action="/save-season" method="post">
  <section class="season-panel"><h2>Season overview</h2>
    <p>Change the season labels and game here when you move to a new FTC season.</p>
    <div class="season-two-col"><label>Short season label<input name="season_short" maxlength="24" required value="{value('season_short', '2026–27')}"></label>
      <label>Full season years<input name="season_full" maxlength="24" required value="{value('season_full', '2026–2027')}"></label></div>
    <div class="season-two-col"><label>Page heading<input name="hero_title" maxlength="120" required value="{value('hero_title', 'This Season')}"></label>
      <label>Page subtitle<input name="hero_subtitle" maxlength="300" value="{value('hero_subtitle')}"></label></div>
  </section>
  <section class="season-panel"><h2>FTC game</h2>
    <label>Game name<input name="game_name" maxlength="120" value="{value('game_name')}"></label>
    {text_area('game_description', 'Game overview', 'game_description', 5)}
  </section>
  <section class="season-panel"><h2>Robot design and process</h2>
    <label>Section heading<input name="design_title" maxlength="120" value="{value('design_title', 'Design Process')}"></label>
    {text_area('design_intro', 'Design overview (optional)', 'design_intro', 4)}
    <h3>Process timeline</h3><p class="season-editor-help">Add or remove milestones. Leave a row blank to omit it.</p>
    <div id="process-entries">{"".join(process_rows)}</div><button type="button" id="add-process-entry">Add process update</button>
  </section>
  <section class="season-panel"><h2>Competition records</h2>
    <p class="season-editor-help">Add one entry per event. Results, team records, and awards are optional.</p>
    <div id="competition-entries">{"".join(competition_rows)}</div><button type="button" id="add-competition-entry">Add competition</button>
    {text_area('competition_note', 'Message shown below results (optional)', 'competition_note', 3)}
  </section>
  <section class="season-panel"><h2>Engineering notebook</h2>
    <label>Section heading<input name="notebook_title" maxlength="120" value="{value('notebook_title', 'Engineering Notebook')}"></label>
    {text_area('notebook_description', 'Description', 'notebook_description', 4)}
    <div class="season-two-col"><label>HTTPS notebook URL<input name="notebook_url" type="url" maxlength="2000" value="{value('notebook_url')}"></label>
      <label>Button text<input name="notebook_label" maxlength="120" value="{value('notebook_label', 'Open notebook')}"></label></div>
  </section>
  <div class="season-editor-actions"><button type="submit">Save season page</button><a class="season-button" href="/season">View season page</a></div>
</form>
<template id="process-entry-template"><fieldset class="season-entry" data-entry-index="__INDEX__"><legend>Process update</legend>
  <div class="season-two-col"><label>Stage or milestone<input name="process____INDEX____title" maxlength="120"></label>
    <label>Date or time period<input name="process____INDEX____date" maxlength="100"></label></div>
  <label>Update<textarea name="process____INDEX____description" maxlength="5000" rows="4"></textarea></label>
  <button class="season-entry-remove" type="button" data-remove-entry>Remove update</button></fieldset></template>
<template id="competition-entry-template"><fieldset class="season-entry" data-entry-index="__INDEX__"><legend>Competition</legend>
  <div class="season-two-col"><label>Event<input name="competition____INDEX____event" maxlength="160"></label>
    <label>Date<input name="competition____INDEX____date" maxlength="100"></label></div>
  <div class="season-two-col"><label>Result or placement<input name="competition____INDEX____result" maxlength="180"></label>
    <label>Team record<input name="competition____INDEX____record" maxlength="100"></label></div>
  <label>Awards or notes<textarea name="competition____INDEX____awards" maxlength="1200" rows="3"></textarea></label>
  <button class="season-entry-remove" type="button" data-remove-entry>Remove competition</button></fieldset></template>'''
    template = render_template("season-editor.html")
    return template.replace("<!-- SEASON_EDITOR_CONTENT -->", content, 1)

def _render_editor(selected_id: str = "", message: str = "", error: str = "",
                   can_delete_comments: bool | None = None) -> str:
    if can_delete_comments is None:
        from .auth import has_full_member_access
        can_delete_comments = has_full_member_access()
    posts = _load_posts()
    selected = next((post for post in posts if post.get("id") == selected_id), None)
    moderation_comments = [dict(row) for row in get_db().execute(
        'SELECT c.id,c.post_id,c.display_name,c.body,c.created_at,c.status,p.title AS post_title '
        'FROM blog_comments c LEFT JOIN posts p ON p.id=c.post_id '
        "ORDER BY CASE c.status WHEN 'pending' THEN 0 ELSE 1 END,c.created_at DESC"
    )]
    replies_by_comment = {}
    if moderation_comments:
        comment_ids = [comment['id'] for comment in moderation_comments]
        placeholders = ','.join('?' for _ in comment_ids)
        for reply in get_db().execute(
            f'SELECT id,comment_id,body,created_by,created_at,updated_at FROM blog_comment_replies WHERE comment_id IN ({placeholders}) ORDER BY created_at,id',
            comment_ids,
        ):
            replies_by_comment.setdefault(reply['comment_id'], []).append(dict(reply))
    moderation_rows_list = []
    for comment in moderation_comments:
        post_anchor = re.sub(r'[^a-zA-Z0-9_-]', '', comment['post_id'])
        reply_rows_list = []
        for reply in replies_by_comment.get(comment['id'], []):
            edited_time = (
                f'<small class="editor-comment-context">Edited {_escape(_display_timestamp(reply["updated_at"]))}</small>'
                if reply.get('updated_at') else ''
            )
            reply_rows_list.append(
                f'<div class="editor-comment-reply"><strong>{_escape(reply["created_by"] or "SURF Robotics Team")}</strong> · {_escape(_display_timestamp(reply["created_at"]))}{edited_time}'
                f'<p class="editor-comment-body">{_escape(reply["body"]).replace(chr(10), "<br>")}</p>'
                f'<details class="editor-reply-edit"><summary>Edit reply</summary>'
                f'<form action="/manage-blog-comment" method="post" class="editor-comment-reply-form editor-comment-edit-form">'
                f'<input type="hidden" name="id" value="{_escape(comment["id"])}">'
                f'<input type="hidden" name="reply_id" value="{_escape(reply["id"])}">'
                f'<label>Edit team reply<textarea name="reply" maxlength="1200" rows="2" required>{_escape(reply["body"])}</textarea></label>'
                f'<button type="submit" name="action" value="edit_reply">Save reply</button></form></details></div>'
            )
        reply_rows = ''.join(reply_rows_list) or '<p class="editor-comment-context">No team replies yet.</p>'
        delete_comment_link = (
            f'<div class="editor-comment-actions"><a class="editor-button" href="/blog/comment/delete?id={_escape(comment["id"])}">Delete</a></div>'
            if can_delete_comments else ''
        )
        moderation_rows_list.append(
            f'<article class="editor-comment-row"><div class="editor-comment-heading">'
            f'<strong>{_escape(comment["display_name"])}</strong><span class="editor-comment-status approved">Published</span></div>'
            f'<p class="editor-comment-context">On <a href="/blog#post-{_escape(post_anchor)}">{_escape(comment.get("post_title") or "Deleted post")}</a> · {_escape(_display_timestamp(comment["created_at"]))}</p>'
            f'<p class="editor-comment-body">{_escape(comment["body"]).replace(chr(10), "<br>")}</p>'
            f'{reply_rows}'
            f'<form action="/manage-blog-comment" method="post" class="editor-comment-reply-form">'
            f'<input type="hidden" name="id" value="{_escape(comment["id"])}">'
            f'<label>Reply as SURF Robotics Team<textarea name="reply" maxlength="1200" rows="2" placeholder="Write a reply to this comment" required></textarea></label>'
            f'<button type="submit" name="action" value="reply">Post reply</button></form>'
            f'{delete_comment_link}</article>'
        )
    moderation_rows = ''.join(moderation_rows_list) or '<p>No comments to review.</p>'
    def value(key: str, default: str = "") -> str:
        return _escape(str(selected.get(key, default) if selected else default))

    categories = ["Hardware", "Software", "Design", "Website", "Team News"]
    current_category = str(selected.get("category", "")) if selected else ""
    if current_category and current_category not in categories:
        categories.append(current_category)
    category_options = "".join(
        f'<option value="{_escape(item)}" {"selected" if item == current_category else ""}>{_escape(item)}</option>'
        for item in categories
    )
    media_rows = ""
    if selected:
        for media in selected.get("media", []):
            if isinstance(media, dict) and str(media.get("url", "")).startswith("/"):
                media_url = str(media["url"])
                media_type = str(media.get("type", ""))
                media_name = str(media.get("name", "media"))
                media_rows += (
                    f'<label data-preview-url="{_escape(media_url)}" '
                    f'data-preview-type="{_escape(media_type)}" '
                    f'data-preview-name="{_escape(media_name)}">'
                    f'<input type="checkbox" name="remove_media" value="{_escape(media_url)}"> '
                    f'Remove {_escape(media_name)}</label>'
                )
    existing_links = selected.get("links", []) if selected and isinstance(selected.get("links", []), list) else []
    existing_link = existing_links[0] if existing_links else {}
    existing_link_2 = existing_links[1] if len(existing_links) > 1 else {}
    search_topics = sorted(
        {str(post.get("category", "")).strip() for post in posts if str(post.get("category", "")).strip()},
        key=str.casefold,
    )
    search_topic_options = "".join(
        f'<option value="{_escape(topic)}">{_escape(topic)}</option>' for topic in search_topics
    )
    rows = "".join(
        f'<div class="editor-post" data-search="{_escape(" ".join(str(post.get(field, "")) for field in ("title", "excerpt", "body")))}"'
        f' data-topic="{_escape(str(post.get("category", "")))}" data-date="{_escape(str(post.get("date", "")))}">'
        f'<span><strong>{_escape(str(post.get("title", "Untitled")))}</strong> · {_escape(str(post.get("date", "")))} · {_escape(str(post.get("status", "published")))}</span>'
        f'<span class="editor-post-actions"><a class="editor-button" href="/blog/edit?edit={_escape(str(post.get("id", "")))}">Edit</a>'
        f'<form action="/delete-post" method="post" onsubmit="return confirm(\'Delete this post?\')">'
        f'<input type="hidden" name="id" value="{_escape(str(post.get("id", "")))}"><button type="submit">Delete</button></form></span></div>'
        for post in posts
    ) or '<p>No published posts yet.</p>'
    notice = f'<p class="editor-notice" role="alert">{_escape(error)}</p>' if error else (
        f'<p class="editor-notice" role="status">{_escape(message)}</p>' if message else ""
    )
    content = f"""{notice}
      <section class="editor-panel editor-comment-moderation" id="blog-comments" aria-label="Comment moderation">
        <h2>Comment management</h2>
        <p>{'Comments appear on the public blog as soon as they are submitted. Reply as SURF Robotics Team or delete comments.' if can_delete_comments else 'Comments appear on the public blog as soon as they are submitted. Reply as SURF Robotics Team below.'}</p>
        <div class="editor-comment-list">{moderation_rows}</div>
      </section>
      <section class="editor-panel" aria-label="Post form">
      <h2>{'Edit post' if selected else 'Publish a post'}</h2>
      <form class="editor-form" action="/publish" method="post" enctype="multipart/form-data">
        <input type="hidden" name="id" value="{value('id')}">
        <label>Title<input name="title" maxlength="120" required value="{value('title')}"></label>
        <div class="editor-grid">
          <label>Topic<select name="category" required>{category_options}</select></label>
          <label>Date<input name="date" type="date" required value="{value('date', datetime.now(__import__('zoneinfo').ZoneInfo('America/Los_Angeles')).date().isoformat())}"></label>
          <label>Card color<select name="theme"><option value="card-sand" {'selected' if value('theme') != 'card-teal' else ''}>Sand</option><option value="card-teal" {'selected' if value('theme') == 'card-teal' else ''}>Teal</option></select></label>
        </div>
        <label>Summary<textarea name="excerpt" maxlength="1200" rows="3" required>{value('excerpt')}</textarea></label>
        <label>Full post<textarea name="body" maxlength="12000" rows="8">{value('body')}</textarea></label>
        <div class="editor-grid">
          <label>Related link 1 label (optional)<input name="link_label" maxlength="120" value="{_escape(str(existing_link.get('label', '')))}"></label>
          <label>Related link 1 HTTPS URL (optional)<input name="link_url" type="url" maxlength="2000" value="{_escape(str(existing_link.get('url', '')))}"></label>
          <label>Related link 2 label (optional)<input name="link_label_2" maxlength="120" value="{_escape(str(existing_link_2.get('label', '')))}"></label>
          <label>Related link 2 HTTPS URL (optional)<input name="link_url_2" type="url" maxlength="2000" value="{_escape(str(existing_link_2.get('url', '')))}"></label>
        </div>
        {'<div class="editor-media"><p>Attached media:</p>' + media_rows + '</div>' if media_rows else ''}
        <label>Add photos or videos<input name="media" type="file" accept="image/jpeg,image/png,image/gif,image/webp,video/mp4,video/webm,video/quicktime" multiple></label>
        <p>Images and MP4/WebM/MOV videos; up to 100 MB total per upload.</p>
        <div class="editor-actions"><button type="button" id="preview-post-button" aria-controls="blog-post-preview" aria-expanded="false">Preview post</button><button type="submit" name="intent" value="draft">Save draft</button><button type="submit" name="intent" value="publish">{'Publish changes' if selected else 'Publish post'}</button>{'<a class="editor-button" href="/blog/edit">Cancel editing</a>' if selected else ''}</div>
      </form>
      <section class="editor-preview" id="blog-post-preview" aria-labelledby="blog-preview-title" hidden>
        <div class="editor-preview-heading"><h3 id="blog-preview-title" tabindex="-1">Post preview</h3><button type="button" id="close-post-preview">Close preview</button></div>
        <p class="editor-preview-note">This is how the post will appear on the public blog. It will not be published until you submit the form.</p>
        <div id="blog-preview-card"></div>
      </section>
      </section>
      <section class="editor-panel editor-post-list" aria-label="Published posts">
        <h2>Posts and drafts</h2>
        <form class="editor-filters" id="editor-filters" role="search" aria-label="Search and filter published posts">
          <label for="editor-search">Search posts
            <input id="editor-search" type="search" placeholder="Search title or content" autocomplete="off">
          </label>
          <label for="editor-topic">Topic
            <select id="editor-topic"><option value="all">All topics</option>{search_topic_options}</select>
          </label>
          <label for="editor-date-mode">Date
            <select id="editor-date-mode"><option value="all">Any date</option><option value="day">Specific day</option><option value="range">Date range</option></select>
          </label>
          <div class="editor-date-fields" id="editor-day-fields" hidden>
            <label for="editor-day">Day<input id="editor-day" type="date" disabled></label>
          </div>
          <div class="editor-date-fields" id="editor-range-fields" hidden>
            <label for="editor-from">From<input id="editor-from" type="date" disabled></label>
            <label for="editor-to">To<input id="editor-to" type="date" disabled></label>
          </div>
          <div class="editor-filter-actions">
            <p id="editor-results" role="status" aria-live="polite"></p>
            <button type="reset">Clear filters</button>
          </div>
        </form>
        <p id="editor-empty" role="status" hidden>No posts match these filters.</p>
        <div id="editor-posts">{rows}</div>
        <p><a class="editor-button" href="https://www.surfbots.org/blog">View public blog</a></p>
      </section>"""
    return render_template("blog-editor.html").replace("<!-- EDITOR_CONTENT -->", content, 1)

def _render_outreach_form(kind: str, values: dict[str, list[str]] | None = None,
                          error: str = "", success: bool = False) -> str:
    from .page_editor import OUTREACH_COPY, generated_value
    def text(key):
        return _escape(generated_value('outreach:' + key, OUTREACH_COPY[key]))

    config = FORMS[kind]
    values = values or {}
    if success:
        content = f'<div class="outreach-form-card"><h2>{text("thanks")}</h2><p>{text("sent")}</p><a class="btn btn-primary" href="/outreach">{text("back")}</a></div>'
    else:
        fields = []
        for question in config["questions"]:
            name = question["name"]
            label = _escape(question["label"])
            required = " <span aria-label=\"required\">*</span>" if question["required"] else ""
            selected = values.get(name, [])
            if question["type"] in {"checkbox", "radio"}:
                choices = "".join(
                    f'<label><input type="{question["type"]}" name="{name}" value="{_escape(option)}" {"checked" if option in selected else ""}> {_escape(option)}</label>'
                    for option in question["options"]
                )
                other = ""
                if "Other" in question["options"]:
                    other = f'<label for="{name}-other">{text("other")}<input id="{name}-other" name="{name}_other" maxlength="200" value="{_escape(values.get(name + "_other", [""])[0])}"></label>'
                fields.append(f'<fieldset class="outreach-field"><legend>{label}{required}</legend><div class="outreach-choices">{choices}</div>{other}</fieldset>')
            elif question["type"] == "textarea":
                fields.append(f'<div class="outreach-field"><label for="{name}">{label}{required}</label><textarea id="{name}" name="{name}" maxlength="4000" rows="5" {"required" if question["required"] else ""}>{_escape(selected[0] if selected else "")}</textarea></div>')
            else:
                fields.append(f'<div class="outreach-field"><label for="{name}">{label}{required}</label><input id="{name}" name="{name}" type="{question["type"]}" maxlength="200" value="{_escape(selected[0] if selected else "")}" {"required" if question["required"] else ""}></div>')
        note = ""
        if "note" in config:
            note = f'<p class="outreach-note">{_escape(config["note"])} <a href="/outreach/join">{text("application")}</a></p>'
        alert = f'<p class="outreach-status" role="alert">{_escape(error)}</p>' if error else ""
        content = f'''{alert}<form class="outreach-form-card" action="/submit-outreach" method="post">
          <input type="hidden" name="kind" value="{kind}">
          <input type="text" name="website" autocomplete="off" tabindex="-1" aria-hidden="true" style="position:absolute;left:-10000px" value="">
          <p>{text("required")}</p>
          {"".join(fields)}
          {note}
          <button type="submit">{text("send")}</button>
          <p class="outreach-note">{_escape(store.setting('response_note', RESPONSE_NOTE))}</p>
        </form>'''
    return (render_template("outreach-form.html")
            .replace("<!-- PAGE_TITLE -->", _escape(_document_title(config["title"], "Outreach form")))
            .replace("<!-- PAGE_SUBTITLE -->", _escape(config["subtitle"]))
            .replace("<!-- FORM_CONTENT -->", content))

def _validate_outreach_response(kind: str, values: dict[str, list[str]]) -> dict:
    config = FORMS[kind]
    answers = {}
    for question in config["questions"]:
        name = question["name"]
        selected = [value.strip() for value in values.get(name, []) if value.strip()]
        if question["type"] in {"checkbox", "radio"}:
            if any(value not in question["options"] for value in selected):
                raise ValueError(f"Choose a valid answer for {question['label']}")
            if question["type"] == "radio" and len(selected) > 1:
                raise ValueError(f"Choose one answer for {question['label']}")
            if "Other" in selected:
                other = values.get(name + "_other", [""])[0].strip()
                if not other or len(other) > 200:
                    raise ValueError(f"Please specify your other answer for {question['label']}")
                selected = [other if value == "Other" else value for value in selected]
            answer = selected if question["type"] == "checkbox" else (selected[0] if selected else "")
        else:
            answer = selected[0] if selected else ""
            limit = 4000 if question["type"] == "textarea" else 200
            if len(answer) > limit:
                raise ValueError(f"Your answer to {question['label']} is too long.")
            if question["type"] == "email" and answer and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", answer):
                raise ValueError("Enter a valid email address.")
        if question["required"] and not answer:
            raise ValueError(f"Please answer {question['label']}")
        answers[name] = answer
    return answers

def _render_outreach_responses(selected_kind: str = "all", deleted: bool = False) -> str:
    tabs = '<a href="/outreach-responses" class="' + ('active' if selected_kind == 'all' else '') + '">All</a>'
    for kind, config in FORMS.items():
        tabs += f'<a href="/outreach-responses?form={kind}" class="{"active" if selected_kind == kind else ""}">{_escape(config["title"])}</a>'
    responses = _load_outreach_responses()
    cards = []
    for response in responses:
        kind = response.get("kind", "")
        if kind not in FORMS or (selected_kind != "all" and selected_kind != kind):
            continue
        answers = response.get("answers", {})
        fields = "".join(
            f'<dt>{_escape(question["label"])}</dt><dd>{_escape(", ".join(answers.get(question["name"], [])) if isinstance(answers.get(question["name"]), list) else str(answers.get(question["name"], "")))}</dd>'
            for question in response.get("questions", FORMS[kind]["questions"])
        )
        delete_form = (
            '<form action="/delete-outreach-response" method="post" '
            'onsubmit="return confirm(\'Delete this response permanently?\')">'
            f'<input type="hidden" name="id" value="{_escape(str(response.get("id", "")))}">'
            f'<input type="hidden" name="form" value="{_escape(selected_kind)}">'
            '<button type="submit" class="response-delete">Delete response</button></form>'
        )
        display_time = _escape(str(response.get("submitted_at", "")).replace("T", " ", 1))
        cards.append(f'<article class="response-card"><h2>{_escape(FORMS[kind]["title"])}</h2><time>{display_time}</time><dl>{fields}</dl>{delete_form}</article>')
    content = f'<div class="responses-head"><p class="section-eyebrow">Members only</p><a class="responses-back" href="/team/outreach">Back to outreach menu</a></div><nav class="responses-tabs" aria-label="Response types">{tabs}</nav><p>{len(cards)} {"response" if len(cards) == 1 else "responses"}</p>'
    if deleted:
        content += '<p class="responses-notice" role="status">Response deleted.</p>'
    content += "".join(cards) if cards else '<p class="responses-empty">No responses here yet.</p>'
    return render_template("outreach-responses.html").replace("<!-- RESPONSES_CONTENT -->", content, 1)
