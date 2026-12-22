"""Materials forms, spreadsheet rendering, and validation."""
import csv
import io
import html
import json
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit
from flask import render_template, request
from zoneinfo import ZoneInfo
from . import store
from .db import get_db
from .pagination import normalize_text, page_offset
def load_rows():
    def request_time(row):
        try:
            value = datetime.fromisoformat(str(row.get("created_at", "")).replace("Z", "+00:00"))
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return value.timestamp()
        except (TypeError, ValueError, OverflowError):
            return float("-inf")

    return sorted(store.records("materials"), key=request_time, reverse=True)
save_rows = lambda rows: store.save_records("materials", rows)
get_row = lambda ident: store.record("materials", ident)

ORDER_STATUS_OPTIONS = ("Yes", "No", "Out of stock", "Declined")
URGENCY_OPTIONS = (
    "Very Urgent (Order ASAP)",
    "Urgent (Try to order ASAP)",
    "Can Wait For Next Batch",
    "Not Urgent",
    "Unsure",
)

HEADERS = (
    ("created_at", "Timestamp"), ("email", "Email"), ("name", "Name"),
    ("vendor", "Vendor"), ("link", "Link"), ("specifications", "Specifications"),
    ("quantity", "Qty."), ("urgency", "Urgency"), ("usage", "Usage"),
    ("comments", "Comments"), ("ordered", "Ordered?"),
)

def _escape(value: object) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)

def _display_time(value: object) -> str:
    raw = str(value or "").strip()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        pacific = ZoneInfo("America/Los_Angeles")
        if parsed.tzinfo is None:
            # Older imported rows store local wall time without an offset.
            parsed = parsed.replace(tzinfo=pacific)
        else:
            parsed = parsed.astimezone(pacific)
        return parsed.strftime("%b %d, %Y %I:%M %p %Z")
    except ValueError:
        return raw

MATERIALS_PAGE_SIZE = 30


def materials_page(args, can_edit=True):
    offset = page_offset(args)
    term = args.get('q', '')[:500]
    status = args.get('status_filter', 'all')[:20].lower()
    db = get_db()
    db.create_function('surf_normalize', 1, normalize_text, deterministic=True)
    where, params = [], []
    if normalize_text(term):
        fields = " || ' ' || ".join(f"coalesce(json_extract(payload, '$.{key}'), '')" for key, _ in HEADERS)
        where.append(f'instr(surf_normalize({fields}), ?) > 0')
        params.append(normalize_text(term))
    if status != 'all':
        where.append('surf_normalize(status) = ?')
        params.append(normalize_text(status))
    clause = ' WHERE ' + ' AND '.join(where) if where else ''
    total = db.execute('SELECT COUNT(*) FROM materials' + clause, params).fetchone()[0]
    rows = [json.loads(row['payload']) for row in db.execute(
        'SELECT payload FROM materials' + clause +
        " ORDER BY julianday(json_extract(payload, '$.created_at')) DESC, position, id LIMIT ? OFFSET ?",
        (*params, MATERIALS_PAGE_SIZE, offset),
    )]
    rendered = []
    for row in rows:
        row_id = str(row.get("id", ""))
        text_values = [str(row.get(key, "")) for key, _label in HEADERS]
        search = _escape(" ".join(text_values))
        status = str(row.get("ordered", "No"))
        if status not in ORDER_STATUS_OPTIONS:
            status = "No"
        cells = [f'<td class="materials-readonly"><time>{_escape(_display_time(row.get("created_at", "")))}</time></td>']
        for key in ("email", "name", "vendor"):
            value = str(row.get(key, ""))
            cells.append(f'<td class="materials-editable" data-field="{key}" data-value="{_escape(value)}" title="Double-click to edit">{_escape(value)}</td>')
        link = str(row.get("link", ""))
        parsed_link = urlsplit(link)
        link_cell = (
            f'<a class="materials-button" href="{_escape(link)}" target="_blank" rel="noopener noreferrer">Open item</a>'
            if parsed_link.scheme == "https" and parsed_link.netloc else _escape(link)
        )
        cells.append(f'<td class="materials-link materials-editable" data-field="link" data-value="{_escape(link)}" title="Double-click to edit">{link_cell}</td>')
        for key in ("specifications", "quantity", "urgency", "usage", "comments"):
            value = str(row.get(key, ""))
            cells.append(f'<td class="materials-editable" data-field="{key}" data-value="{_escape(value)}" title="Double-click to edit">{_escape(value)}</td>')
        actions = f'''<td class="materials-actions">
          <a class="materials-button" href="/materials/edit?id={_escape(row_id)}">Edit response</a>
          <form action="/delete-material" method="post" onsubmit="return confirm('Delete this materials row?')">
            <input type="hidden" name="id" value="{_escape(row_id)}"><button class="materials-delete" type="submit">Delete</button>
          </form>
        </td>''' if can_edit else '<td class="materials-actions"></td>'
        status_class = "declined" if status == "Declined" else ""
        cells.append(f'<td class="materials-editable materials-status-cell" data-field="ordered" data-value="{_escape(status)}" title="Double-click to change status"><span class="materials-status-badge {status_class}">{_escape(status)}</span></td>')
        cells.append(actions)
        row_number = offset + len(rendered) + 1
        rendered.append(f'<tr data-id="{_escape(row_id)}" data-search="{search}" data-ordered="{_escape(status.lower())}"><td class="materials-row-number" title="Select row">{row_number}</td>{"".join(cells)}</tr>')

    next_offset = offset + len(rows) if rows and offset + len(rows) < total else None
    return {'html': '\n'.join(rendered), 'total': total, 'next_offset': next_offset,
            'offset': offset, 'q': term, 'status': args.get('status_filter', 'all')[:20].lower()}


def render_sheet(notice: str = "", can_edit: bool = True) -> str:
    result = materials_page(request.args, can_edit)
    next_url = '/materials?' + urlencode({'q': result['q'], 'status_filter': result['status'],
                                         'offset': result['next_offset']}) if result['next_offset'] is not None else ''
    page = render_template("materials.html", materials_page=result, materials_next_url=next_url)
    page = page.replace("<!-- MATERIALS_NOTICE -->", f'<p class="materials-notice" role="status">{_escape(notice)}</p>' if notice else "", 1)
    page = page.replace("<!-- MATERIALS_COUNT -->", str(result['total']), 1)
    page = page.replace("<!-- MATERIALS_ROWS -->", result['html'], 1)
    page = page.replace('<!-- MATERIALS_CAN_EDIT -->', 'true' if can_edit else 'false', 1)
    page = page.replace('<!-- MATERIALS_EDIT_HIDDEN -->', '' if can_edit else 'hidden')
    page = page.replace('<!-- MATERIALS_URGENCY_OPTIONS -->', json.dumps(list(URGENCY_OPTIONS)))
    return page

def render_form(row: dict | None = None, error: str = "", success: bool = False,
                editing: bool | None = None, default_email: str = "") -> str:
    from .page_editor import MATERIALS_COPY, generated_value
    def text(key):
        return _escape(generated_value('materials:' + key, MATERIALS_COPY[key]))

    record = row or {}
    editing = row is not None if editing is None else editing
    template = render_template("materials-form.html")
    values = {key: _escape(record.get(key, "")) for key, _label in HEADERS}
    if not editing and not values['email']:
        values['email'] = _escape(default_email)
    status = str(record.get("ordered", "No"))
    if status not in ORDER_STATUS_OPTIONS:
        status = "No"
    status_options = "".join(
        f'<option value="{_escape(option)}" {"selected" if option == status else ""}>{_escape(option)}</option>'
        for option in ORDER_STATUS_OPTIONS
    )
    urgency = str(record.get("urgency", ""))
    urgency_values = list(URGENCY_OPTIONS)
    if editing and urgency and urgency not in urgency_values:
        urgency_values.insert(0, urgency)
    urgency_options = "".join(
        f'<option value="{_escape(option)}" {"selected" if option == urgency else ""}>{_escape(option)}</option>'
        for option in urgency_values
    )
    if not urgency:
        urgency_options = f'<option value="" selected disabled>{text("choose_urgency")}</option>' + urgency_options
    error_html = f'<p class="materials-form-alert" role="alert">{_escape(error)}</p>' if error else ""
    success_html = f'<p class="materials-form-success" role="status">{text("success")}</p>' if success else ""
    id_input = f'<input type="hidden" name="id" value="{_escape(record.get("id", ""))}">' if editing else ""
    action = "/update-material" if editing else "/submit-material"
    submit_label = text('save' if editing else 'submit')
    edit_status = f'<label>{text("order_status")}<select name="ordered">{status_options}</select></label>' if editing else ""
    page_title = text('edit_title' if editing else 'request_title')
    subtitle = text('edit_intro' if editing else 'request_intro')
    content = f'''{error_html}{success_html}
<form class="materials-form-card" action="{action}" method="post">
  {id_input}
  <div class="materials-form-grid">
    <label>{text("name")}<input name="name" maxlength="120" value="{values["name"]}" required></label>
    <label>{text("email")}<input type="email" name="email" maxlength="254" value="{values["email"]}" autocomplete="email" required></label>
    <label>{text("vendor")}<input name="vendor" maxlength="120" value="{values["vendor"]}" list="materials-vendors" required><datalist id="materials-vendors"><option>goBILDA</option><option>REV Robotics</option><option>Amazon</option><option>Other</option></datalist></label>
    <label>{text("link")}<input type="url" name="link" maxlength="2000" value="{values["link"]}" placeholder="https://" required></label>
    <label>{text("specifications")}<textarea name="specifications" maxlength="1200" rows="3">{values["specifications"]}</textarea></label>
    <div class="materials-form-grid-two"><label>{text("quantity")}<input type="number" name="quantity" min="1" max="99999" value="{values["quantity"]}" required></label>
      <label>{text("urgency")}<select name="urgency" required>{urgency_options}</select></label></div>
    <label>{text("usage")}<input name="usage" maxlength="240" value="{values["usage"]}" required></label>
    <label>{text("comments")}<textarea name="comments" maxlength="2000" rows="4">{values["comments"]}</textarea></label>
    {edit_status}
  </div>
  <div class="materials-form-actions"><button type="submit">{submit_label}</button><a class="materials-button" href="/materials">{text("back_sheet")}</a><a class="materials-button" href="/team">{text("back_team")}</a></div>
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
