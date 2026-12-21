"""Fixed, read-only checks. No expressions, user code, implicit matching or approval."""
import csv
import io
import json

from run_scope import require


def rows(name, raw, key):
    text = raw.decode("utf-8-sig")
    if name.endswith(".json"):
        data = json.loads(text)
    else:
        data = list(csv.DictReader(io.StringIO(text, newline=""),
                                   delimiter="\t" if name.endswith(".tsv") else ",", strict=True))
    require(isinstance(data, list) and 0 < len(data) <= 50000, "empty_or_invalid_table")
    result = {}
    for pos, row in enumerate(data, 1):
        require(isinstance(row, dict) and key in row and 2 <= len(row) <= 128
                and row.keys() == data[0].keys() and all(row)
                and all(type(v) in (str, bool, int, type(None)) for v in row.values()), "invalid_row")
        identity = row[key]
        require(isinstance(identity, str) and identity.strip() and identity not in result, "invalid_row_key")
        result[identity] = pos, row
    return result


def compare(project, rule, files):
    if rule["profile"] == "voice-index-v1":
        from audio_evidence import audit
        return audit(project, files)
    require(rule["profile"] == "rows-v1" and len(files) == 2, "unsupported_check")
    left, right = (rows(name, data, rule["key"]) for name, data in files.items())
    columns = next(iter(left.values()))[1].keys()
    require(columns == next(iter(right.values()))[1].keys(), "column_mismatch")
    diff = cells = 0
    examples = []
    for k, (pos, row) in left.items():
        if k in right:
            other_pos, other = right[k]
            changed = sum(type(v) is not type(other[c]) or v != other[c] for c, v in row.items())
            if not changed:
                continue
            diff += 1
            cells += changed
        else:
            other_pos = None
        if len(examples) < 5:
            examples.append([pos, other_pos])
    for k, (pos, _) in right.items():
        if k not in left and len(examples) < 5:
            examples.append([None, pos])
    return dict(equal=not examples, columns=len(columns), matched_keys=len(left.keys() & right.keys()),
                left_only=len(left.keys() - right.keys()), right_only=len(right.keys() - left.keys()),
                changed_rows=diff, changed_cells=cells, examples=examples)
