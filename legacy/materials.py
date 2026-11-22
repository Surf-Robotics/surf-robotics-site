"""Private storage and rendering for the members-only parts spreadsheet."""

from __future__ import annotations

import csv
import html
import io
import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit


BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / ".private" / "materials_spreadsheet.json"
PAGE_TEMPLATE = BASE_DIR / "materials.html"
FORM_TEMPLATE = BASE_DIR / "materials-form.html"
LOCK = RLock()
URGENCY_OPTIONS = (
    "Very Urgent (Order ASAP)", "Urgent (Try to order ASAP)", "Urgent",
    "Not Very Urgent", "Can Wait", "Can Wait For Next Batch", "Not Urgent", "Unsure",
)
ORDER_STATUS_OPTIONS = ("Yes", "No", "Out of stock", "Declined")
HEADERS = (
    ("created_at", "Timestamp"), ("email", "Email"), ("name", "Name"),
    ("vendor", "Vendor"), ("link", "Link"), ("specifications", "Specifications"),
    ("quantity", "Qty."), ("urgency", "Urgency"), ("usage", "Usage"),
    ("comments", "Comments"), ("ordered", "Ordered?"),
)


def _escape(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def load_rows() -> list[dict]:
    with LOCK:
        if not DATA_FILE.exists():
            return []
        with DATA_FILE.open("r", encoding="utf-8") as source:
            data = json.load(source)
        if isinstance(data, list):
            rows = data
        elif isinstance(data, dict):
            rows = data.get("rows", [])
        else:
            raise ValueError("materials_spreadsheet.json must contain rows")
        if not isinstance(rows, list):
            raise ValueError("materials_spreadsheet.json rows must be a list")
        normalized_rows = [row for row in rows if isinstance(row, dict)]
        for row in normalized_rows:
            status = str(row.get("ordered", "")).strip()
            row["ordered"] = status if status in ORDER_STATUS_OPTIONS else "No"
        return normalized_rows


def save_rows(rows: list[dict]) -> None:
    with LOCK:
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = DATA_FILE.with_name(f".{DATA_FILE.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, DATA_FILE)


def get_row(row_id: str) -> dict | None:
    return next((row for row in load_rows() if str(row.get("id", "")) == row_id), None)


def _display_time(value: object) -> str:
    raw = str(value or "").strip()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        hour = parsed.hour % 12 or 12
        return f"{parsed.strftime('%b %d, %Y')} {hour}:{parsed.minute:02d} {'AM' if parsed.hour < 12 else 'PM'}"
    except ValueError:
        return raw


def render_sheet(notice: str = "") -> str:
    rows = load_rows()
    rendered = []
    for row in rows:
        row_id = str(row.get("id", ""))
        text_values = [str(row.get(key, "")) for key, _label in HEADERS]
        search = _escape(" ".join(text_values))
        status = str(row.get("ordered", "No"))
        if status not in ORDER_STATUS_OPTIONS:
            status = "No"
        status_options = "".join(
            f'<option value="{_escape(option)}" {"selected" if option == status else ""}>{_escape(option)}</option>'
            for option in ORDER_STATUS_OPTIONS
        )
        cells = [f'<td><time>{_escape(_display_time(row.get("created_at", "")))}</time></td>']
        for key in ("email", "name", "vendor"):
            cells.append(f'<td>{_escape(row.get(key, ""))}</td>')
        link = str(row.get("link", ""))
        parsed_link = urlsplit(link)
        link_cell = (
            f'<a href="{_escape(link)}" target="_blank" rel="noopener noreferrer">Open item</a>'
            if parsed_link.scheme == "https" and parsed_link.netloc else _escape(link)
        )
        cells.append(f'<td class="materials-link">{link_cell}</td>')
        for key in ("specifications", "quantity", "urgency", "usage", "comments"):
            cells.append(f'<td>{_escape(row.get(key, ""))}</td>')
        actions = f'''<td class="materials-actions">
          <form action="/update-material-status" method="post" class="materials-status-form">
            <input type="hidden" name="id" value="{_escape(row_id)}">
            <label class="visually-hidden" for="status-{_escape(row_id)}">Order status</label>
            <select id="status-{_escape(row_id)}" name="ordered">{status_options}</select>
            <button type="submit">Save</button>
          </form>
          <a class="materials-button" href="/materials/edit?id={_escape(row_id)}">Edit</a>
          <form action="/delete-material" method="post" onsubmit="return confirm('Delete this materials row?')">
            <input type="hidden" name="id" value="{_escape(row_id)}"><button class="materials-delete" type="submit">Delete</button>
          </form>
        </td>'''
        status_class = "declined" if status == "Declined" else ""
        cells.append(f'<td><span class="materials-status-badge {status_class}">{_escape(status)}</span></td>')
        cells.append(actions)
        rendered.append(f'<tr data-search="{search}" data-ordered="{_escape(status.lower())}">{"".join(cells)}</tr>')

    body = "\n".join(rendered) or '<tr><td colspan="12" class="materials-empty">No parts requests have been added.</td></tr>'
    page = PAGE_TEMPLATE.read_text(encoding="utf-8")
    page = page.replace("<!-- MATERIALS_NOTICE -->", f'<p class="materials-notice" role="status">{_escape(notice)}</p>' if notice else "", 1)
    page = page.replace("<!-- MATERIALS_COUNT -->", str(len(rows)), 1)
    page = page.replace("<!-- MATERIALS_ROWS -->", body, 1)
    return page


def render_form(row: dict | None = None, error: str = "", success: bool = False,
                editing: bool | None = None) -> str:
    record = row or {}
    editing = row is not None if editing is None else editing
    template = FORM_TEMPLATE.read_text(encoding="utf-8")
    values = {key: _escape(record.get(key, "")) for key, _label in HEADERS}
    status = str(record.get("ordered", "No"))
    if status not in ORDER_STATUS_OPTIONS:
        status = "No"
    status_options = "".join(
        f'<option value="{_escape(option)}" {"selected" if option == status else ""}>{_escape(option)}</option>'
        for option in ORDER_STATUS_OPTIONS
    )
    urgency_options = "".join(
        f'<option value="{_escape(option)}" {"selected" if option == record.get("urgency") else ""}>{_escape(option)}</option>'
        for option in URGENCY_OPTIONS
    )
    error_html = f'<p class="materials-form-alert" role="alert">{_escape(error)}</p>' if error else ""
    success_html = '<p class="materials-form-success" role="status">Your parts request has been saved.</p>' if success else ""
    id_input = f'<input type="hidden" name="id" value="{_escape(record.get("id", ""))}">' if editing else ""
    action = "/update-material" if editing else "/submit-material"
    submit_label = "Save changes" if editing else "Submit request"
    edit_status = f'<label>Order status<select name="ordered">{status_options}</select></label>' if editing else ""
    page_title = "Edit parts request" if editing else "Materials request form"
    subtitle = "Update the request details." if editing else "Use this form to request parts for the robot or team."
    content = f'''{error_html}{success_html}
<form class="materials-form-card" action="{action}" method="post">
  {id_input}
  <div class="materials-form-grid">
    <label>Name<input name="name" maxlength="120" value="{values["name"]}" required></label>
    <label>Email<input type="email" name="email" maxlength="254" value="{values["email"]}" required></label>
    <label>Vendor or store<input name="vendor" maxlength="120" value="{values["vendor"]}" list="materials-vendors" required><datalist id="materials-vendors"><option>goBILDA</option><option>REV Robotics</option><option>Amazon</option><option>Other</option></datalist></label>
    <label>Item link<input type="url" name="link" maxlength="2000" value="{values["link"]}" placeholder="https://" required></label>
    <label>Specifications<textarea name="specifications" maxlength="1200" rows="3">{values["specifications"]}</textarea></label>
    <div class="materials-form-grid-two"><label>Quantity<input type="number" name="quantity" min="1" max="99999" value="{values["quantity"]}" required></label>
      <label>Urgency<select name="urgency" required><option value="">Choose urgency</option>{urgency_options}</select></label></div>
    <label>What will you use this for?<input name="usage" maxlength="240" value="{values["usage"]}" required></label>
    <label>Comments<textarea name="comments" maxlength="2000" rows="4">{values["comments"]}</textarea></label>
    {edit_status}
  </div>
  <div class="materials-form-actions"><button type="submit">{submit_label}</button><a class="materials-button" href="/materials">Back to spreadsheet</a></div>
</form>'''
    return (
        template.replace("<!-- MATERIALS_FORM_TITLE -->", page_title)
        .replace("<!-- MATERIALS_FORM_SUBTITLE -->", subtitle)
        .replace("<!-- MATERIALS_FORM_CONTENT -->", content)
    )


def validate_fields(form: dict[str, str], require_email: bool = True) -> tuple[dict[str, str] | None, str]:
    from email.utils import parseaddr

    data = {
        key: form.get(key, "").replace("\r\n", "\n").replace("\r", "\n").strip()
        for key in ("name", "email", "vendor", "link", "specifications", "quantity", "urgency", "usage", "comments")
    }
    limits = {"name": 120, "email": 254, "vendor": 120, "link": 2000, "specifications": 1200,
              "quantity": 5, "urgency": 80, "usage": 240, "comments": 2000}
    if any(len(data[key]) > limit for key, limit in limits.items()):
        return None, "One or more answers exceed the allowed length."
    parsed_email = parseaddr(data["email"])[1]
    if (require_email and not parsed_email) or (data["email"] and (parsed_email != data["email"] or "@" not in parsed_email)):
        return None, "Enter a valid email address."
    parsed_link = urlsplit(data["link"])
    if parsed_link.scheme != "https" or not parsed_link.netloc or not data["link"]:
        return None, "Enter a valid HTTPS link for the requested item."
    try:
        quantity = int(data["quantity"])
    except ValueError:
        return None, "Enter a whole-number quantity from 1 to 99,999."
    if quantity < 1 or quantity > 99999:
        return None, "Enter a whole-number quantity from 1 to 99,999."
    if not data["name"] or not data["vendor"] or not data["usage"]:
        return None, "Complete the name, vendor, and intended-use fields."
    if data["urgency"] not in URGENCY_OPTIONS:
        return None, "Choose an urgency from the list."
    data["quantity"] = str(quantity)
    return data, ""


def export_csv() -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow([label for _key, label in HEADERS])
    for row in load_rows():
        cells = []
        for key, _label in HEADERS:
            value = str(row.get(key, ""))
            if value.startswith(("=", "+", "-", "@", "\t", "\r")):
                value = "'" + value
            cells.append(value)
        writer.writerow(cells)
    return output.getvalue().encode("utf-8-sig")
