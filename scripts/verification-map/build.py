"""Render the dated evidence snapshot as a standalone page."""
import json
from html import escape
from pathlib import Path
from string import Template
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
STATUS = {
    "已验证": "verified",
    "历史实测": "historical",
    "回放推断": "replay",
    "单例观察": "observed",
    "待取证": "open",
}


def link(url, label):
    target = urlsplit(url)
    if target.scheme not in {"http", "https"} or not target.hostname:
        raise ValueError(f"Invalid evidence URL: {url}")
    return f'<a href="{escape(url, quote=True)}">{escape(label)}</a>'


def render(data):
    columns = data["columns"]
    if not columns or len(set(columns)) != len(columns):
        raise ValueError("Expected distinct task stages")
    rows = []
    for row in data["rows"]:
        if len(row["cells"]) != len(columns):
            raise ValueError(f'Incomplete row: {row["name"]}')
        cells = []
        for stage, cell in zip(columns, row["cells"]):
            status = cell["status"]
            source, url = data["sources"][cell["source"]]
            cells.append(
                f'<td><span class="stage">{escape(stage)}</span>'
                f'<span class="status {STATUS[status]}">{escape(status)}</span>'
                f'<h3>{escape(cell["title"])}</h3><p>{escape(cell["detail"])}</p>'
                f'{link(url, source)}</td>'
            )
        rows.append(f'<tr><th scope="row">{escape(row["name"])}</th>{"".join(cells)}</tr>')
    adr_label, adr_url = data["sources"]["adr"]
    return Template((HERE / "page.html.in").read_text(encoding="utf-8")).substitute(
        title=escape(data["title"]), scope=escape(data["scope"]), cutoff=escape(data["cutoff"]),
        revision=link(data["revision_url"], data["revision"]), adr=link(adr_url, adr_label),
        columns="".join(f'<th scope="col">{escape(c)}</th>' for c in columns), rows="\n".join(rows),
    )


if __name__ == "__main__":
    data = json.loads((HERE / "evidence.json").read_text(encoding="utf-8"))
    page = render(data)
    output = HERE / "dist"
    output.mkdir(exist_ok=True)
    (output / "index.html").write_text(page, encoding="utf-8")
