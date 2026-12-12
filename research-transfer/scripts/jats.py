"""Index passages in a pinned Journal Article Tag Suite document."""

from collections import Counter, defaultdict
from copy import copy
from functools import lru_cache
from xml.etree.ElementTree import TreeBuilder, tostring
from xml.parsers import expat


NS = "\x1f"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"

BLOCK_TAGS = set("""
    abstract ack app app-group article-meta article-title attrib back bio body boxed-text
    caption def-item disp-formula disp-formula-group fig fig-group floats-group fn fn-group
    front journal-meta label list-item notes p ref ref-list sec statement subtitle
    supplementary-material table table-wrap table-wrap-foot table-wrap-group
    tbody tfoot thead tgroup title title-group tr trans-abstract row verse-line
""".split())
CELL_TAGS = {"td", "th", "entry"}
ROW_TAGS = {"tr", "row"}
ROW_GROUPS = {"thead", "tbody", "tfoot"}
GRAPHIC_TAGS = {"graphic", "inline-graphic", "media"}
ATTACHMENT_TAGS = {"supplementary-material", "inline-supplementary-material"}
MATH_TOKENS = {"mi", "mn", "mo", "mtext", "ms"}
ANCHOR_TAGS = BLOCK_TAGS | CELL_TAGS | GRAPHIC_TAGS | ATTACHMENT_TAGS | {
    "inline-formula", "math", "tex-math", "xref",
}


def _tag(node):
    return node.tag.rsplit("}", 1)[-1]


@lru_cache(maxsize=1024)
def _qualified(name):
    uri, separator, local = name.rpartition(NS)
    return f"{{{uri}}}{local}" if separator else local


def _parse(raw):
    builder = TreeBuilder()
    parser = expat.ParserCreate(namespace_separator=NS)
    parser.buffer_text = True
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    def start(name, attrs):
        builder.start(_qualified(name), {_qualified(key): value for key, value in attrs.items()})

    parser.StartElementHandler = start
    parser.EndElementHandler = lambda name: builder.end(_qualified(name))
    parser.CharacterDataHandler = builder.data

    def reject_entity(*_):
        raise ValueError("JATS source requires an unsupported XML entity")

    parser.EntityDeclHandler = reject_entity
    parser.ExternalEntityRefHandler = reject_entity
    parser.SkippedEntityHandler = reject_entity
    try:
        parser.Parse(raw, True)
    except (expat.ExpatError, LookupError) as error:
        raise ValueError(f"Invalid JATS XML: {error}") from error
    return builder.close()


def _source_ids(node):
    return dict.fromkeys(
        value for key in ("id", XML_ID)
        if (value := node.get(key)) and "#" not in value and not any(c.isspace() for c in value)
    )


def _row_groups(table):
    groups = []
    for child in table:
        tag = _tag(child)
        if tag in ROW_GROUPS:
            groups.append((child, [row for row in child if _tag(row) in ROW_TAGS]))
        elif tag in ROW_TAGS:
            if not groups or groups[-1][0] is not table:
                groups.append((table, []))
            groups[-1][1].append(child)
    return groups


def _next_column(occupied, column):
    for first, last, _ in sorted(occupied):
        if first <= column <= last:
            column = last + 1
    return column


def _html_cell(cell, row, group_end, cursor, occupied):
    first = _next_column(occupied, cursor)
    last = first + int(cell.get("colspan", "1")) - 1
    rowspan = int(cell.get("rowspan", "1"))
    if last < first or rowspan < 0:
        raise ValueError("Invalid table cell span")
    last_row = min(row + rowspan - 1, group_end) if rowspan else group_end
    return first, last, last_row


def _cals_specs(table, group):
    names = {}
    spans = {}
    sections = (table,) if table is group else (table, group)
    for section in sections:
        next_column = 1
        for spec in section:
            tag = _tag(spec)
            if tag == "colspec":
                column = int(spec.get("colnum", next_column))
                if column < 1:
                    raise ValueError("Invalid CALS column number")
                if name := spec.get("colname"):
                    names[name] = column
                next_column = column + 1
            elif tag == "spanspec" and (name := spec.get("spanname")):
                spans[name] = (spec.get("namest"), spec.get("nameend"))
    return names, spans


def _cals_cell(cell, row, group_end, cursor, occupied, names, spans, size):
    left, right = cell.get("namest"), cell.get("nameend")
    if span := cell.get("spanname"):
        if span not in spans:
            raise ValueError("Unresolved CALS named span")
        left, right = spans[span]
    elif name := cell.get("colname"):
        left = right = name
    if left or right:
        if left not in names or right not in names:
            raise ValueError("Unresolved CALS column")
        first, last = names[left], names[right]
    else:
        first = last = _next_column(occupied, cursor)
    last_row = row + int(cell.get("morerows", "0"))
    if last < first or (size is not None and last > size) or not row <= last_row <= group_end:
        raise ValueError("Invalid CALS cell span")
    return first, last, last_row


def _grid_positions(table):
    """Number the rows and columns of a single physical grid from one."""
    positions = {}
    row = 0
    cals = _tag(table) == "tgroup"
    size = int(table.get("cols")) if cals and table.get("cols") else None
    for group, rows in _row_groups(table):
        group_end = row + len(rows)
        occupied = []
        group_tag = _tag(group)
        names, spans = _cals_specs(table, group) if cals else ({}, {})
        for row_node in rows:
            row += 1
            positions[row_node] = {"rows": [row, row], "row_group": group_tag}
            occupied = [span for span in occupied if span[2] >= row]
            cursor = 1
            for cell in row_node:
                tag = _tag(cell)
                if tag not in CELL_TAGS:
                    continue
                if cals:
                    first, last, last_row = _cals_cell(cell, row, group_end, cursor, occupied, names, spans, size)
                else:
                    first, last, last_row = _html_cell(cell, row, group_end, cursor, occupied)
                if any(first <= right and left <= last for left, right, _ in occupied):
                    raise ValueError("Overlapping table cell spans")
                occupied.append((first, last, last_row))
                cursor = last + 1
                scope = cell.get("scope", "").casefold()
                detail = {
                    "rows": [row, last_row], "columns": [first, last], "row_group": group_tag,
                    "is_header": tag == "th" or group_tag == "thead" or scope in {"row", "rowgroup", "col", "colgroup"},
                }
                if scope:
                    detail["scope"] = scope
                if cell.get("headers"):
                    detail["headers"] = cell.get("headers").split()
                positions[cell] = detail
    return positions


def _media_details(node, tag):
    href = node.get(XLINK_HREF) or node.get("href")
    if href and tag in (GRAPHIC_TAGS | ATTACHMENT_TAGS):
        kind = "graphic" if tag in GRAPHIC_TAGS else "attachment"
        return {"asset_href": href, "asset_note": f"{kind} payload outside the pinned XML"}
    if tag in GRAPHIC_TAGS and not any(_tag(child) == "svg" for child in node.iter()):
        return {"asset_note": "graphic reference missing from the XML"}
    if tag == "fig" and not any(_tag(child) in (GRAPHIC_TAGS | {"svg"}) for child in node.iter()):
        return {"asset_note": "figure graphic missing from the XML"}
    if tag in ATTACHMENT_TAGS and not href and not list(node):
        return {"asset_note": "attachment reference missing from the XML"}
    return {}


def _element_details(node, tag):
    if tag == "xref":
        return {"targets": node.get("rid", "").split(), "reference_type": node.get("ref-type", "")}
    if tag == "math":
        math = copy(node)
        math.tail = None
        return {"mathml": tostring(math, encoding="unicode")}
    return _media_details(node, tag)


def _separator(tag):
    if tag in BLOCK_TAGS or tag in {"math", "tex-math", "break", "br"}:
        return "\n"
    if tag in CELL_TAGS:
        return "\t"
    return " " if tag in MATH_TOKENS else ""


class JatsText:
    def __init__(self, root):
        self.ids = Counter(key for node in root.iter() for key in _source_ids(node))
        self.parts = []
        self.offset = 0
        self.anchors = {}
        self.details = {}
        self.positions = {}

    def add(self, value):
        if value:
            self.parts.append(value)
            self.offset += len(value)

    def render(self, node, path, *, table=None, grid=None, figure=None, cell_location=None):
        tag = _tag(node)
        separator = _separator(tag)
        self.add(separator)
        ids = [key for key in _source_ids(node) if self.ids[key] == 1]
        if tag in ANCHOR_TAGS and not ids:
            anchor = "jats:" + path
            while anchor in self.ids:
                anchor = "~" + anchor
            ids = [anchor]
        if tag in {"fig", "fig-group"}:
            figure = ids[0]
        if tag == "table-wrap":
            table, grid, cell_location = ids[0], None, None
        if tag in {"table", "tgroup"}:
            if table is None or (tag == "table" and grid is not None):
                table = ids[0]
            grid, cell_location = ids[0], None
            try:
                self.positions.update(_grid_positions(node))
            except ValueError as error:
                self.positions[node] = {"table_layout_issue": str(error)}
        position = self.positions.get(node)
        if tag in CELL_TAGS:
            cell_location = position
        start = self.offset
        self.add(node.text)
        children = Counter()
        for child in node:
            child_tag = _tag(child)
            children[child_tag] += 1
            self.render(child, f"{path}/{child_tag}[{children[child_tag]}]",
                        table=table, grid=grid, figure=figure, cell_location=cell_location)
            self.add(child.tail)
        element = _element_details(node, tag) if ids else {}
        for anchor in ids:
            self.anchors[anchor] = [start, self.offset]
            detail = {"tag": tag, "path": path, "publisher_id": anchor in self.ids}
            if table:
                detail["table"] = table
            if grid:
                detail["grid"] = grid
            if figure:
                detail["figure"] = figure
            detail.update(position or cell_location or {})
            detail.update(element)
            self.details[anchor] = detail
        if tag not in MATH_TOKENS:
            self.add(separator)


def parse_jats(raw):
    root = _parse(raw)
    path = f"/{_tag(root)}[1]"
    article = root
    if _tag(root) in {"article-set", "pmc-articleset"}:
        articles = [child for child in root if _tag(child) == "article"]
        if len(articles) != 1:
            raise ValueError("A pinned JATS source must contain exactly one article")
        article = articles[0]
        path += "/article[1]"
    if _tag(article) != "article" or not any(_tag(child) == "body" for child in article):
        raise ValueError("JATS XML did not contain an article body")
    output = JatsText(root)
    try:
        output.render(article, path)
    except RecursionError as error:
        raise ValueError("JATS article nesting exceeds the parser limit") from error
    return {
        "format": "jats",
        "text": "".join(output.parts),
        "anchors": output.anchors,
        "anchor_details": output.details,
    }


def _range_label(name, numbers):
    start, end = numbers
    return f"{name} {start}" if start == end else f"{name}s {start}–{end}"


def _read_marker(anchor, detail):
    location = []
    for label, key in (("row", "rows"), ("column", "columns")):
        if key in detail:
            location.append(_range_label(label, detail[key]))
    if detail.get("is_header"):
        location.append("header")
    if issue := detail.get("table_layout_issue"):
        location.append("table layout unavailable due to " + issue.lower())
    if targets := detail.get("targets"):
        location.append("references " + ", ".join(targets))
    if note := detail.get("asset_note"):
        href = detail.get("asset_href")
        location.append(f"{note} at {href}" if href else note)
    if math := detail.get("mathml"):
        location.append("MathML " + math)
    return f"[{anchor}]" + (" (" + ", ".join(location) + ")" if location else "")


def read_jats_view(index):
    markers = defaultdict(list)
    for anchor, (start, _) in index["anchors"].items():
        markers[start].append(_read_marker(anchor, index["anchor_details"][anchor]))
    fragments = []
    previous = 0
    for start, labels in sorted(markers.items()):
        fragments.extend((index["text"][previous:start], "\n" + " ".join(labels) + " "))
        previous = start
    fragments.append(index["text"][previous:])
    return "\n".join(line.strip() for line in "".join(fragments).splitlines() if line.strip())
