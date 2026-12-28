
import os
import re
import ssl
import sys
import json
import html
import hashlib
import imaplib
import email
import unicodedata

from pathlib import Path
from datetime import datetime, timezone
from email import policy
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlsplit


# ==========================================
# Configuration
# ==========================================

IMAP_HOST = os.environ.get(
    "NEWSLETTER_IMAP_HOST", "imap.purelymail.com"
)
IMAP_PORT = 993

AUTHORIZED_SENDERS = {
    "moledaughtry@aol.com",
    "lyndonb1001@gmail.com",
    "gbi4u@outlook.com",
}

ROOT = Path(__file__).resolve().parent.parent
NEWSLETTERS = ROOT / "newsletters"
MEDIA = ROOT / "media"
INDEX_FILE = NEWSLETTERS / "index.json"
LATEST_MESSAGE_FILE = NEWSLETTERS / "latest-message.json"
SITEMAP_FILE = ROOT / "sitemap.xml"
SITE_ORIGIN = "https://njcogchurch.org"

NEWSLETTERS.mkdir(parents=True, exist_ok=True)
MEDIA.mkdir(parents=True, exist_ok=True)

IMAGE_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}

MAX_IMAGE_SIZE = 20 * 1024 * 1024


# ==========================================
# HTML sanitization
# ==========================================

class NewsletterHTML(HTMLParser):

    ALLOWED_TAGS = {
        "p", "br", "div", "span",
        "h1", "h2", "h3", "h4", "h5", "h6",
        "strong", "b", "em", "i", "u", "s", "strike", "small", "font",
        "ul", "ol", "li", "blockquote",
        "table", "thead", "tbody", "tfoot", "caption", "colgroup", "col",
        "tr", "td", "th", "hr",
        "a", "img", "pre", "code",
        "center", "sup", "sub",
    }

    BLOCKED_TAGS = {
        "script", "iframe", "object",
        "embed", "svg", "form", "textarea",
        "button", "template", "noscript",
        "link", "meta", "title",
    }

    VOID_TAGS = {"br", "hr", "img", "col"}

    def __init__(self, images):
        super().__init__(convert_charrefs=True)
        self.images = images
        self.output = []
        self.css = []
        self.blocked = []
        self.in_style = 0
        self.cell_padding = []

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if self.in_style:
            return

        if self.blocked:
            if tag in self.BLOCKED_TAGS:
                self.blocked.append(tag)
            return

        if tag == "style":
            self.in_style += 1
            return

        if tag in self.BLOCKED_TAGS:
            self.blocked.append(tag)
            return

        if tag not in self.ALLOWED_TAGS:
            return

        attrs = {key.lower(): value for key, value in attrs}
        if tag == "table":
            self.cell_padding.append((attrs.get("cellpadding") or "").strip())
        if tag in {"td", "th"} and self.cell_padding and self.cell_padding[-1]:
            attrs["_cellpadding"] = self.cell_padding[-1]
        safe_attrs = presentation_attributes(tag, attrs)

        if tag == "a":
            href = safe_url(attrs.get("href") or "", {"https", "http", "mailto"})
            if href:
                safe_attrs.append(
                    'href="' + html.escape(href, quote=True) + '"'
                )
                safe_attrs.append('rel="noopener noreferrer"')
            if (attrs.get("target") or "").lower() == "_blank":
                safe_attrs.append('target="_blank"')

        if tag == "img":
            src = attrs.get("src") or ""

            if src.lower().startswith("cid:"):
                cid = src[4:].strip("<>")
                src = self.images.get(cid, "")
                if not safe_url(src, {"https"}) and not src.startswith("media/"):
                    src = ""
            else:
                src = safe_url(src, {"https"})

            if not src:
                return

            safe_attrs.append(
                'src="' + html.escape(src, quote=True) + '"'
            )
            alt = attrs.get("alt") or "Newsletter image"
            safe_attrs.append(
                'alt="' + html.escape(alt, quote=True) + '"'
            )

        attributes = (
            " " + " ".join(safe_attrs)
            if safe_attrs else ""
        )
        self.output.append(f"<{tag}{attributes}>")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "style" and self.in_style and not self.blocked:
            self.in_style -= 1
            return

        if self.in_style:
            return

        if self.blocked:
            if tag == self.blocked[-1]:
                self.blocked.pop()
            return

        if tag == "table" and self.cell_padding:
            self.cell_padding.pop()

        if tag in self.ALLOWED_TAGS and tag not in self.VOID_TAGS:
            self.output.append(f"</{tag}>")

    def handle_data(self, data):
        if self.in_style and not self.blocked:
            self.css.append(data)
            return
        if not self.blocked and not self.in_style:
            self.output.append(html.escape(data))

    def handle_comment(self, data):
        return

    def result(self):
        stylesheet = sanitize_stylesheet("".join(self.css))
        style = f"<style>{stylesheet}</style>" if stylesheet else ""
        return style + "".join(self.output)


# ==========================================
# Newsletter utility functions
# ==========================================

def safe_url(url, schemes):
    if not url or any(ord(char) < 32 or char in '"\'<>\\' for char in url):
        return ""
    try:
        scheme = urlsplit(url).scheme.lower()
    except ValueError:
        return ""
    if scheme not in schemes:
        return ""
    return url


SAFE_CSS_PROPERTIES = {
    "color", "background", "background-color",
    "font", "font-family", "font-size", "font-weight", "font-style",
    "font-variant", "line-height", "letter-spacing", "word-spacing",
    "text-align", "text-decoration", "text-indent", "text-transform",
    "white-space",
    "margin", "margin-top", "margin-right", "margin-bottom", "margin-left",
    "padding", "padding-top", "padding-right", "padding-bottom", "padding-left",
    "border", "border-top", "border-right", "border-bottom", "border-left",
    "border-width", "border-style", "border-color", "border-radius",
    "border-collapse", "border-spacing",
    "border-top-width", "border-right-width", "border-bottom-width", "border-left-width",
    "border-top-style", "border-right-style", "border-bottom-style", "border-left-style",
    "border-top-color", "border-right-color", "border-bottom-color", "border-left-color",
    "width", "height", "max-width", "min-width", "max-height", "min-height",
    "vertical-align",
    "list-style", "list-style-type", "list-style-position",
    "float", "clear", "display",
    "caption-side", "table-layout", "empty-cells", "direction",
}

_CSS_VALUE_RE = re.compile(r"""[a-zA-Z0-9\s#.,%()'"/:+\-!]*""")
_CSS_SELECTOR_RE = re.compile(r"""[a-zA-Z0-9_.:#\s,>+~\[\]="'*\-]+""")
_UNSAFE_CSS_RE = re.compile(
    r"url\s*\(|expression\s*\(|javascript\s*:|vbscript\s*:|"
    r"@import|@charset|-moz-binding|behavior\s*:|\\|<|\{|\}",
    re.IGNORECASE,
)
_DISPLAY_VALUES = {
    "block", "inline", "inline-block", "table", "table-row", "table-cell",
    "table-header-group", "table-row-group", "table-footer-group",
    "list-item", "none",
}
_ALIGNMENTS = {"left", "right", "center", "justify", "top", "middle", "bottom", "baseline"}
_MEASURE_RE = re.compile(r"^\d+(\.\d+)?(%|px)?$")
_CLASS_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_:\- ]{0,200}$")
_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9_:\-]{0,80}$")


def sanitize_css_value(prop, value):
    if not value or _UNSAFE_CSS_RE.search(value):
        return ""
    if not _CSS_VALUE_RE.fullmatch(value):
        return ""
    lowered = value.lower().strip()
    if prop == "display" and lowered not in _DISPLAY_VALUES:
        return ""
    if prop == "float" and lowered not in {"left", "right", "none"}:
        return ""
    if prop == "clear" and lowered not in {"left", "right", "both", "none"}:
        return ""
    return value.strip()


def split_declarations(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    parts = []
    current = []
    quote = ""
    depth = 0
    for char in text:
        if quote:
            current.append(char)
            if char == quote:
                quote = ""
            continue
        if char in "\"'":
            quote = char
            current.append(char)
            continue
        if char == "(":
            depth += 1
        elif char == ")" and depth:
            depth -= 1
        if char == ";" and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(char)
    if current:
        parts.append("".join(current))

    declarations = []
    for part in parts:
        if ":" not in part:
            continue
        prop, value = part.split(":", 1)
        prop = prop.strip().lower()
        value = sanitize_css_value(prop, value.strip())
        if prop in SAFE_CSS_PROPERTIES and value:
            declarations.append(f"{prop}: {value}")
    return "; ".join(declarations)


def scope_selector(selector):
    selector = " ".join(selector.split())
    if not selector or not _CSS_SELECTOR_RE.fullmatch(selector):
        return ""
    if _UNSAFE_CSS_RE.search(selector):
        return ""
    scoped = []
    for part in selector.split(","):
        part = part.strip()
        if not part:
            continue
        part = re.sub(
            r"#([A-Za-z][A-Za-z0-9_:\-]*)",
            r"#nl-\1",
            part,
        )
        if part.lower() in {"body", "html"}:
            scoped.append(".newsletter-content")
        else:
            scoped.append(".newsletter-content " + part)
    return ", ".join(scoped)


def sanitize_stylesheet(css):
    css = css.replace("<", "")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    return "".join(_sanitize_css_rules(css))


def _sanitize_css_rules(css):
    rules = []
    index = 0
    length = len(css)
    while index < length:
        while index < length and css[index].isspace():
            index += 1
        if index >= length:
            break
        if css[index] == "@":
            semicolon = css.find(";", index)
            prelude_end = css.find("{", index)
            if prelude_end == -1 or (semicolon != -1 and semicolon < prelude_end):
                index = semicolon + 1 if semicolon != -1 else length
                continue
            prelude = " ".join(css[index:prelude_end].split())
            index = prelude_end + 1
            depth = 1
            start = index
            while index < length and depth:
                if css[index] == "{":
                    depth += 1
                elif css[index] == "}":
                    depth -= 1
                index += 1
            body = css[start:index - 1]
            if prelude.lower().startswith("@media") and re.fullmatch(
                r"@media[a-zA-Z0-9\s:()\-,.]+", prelude
            ):
                inner = "".join(_sanitize_css_rules(body))
                if inner:
                    rules.append(f"{prelude}{{{inner}}}")
            continue

        selector_end = css.find("{", index)
        if selector_end == -1:
            break
        selector = scope_selector(css[index:selector_end])
        index = selector_end + 1
        depth = 1
        start = index
        while index < length and depth:
            if css[index] == "{":
                depth += 1
            elif css[index] == "}":
                depth -= 1
            index += 1
        declarations = split_declarations(css[start:index - 1])
        if selector and declarations:
            rules.append(f"{selector}{{{declarations}}}")
    return rules


def presentation_attributes(tag, attrs):
    safe = []
    style = split_declarations(attrs.get("style") or "")
    declared = {
        part.split(":", 1)[0].strip()
        for part in style.split(";")
        if ":" in part
    }
    for name in ("width", "height"):
        if name in declared:
            continue
        value = (attrs.get(name) or "").strip()
        if re.fullmatch(r"\d+(?:\.\d+)?", value):
            declared.add(name)
            style = f"{style}; {name}: {value}px" if style else f"{name}: {value}px"
        elif re.fullmatch(r"\d+(?:\.\d+)?%", value):
            declared.add(name)
            style = f"{style}; {name}: {value}" if style else f"{name}: {value}"
    padding = (attrs.get("_cellpadding") or "").strip()
    if padding and re.fullmatch(r"\d{1,3}", padding) and "padding" not in declared:
        style = f"{style}; padding: {padding}px" if style else f"padding: {padding}px"
    border = (attrs.get("border") or "").strip()
    if (
        tag in {"table", "td", "th"}
        and re.fullmatch(r"[1-9]\d{0,2}", border)
        and "border" not in declared
        and "border-width" not in declared
        and "border-style" not in declared
    ):
        style = f"{style}; border: {border}px solid" if style else f"border: {border}px solid"
    if style:
        safe.append('style="' + html.escape(style, quote=True) + '"')

    class_name = attrs.get("class") or ""
    if _CLASS_RE.fullmatch(class_name.strip()) and class_name.strip():
        safe.append('class="' + html.escape(class_name.strip(), quote=True) + '"')

    element_id = attrs.get("id") or ""
    if _ID_RE.fullmatch(element_id):
        safe.append('id="nl-' + html.escape(element_id, quote=True) + '"')

    alignment = (attrs.get("align") or "").lower()
    if alignment in _ALIGNMENTS:
        safe.append(f'align="{alignment}"')

    for color_name in ("bgcolor", "color"):
        color = safe_color(attrs.get(color_name) or "")
        if color and (color_name == "bgcolor" or tag == "font"):
            safe.append(f'{color_name}="{color}"')

    if tag == "font":
        face = attrs.get("face") or ""
        if face and _CSS_VALUE_RE.fullmatch(face) and not _UNSAFE_CSS_RE.search(face):
            safe.append('face="' + html.escape(face, quote=True) + '"')
        size = (attrs.get("size") or "").strip()
        if re.fullmatch(r"[1-7]|[+-][1-7]", size):
            safe.append(f'size="{size}"')

    for name in (
        "width", "height", "border", "cellpadding", "cellspacing",
        "hspace", "vspace", "colspan", "rowspan",
    ):
        value = (attrs.get(name) or "").strip()
        if _MEASURE_RE.fullmatch(value) or (
            name in {"colspan", "rowspan", "border", "cellpadding", "cellspacing", "hspace", "vspace"}
            and re.fullmatch(r"\d{1,4}", value)
        ):
            safe.append(f'{name}="{value}"')

    valign = (attrs.get("valign") or "").lower()
    if valign in {"top", "middle", "bottom", "baseline"}:
        safe.append(f'valign="{valign}"')

    if "nowrap" in attrs:
        safe.append("nowrap")

    return safe


def safe_color(value):
    value = (value or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{3,8}", value):
        return value
    if re.fullmatch(r"[a-zA-Z]{3,20}", value):
        return value.lower()
    return ""


class _HTMLNode:
    def __init__(self, tag, attrs):
        self.tag = tag
        self.attrs = attrs or []
        self.children = []


class _FragmentBuilder(HTMLParser):
    VOID = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "source", "track", "wbr",
    }
    DROP = {
        "script", "iframe", "object", "embed", "svg", "form",
        "textarea", "button", "template", "noscript", "link",
        "meta", "title",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _HTMLNode(None, [])
        self.stack = [self.root]
        self.drop_depth = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if self.drop_depth:
            if tag in self.DROP:
                self.drop_depth += 1
            return
        if tag in self.DROP:
            if tag not in self.VOID:
                self.drop_depth = 1
            return
        node = _HTMLNode(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.drop_depth:
            if tag in self.DROP:
                self.drop_depth -= 1
            return
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        if not self.drop_depth and data:
            self.stack[-1].children.append(data)

    def handle_comment(self, data):
        return


_FORWARD_MARKER_RE = re.compile(
    r"(?:-{2,}\s*forwarded message\s*-{2,}"
    r"|begin forwarded message\s*:"
    r"|-{2,}\s*original message\s*-{2,})",
    re.IGNORECASE,
)
_HEADER_LINE_RE = re.compile(
    r"^(from|sent|to|cc|bcc|subject|date|reply-to)\s*:",
    re.IGNORECASE,
)
_CLIENT_FOOTERS = {
    "sent from my iphone",
    "sent from my ipad",
    "sent from my android",
    "sent from my android device",
    "sent from mail for windows",
    "sent from outlook for ios",
    "sent from outlook for android",
    "get outlook for ios",
    "get outlook for android",
    "sent from aol mobile mail",
    "sent from aol email",
    "sent from aol mail",
    "sent from the all-new aol app",
    "sent from yahoo mail",
    "sent from yahoo mail for iphone",
}
_CHROME_IDS = {"divrplyfwdmsg", "appendonsend"}
_CHROME_CLASSES = {"gmail_attr", "moz-cite-prefix", "moz-forward-container"}


def _element_id(node):
    for key, value in node.attrs:
        if key.lower() == "id" and value:
            return value.strip().lower()
    return ""


def _element_classes(node):
    for key, value in node.attrs:
        if key.lower() == "class" and value:
            return set(value.lower().split())
    return set()


def _node_text(node):
    if isinstance(node, str):
        return node
    parts = []
    for child in node.children:
        if isinstance(child, str):
            parts.append(child)
        elif child.tag == "br":
            parts.append("\n")
        else:
            parts.append(_node_text(child))
            if child.tag in {"p", "div", "tr", "li", "h1", "h2", "h3", "blockquote"}:
                parts.append("\n")
    return "".join(parts)


def _content_lines(text):
    text = (text or "").replace("\xa0", " ")
    return [
        re.sub(r"\s+", " ", line).strip()
        for line in text.splitlines()
        if line.strip()
    ]


def _is_footer_line(line):
    compact = " ".join(line.lower().split()).strip(" -—*")
    return compact in _CLIENT_FOOTERS or compact.startswith("sent from my ")


def _is_chrome_line(line):
    return bool(
        _HEADER_LINE_RE.match(line)
        or _FORWARD_MARKER_RE.search(line)
        or _is_footer_line(line)
    )


def _is_header_text(text):
    lines = _content_lines(text)
    if not 2 <= len(lines) <= 12:
        return False
    matched = [line for line in lines if _HEADER_LINE_RE.match(line)]
    if len(matched) < 2 or len(matched) / len(lines) < 0.75:
        return False
    labels = {_HEADER_LINE_RE.match(line).group(1).lower() for line in matched}
    return len(labels) >= 2


def _is_marker_text(text):
    lines = _content_lines(text)
    if not lines or len(" ".join(lines)) > 240:
        return False
    return all(
        _FORWARD_MARKER_RE.search(line) or _is_footer_line(line)
        for line in lines
    ) and any(_FORWARD_MARKER_RE.search(line) for line in lines)


def _substantial_prose(text):
    prose = [line for line in _content_lines(text) if not _is_chrome_line(line)]
    if not prose:
        return False
    return sum(len(line) for line in prose) >= 40 or len(prose) >= 3


def _is_footer_text(text):
    lines = _content_lines(text)
    return bool(lines) and len(lines) <= 4 and all(_is_footer_line(line) for line in lines)


def _is_cut_point(node):
    if isinstance(node, str) or node.tag is None:
        return False
    text = _node_text(node)
    if _substantial_prose(text):
        return False
    if _element_id(node) in _CHROME_IDS or _element_classes(node) & _CHROME_CLASSES:
        return True
    return _is_header_text(text) or _is_marker_text(text)


def _contains_cut(node):
    if isinstance(node, str):
        return _FORWARD_MARKER_RE.search(node) is not None
    if _is_cut_point(node):
        return True
    return any(_contains_cut(child) for child in node.children)


def _collect_styles(nodes):
    styles = []
    for node in nodes:
        if isinstance(node, str):
            continue
        if node.tag == "style":
            styles.append(node)
        else:
            styles.extend(_collect_styles(node.children))
    return styles


def strip_header_prefix(text):
    lines = (text or "").replace("\xa0", " ").splitlines()
    index = 0
    while index < len(lines) and not lines[index].strip():
        index += 1
    scan = index
    matched = 0
    total = 0
    while scan < len(lines) and total < 12:
        current = re.sub(r"\s+", " ", lines[scan]).strip()
        if not current:
            if matched >= 2:
                break
            scan += 1
            continue
        if _HEADER_LINE_RE.match(current) or _FORWARD_MARKER_RE.search(current):
            matched += 1
            total += 1
            scan += 1
            continue
        break
    if matched >= 2:
        return "\n".join(lines[scan:])
    return text


def strip_footer_suffix(text):
    lines = (text or "").splitlines()
    changed = False
    while lines and _is_footer_line(re.sub(r"\s+", " ", lines[-1]).strip()):
        lines.pop()
        changed = True
        while lines and not lines[-1].strip():
            lines.pop()
    if not changed:
        return text or ""
    return "\n".join(lines)


def clean_plain_text(text):
    matches = list(_FORWARD_MARKER_RE.finditer(text or ""))
    if matches:
        text = text[matches[-1].end():]
    return strip_footer_suffix(strip_header_prefix(text)).strip()


def _is_leading_chrome(node):
    text = node if isinstance(node, str) else _node_text(node)
    lines = _content_lines(text)
    if isinstance(node, str):
        return not lines or all(_is_chrome_line(line) for line in lines)
    if node.tag in {"br", "hr"} and not lines:
        return True
    if lines and all(_is_chrome_line(line) for line in lines):
        return True
    if _substantial_prose(text):
        return False
    return _is_cut_point(node)


def _is_trailing_footer(node):
    text = node if isinstance(node, str) else _node_text(node)
    return _is_footer_text(text)


def _strip_edges(nodes):
    while nodes and _is_leading_chrome(nodes[0]):
        nodes.pop(0)
    while nodes and _is_trailing_footer(nodes[-1]):
        nodes.pop()
    if nodes and isinstance(nodes[-1], str):
        nodes[-1] = strip_footer_suffix(nodes[-1])
        if not nodes[-1].strip():
            nodes.pop()
    return nodes


def _render_node(node):
    if isinstance(node, str):
        cleaned = strip_footer_suffix(node)
        return [cleaned] if cleaned else []
    if node.tag is None:
        if _contains_cut(node):
            return _content_after_cut(node)
        return _normalize_children(node.children)
    if _is_footer_text(_node_text(node)) and not _substantial_prose(_node_text(node)):
        return []
    if _contains_cut(node):
        return _content_after_cut(node)
    node.children = _normalize_children(node.children)
    return [node]


def _normalize_children(children):
    output = []
    for child in children:
        output.extend(_render_node(child))
    return _strip_edges(output)


def _content_after_cut(node):
    last = None
    for index, child in enumerate(node.children):
        if _contains_cut(child):
            last = index
    if last is None:
        return _normalize_children(node.children)

    child = node.children[last]
    discarded = list(node.children[:last])
    if isinstance(child, str):
        kept = [clean_plain_text(child)]
        rest = node.children[last + 1:]
    elif _is_cut_point(child):
        discarded.append(child)
        kept = []
        rest = node.children[last + 1:]
    else:
        kept = _content_after_cut(child)
        rest = node.children[last + 1:]

    pieces = _collect_styles(discarded) + kept
    for item in rest:
        pieces.extend(_render_node(item))
    return _strip_edges(pieces)


def _serialize_fragment(nodes):
    parts = []
    for node in nodes:
        if isinstance(node, str):
            parts.append(html.escape(node))
            continue
        if node.tag == "style":
            css = "".join(
                child for child in node.children if isinstance(child, str)
            ).replace("<", "")
            parts.append("<style>" + css + "</style>")
            continue
        attributes = []
        for key, value in node.attrs:
            attributes.append(
                html.escape(key, quote=True)
                + '="'
                + html.escape(value or "", quote=True)
                + '"'
            )
        attr_text = (" " + " ".join(attributes)) if attributes else ""
        if node.tag in _FragmentBuilder.VOID:
            parts.append(f"<{node.tag}{attr_text}>")
            continue
        parts.append(f"<{node.tag}{attr_text}>")
        parts.append(_serialize_fragment(node.children))
        parts.append(f"</{node.tag}>")
    return "".join(parts)


def strip_email_chrome(markup):
    """Keep the newsletter and remove the surrounding email."""
    builder = _FragmentBuilder()
    builder.feed(markup or "")
    builder.close()
    return _serialize_fragment(_render_node(builder.root))


def prepare_newsletter_html(markup, images, extra_images=()):
    parser = NewsletterHTML(images)
    parser.feed(strip_email_chrome(markup))
    parser.close()
    extras = []
    for image_path in extra_images:
        safe_path = html.escape(image_path, quote=True)
        extras.append(
            f'<p><img src="{safe_path}" alt="Newsletter image"></p>'
        )
    return (
        '<div class="newsletter-content">'
        + parser.result()
        + "".join(extras)
        + "</div>"
    )


def slugify(value):
    value = unicodedata.normalize("NFKD", value)
    value = value.encode("ascii", "ignore").decode()
    value = value.lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")[:80] or "newsletter"


MONTH_NUMBERS = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

_MONTH_PATTERN = "|".join(sorted(MONTH_NUMBERS, key=len, reverse=True))
_WEEKDAY_PATTERN = (
    r"(?:Sunday|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|"
    r"Sun|Mon|Tues|Tue|Wed|Thurs|Thur|Thu|Fri|Sat)"
)
_PREFIX_RE = re.compile(r"^(?:\s*(?:fwd?|re)\s*:\s*)+", re.IGNORECASE)
_CORRECTION_RE = re.compile(r"^correction\s*:\s*", re.IGNORECASE)
_DELETE_RE = re.compile(r"^delete\s*:\s*", re.IGNORECASE)
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_NAMED_DATE_RE = re.compile(
    rf"(?:{_WEEKDAY_PATTERN}\s*,?\s+)?"
    rf"(?:"
    rf"(?P<month>{_MONTH_PATTERN})\.?\s+"
    rf"(?P<day>\d{{1,2}})(?:st|nd|rd|th)?"
    rf"\s*,?\s+(?P<year>\d{{4}})"
    rf"|"
    rf"(?P<day2>\d{{1,2}})(?:st|nd|rd|th)?\s+"
    rf"(?P<month2>{_MONTH_PATTERN})\.?\s*,?\s+"
    rf"(?P<year2>\d{{4}})"
    rf")",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(
    r"\b(?P<iso_year>\d{4})-(?P<iso_month>\d{2})-(?P<iso_day>\d{2})\b"
)
_SEPARATOR_RE = re.compile(r"\s*(?:--+|–+|—+|\|)\s*")


def calendar_date(year, month, day):
    try:
        return datetime(int(year), int(month), int(day)).date()
    except (TypeError, ValueError, OverflowError):
        return None


def is_correction(subject):
    text = _PREFIX_RE.sub("", subject or "").strip()
    return _CORRECTION_RE.match(text) is not None


def is_delete(subject):
    text = _PREFIX_RE.sub("", subject or "").strip()
    return _DELETE_RE.match(text) is not None


def prepare_subject(subject):
    text = _PREFIX_RE.sub("", subject or "").strip()
    text = _CORRECTION_RE.sub("", text, count=1)
    text = _DELETE_RE.sub("", text, count=1)
    return _URL_RE.sub(" ", text)


def import_plan(subject, message_id, known_ids, destination, match_count=None):
    """Decide what to do with one authenticated message.

    A correction replaces the matching newsletter. A deletion removes
    exactly one matching newsletter. An ordinary repeat is skipped. A
    correction or deletion with no matching file is rejected and must
    stay unread. An ambiguous deletion is also rejected. A message id
    that was already saved or recorded for a deletion is skipped so the
    same command is not applied twice.
    """
    if message_id in known_ids:
        return "skip"
    if is_delete(subject):
        if match_count is None:
            match_count = 1 if destination.exists() else 0
        if match_count == 1:
            return "delete"
        return "reject"
    if is_correction(subject):
        return "correct" if destination.exists() else "reject"
    if destination.exists():
        return "skip"
    return "import"


def find_publication_date(text):
    """Return (date, span) for the first valid subject date."""
    for match in _NAMED_DATE_RE.finditer(text):
        month_name = match.group("month") or match.group("month2")
        day = match.group("day") or match.group("day2")
        year = match.group("year") or match.group("year2")
        found = calendar_date(year, MONTH_NUMBERS[month_name.lower()], day)
        if found:
            return found, match.span()
    for match in _ISO_DATE_RE.finditer(text):
        found = calendar_date(
            match.group("iso_year"),
            match.group("iso_month"),
            match.group("iso_day"),
        )
        if found:
            return found, match.span()
    return None, None


def newsletter_title(subject):
    text = prepare_subject(subject)
    _found, span = find_publication_date(text)
    if span:
        text = text[:span[0]] + " " + text[span[1]:]
    text = _SEPARATOR_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip(" \t-–—|/,")
    return text or "Church Newsletter"


def sent_date(message):
    try:
        return parsedate_to_datetime(message["Date"]).date().isoformat()
    except (TypeError, ValueError, OverflowError, IndexError):
        return datetime.now(timezone.utc).date().isoformat()


def publication_date_from_subject(subject):
    """Return an ISO publication date from the subject, or None.

    Deletion requires an explicit valid date in the subject and must
    never fall back to the email's sent date.
    """
    found, _span = find_publication_date(prepare_subject(subject))
    if found:
        return found.isoformat()
    return None


def get_issue_date(message):
    subject = str(message.get("Subject") or "")
    found = publication_date_from_subject(subject)
    if found:
        return found
    return sent_date(message)


def get_message_id(message, raw):
    message_id = str(message.get("Message-ID", "")).strip()

    if message_id:
        return message_id

    return hashlib.sha256(raw).hexdigest()


def read_metadata(path):
    metadata = {}
    content = path.read_text(encoding="utf-8")

    if not content.startswith("---\n"):
        return metadata

    for line in content.splitlines()[1:]:
        if line == "---":
            break

        key, separator, value = line.partition(":")

        if not separator:
            continue

        if key not in {"title", "date", "message_id", "message_ids"}:
            continue

        value = value.strip()

        try:
            metadata[key] = json.loads(value)
        except json.JSONDecodeError:
            metadata[key] = value.strip("'\"")

    return metadata


def trusted_authentication_result(message):
    """Return Purelymail's own Authentication-Results value.

    Only the topmost header is eligible. A sender can add a later
    header, including one that pretends to be from Purelymail, but
    Purelymail prepends the result it actually produced. Headers from
    any other service, and ARC results, are ignored.
    """
    results = message.get_all("Authentication-Results") or []
    if not results:
        return None
    payload = str(results[0]).strip()
    authserv = payload.split(";", 1)[0].strip().lower()
    authserv = re.sub(r"\s+\d+$", "", authserv)
    if not re.search(r"(^|\.)purelymail\.com$", authserv):
        return None
    return payload


def authentication_aligns(payload, domain):
    if re.search(r"\bdmarc=fail\b", payload, re.IGNORECASE):
        return False, "DMARC failed"

    for statement in payload.split(";")[1:]:
        method = re.search(
            r"\b(dmarc|dkim|spf)=pass\b", statement, re.IGNORECASE
        )
        if not method:
            continue
        name = method.group(1).lower()
        if name == "dmarc":
            header_from = re.search(
                r"header\.from=([^\s;]+)", statement, re.IGNORECASE
            )
            if header_from and header_from.group(1).lower() != domain:
                return False, "authenticated domain does not match From"
            return True, "authenticated"
        if name == "dkim":
            signed = re.search(
                r"header\.d=([^\s;]+)", statement, re.IGNORECASE
            )
            if signed and signed.group(1).lower() == domain:
                return True, "authenticated"
        if name == "spf":
            mail_from = re.search(
                r"smtp\.mailfrom=?<?([^>\s;]+)", statement, re.IGNORECASE
            )
            if mail_from and mail_from.group(1).lower().rsplit("@", 1)[-1] == domain:
                return True, "authenticated"
    return False, "authenticated domain does not match From"


def sender_check(message):
    """Return (allowed, sender, reason).

    The From address must be authorized, and Purelymail's own
    Authentication-Results header must show SPF, DKIM, or DMARC
    passing for that same domain.
    """
    sender = parseaddr(str(message.get("From", "")))[1].lower()
    if sender not in AUTHORIZED_SENDERS:
        return False, sender, "unauthorized sender"

    payload = trusted_authentication_result(message)
    if payload is None:
        results = message.get_all("Authentication-Results") or []
        reason = (
            "missing Authentication-Results"
            if not results
            else "untrusted Authentication-Results"
        )
        return False, sender, reason

    aligned, reason = authentication_aligns(payload, sender.split("@", 1)[-1])
    return aligned, sender, reason


def should_mark_seen(filename, message_id, committed_files, committed_ids):
    """A message is marked read only after its file was already on main.

    The snapshot is taken before this run writes anything, so a file
    saved or deleted during the current run cannot be marked read
    before the workflow pushes it. Deletion message ids are recorded
    in deleted-message-ids.json so they remain known after the
    newsletter file is removed.
    """
    return filename in committed_files or message_id in committed_ids


def deleted_message_ids_file():
    return NEWSLETTERS / "deleted-message-ids.json"


def load_deleted_message_ids():
    path = deleted_message_ids_file()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, str) and item]


def record_deleted_message_id(message_id):
    """Remember a deletion so it can be acknowledged after the push."""
    if not message_id:
        return
    ids = load_deleted_message_ids()
    if message_id not in ids:
        ids.append(message_id)
    deleted_message_ids_file().write_text(
        json.dumps(ids, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def existing_message_ids():
    ids = set()

    for path in NEWSLETTERS.glob("*.md"):
        metadata = read_metadata(path)

        if metadata.get("message_id"):
            ids.add(metadata["message_id"])
        for item in metadata.get("message_ids") or []:
            if item:
                ids.add(item)

    ids.update(load_deleted_message_ids())
    return ids


def matching_newsletters(date, title):
    """Return newsletter paths that match one publication date and title.

    Deletion requires exactly one match. Matching uses the publication
    date plus either the expected file name or the same normalized
    title slug stored in front matter.
    """
    if not date or not title:
        return []
    expected = f"{date}-{slugify(title)}.md"
    slug = slugify(title)
    matches = []
    seen = set()
    for path in sorted(NEWSLETTERS.glob("*.md")):
        metadata = read_metadata(path)
        if metadata.get("date") != date:
            continue
        meta_title = metadata.get("title") or ""
        if path.name == expected or slugify(meta_title) == slug:
            if path.resolve() in seen:
                continue
            seen.add(path.resolve())
            matches.append(path)
    return matches


def save_images(message):
    images = {}
    attachments = []

    for part in message.walk():
        content_type = part.get_content_type()

        if content_type not in IMAGE_TYPES:
            continue

        data = part.get_payload(decode=True)

        if not data or len(data) > MAX_IMAGE_SIZE:
            continue

        digest = hashlib.sha256(data).hexdigest()
        filename = digest + IMAGE_TYPES[content_type]
        destination = MEDIA / filename

        if not destination.exists():
            destination.write_bytes(data)

        relative_path = f"media/{filename}"

        content_id = str(
            part.get("Content-ID", "")
        ).strip("<> ")

        if content_id:
            images[content_id] = relative_path
        else:
            attachments.append(relative_path)

    return images, attachments


def extract_body(message, images, attachments):
    body_part = message.get_body(
        preferencelist=("html", "plain")
    )

    if body_part is None:
        raise ValueError("Email has no readable body")

    body = body_part.get_content()

    if body_part.get_content_type() == "text/html":
        return prepare_newsletter_html(body, images, attachments)

    text = clean_plain_text(body)
    return prepare_newsletter_html(
        "<p>" + html.escape(text).replace("\n", "<br>") + "</p>",
        images,
        attachments,
    )


def save_newsletter(message, message_id, destination):
    subject = str(message.get("Subject") or "")
    title = newsletter_title(subject)
    date = get_issue_date(message)
    message_ids = []
    if destination.exists():
        existing = read_metadata(destination)
        title = existing.get("title") or title
        date = existing.get("date") or date
        if existing.get("message_id"):
            message_ids.append(existing["message_id"])
        message_ids.extend(existing.get("message_ids") or [])
    if message_id not in message_ids:
        message_ids.append(message_id)
    message_ids = [item for item in dict.fromkeys(message_ids) if item]

    images, attachments = save_images(message)
    body = extract_body(message, images, attachments)

    # JSON-quoted strings are also valid YAML scalars.
    content = (
        "---\n"
        f"title: {json.dumps(title, ensure_ascii=False)}\n"
        f"date: {json.dumps(date)}\n"
        f"message_id: {json.dumps(message_id)}\n"
        f"message_ids: {json.dumps(message_ids, ensure_ascii=False)}\n"
        f"body: {json.dumps(body, ensure_ascii=False)}\n"
        "---\n"
    )

    destination.write_text(content, encoding="utf-8")


def delete_newsletter(destination, message_id):
    """Remove one newsletter file and record the deletion message id.

    Embedded images under media/ are left in place because other
    issues may still reference them. The deleted Markdown remains
    recoverable from Git history after the workflow commits.
    """
    if destination.exists():
        destination.unlink()
    record_deleted_message_id(message_id)


# ==========================================
# Homepage preview of the latest newsletter
# ==========================================

_BIBLE_BOOKS = (
    "Song of Solomon|Song of Songs|1 Samuel|2 Samuel|1 Kings|2 Kings|"
    "1 Chronicles|2 Chronicles|1 Corinthians|2 Corinthians|"
    "1 Thessalonians|2 Thessalonians|1 Timothy|2 Timothy|"
    "1 Peter|2 Peter|1 John|2 John|3 John|"
    "Genesis|Exodus|Leviticus|Numbers|Deuteronomy|Joshua|Judges|Ruth|"
    "Ezra|Nehemiah|Esther|Job|Psalms|Psalm|Proverbs|Ecclesiastes|"
    "Isaiah|Jeremiah|Lamentations|Ezekiel|Daniel|Hosea|Joel|Amos|"
    "Obadiah|Jonah|Micah|Nahum|Habakkuk|Zephaniah|Haggai|Zechariah|"
    "Malachi|Matthew|Mark|Luke|John|Acts|Romans|Galatians|Ephesians|"
    "Philippians|Colossians|Titus|Philemon|Hebrews|James|Jude|Revelation"
)
_SCRIPTURE_REFERENCE_RE = re.compile(
    rf"(?P<ref>(?:[1-3]\s+)?(?:{_BIBLE_BOOKS}))\s+"
    rf"\d{{1,3}}(?::\s*\d{{1,3}}(?:\s*[-–—]\s*\d{{1,3}})?)?",
    re.IGNORECASE,
)
_TRANSLATION_RE = re.compile(
    r"\b(King James Version|New International Version|KJV|NKJV|NIV|ESV|NLT|NASB|NRSV|AMP)\b",
    re.IGNORECASE,
)
_URL_TEXT_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_SCRIPTURE_HEADINGS = {"sermon", "scripture", "weekly scripture"}
_SONG_HEADINGS = {
    "hymn", "hymns", "song", "songs", "songs of worship",
    "worship songs", "song of worship", "music",
}
_SECTION_HEADINGS = _SCRIPTURE_HEADINGS | _SONG_HEADINGS | {
    "praise reports", "praise report", "praise and prayer report",
    "prayers", "prayers for the people", "prayers of the people",
    "prayer", "prayer requests",
    "greetings", "donations", "donation", "peace and blessings",
}
_SAFE_ISSUE_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\.md")


class _NewsletterBlocks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.buffer = []
        self.skip = 0
        self.link_depth = 0
        self.link_text = []

    def _flush(self):
        text = re.sub(r"\s+", " ", "".join(self.buffer)).strip()
        self.buffer = []
        if text:
            self.blocks.append({"kind": "text", "text": text})

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.skip += 1
            return
        if self.skip:
            return
        attrs = {key.lower(): value or "" for key, value in attrs}
        if tag == "img":
            self._flush()
            self.blocks.append({"kind": "image", "text": attrs.get("alt") or ""})
            return
        if tag == "a":
            self.link_depth += 1
            self.link_text = []
            return
        if tag == "br":
            self.buffer.append(" ")
        if tag in {"div", "p", "li", "h1", "h2", "h3", "h4", "tr", "blockquote"}:
            self._flush()

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.skip:
            self.skip -= 1
            return
        if self.skip:
            return
        if tag == "a" and self.link_depth:
            self.link_depth -= 1
            text = re.sub(r"\s+", " ", "".join(self.link_text)).strip()
            self.link_text = []
            if text and not _URL_TEXT_RE.fullmatch(text):
                self.buffer.append(text + " ")
            return
        if tag in {"div", "p", "li", "h1", "h2", "h3", "h4", "tr", "blockquote"}:
            self._flush()

    def handle_data(self, data):
        if self.skip:
            return
        if self.link_depth:
            self.link_text.append(data)
            return
        self.buffer.append(data)

    def close(self):
        super().close()
        self._flush()


def newsletter_blocks(markup):
    parser = _NewsletterBlocks()
    parser.feed(markup or "")
    parser.close()
    return parser.blocks


def section_heading(text):
    cleaned = re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()
    if cleaned in _SECTION_HEADINGS:
        return cleaned
    return ""


def clean_passage(text):
    text = (text or "").replace("\xa0", " ")
    text = re.sub(r"\[\s*[a-zA-Z]\s*\]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = text.strip(" \t\"“”'«»")
    text = text.lstrip(".,;:")
    return re.sub(r"\s+", " ", text).strip()


def quote_is_closed(text):
    plain = text.replace("“", "\"").replace("”", "\"")
    return plain.count("\"") % 2 == 0 and "\"" in text


def excerpt_words(text, limit=50):
    words = text.split()
    if len(words) <= limit:
        return text, False
    return " ".join(words[:limit]) + "…", True


def collect_passage(blocks, start, match):
    parts = []
    remainder = blocks[start]["text"][match.end():].strip(" :")
    if remainder:
        parts.append(remainder)
    for block in blocks[start + 1:]:
        if block["kind"] != "text":
            continue
        if section_heading(block["text"]) or _SCRIPTURE_REFERENCE_RE.search(block["text"]):
            break
        if parts and quote_is_closed(" ".join(parts)):
            break
        parts.append(block["text"])
    return clean_passage(" ".join(parts))


def extract_scripture(blocks):
    """Use the sermon or scripture section, not later Bible mentions."""
    collecting = False
    section = []
    for block in blocks:
        if block["kind"] != "text":
            if collecting:
                section.append(block)
            continue
        heading = section_heading(block["text"])
        if heading:
            if collecting:
                break
            collecting = heading in _SCRIPTURE_HEADINGS
            continue
        if collecting:
            section.append(block)

    for index, block in enumerate(section):
        if block["kind"] != "text":
            continue
        match = _SCRIPTURE_REFERENCE_RE.search(block["text"])
        if not match:
            continue
        passage = collect_passage(section, index, match)
        if len(passage.split()) < 4:
            continue
        text, is_excerpt = excerpt_words(passage)
        section_text = " ".join(
            item["text"] for item in section if item["kind"] == "text"
        )
        translation = _TRANSLATION_RE.search(section_text)
        return {
            "text": text,
            "reference": re.sub(r"\s+", " ", match.group(0)).strip(),
            "translation": translation.group(0) if translation else None,
            "is_excerpt": is_excerpt,
        }
    return None


def clean_song_title(text):
    text = _URL_TEXT_RE.sub(" ", text or "")
    text = text.replace("\xa0", " ")
    text = re.sub(r"\s+", " ", text).strip(" -–—|")
    words = text.split()
    if not text or not words or len(words) > 18 or len(text) > 180:
        return ""
    if "@" in text or section_heading(text):
        return ""
    if re.match(r"(?i)^prayers?\b", text):
        return ""
    if _URL_TEXT_RE.fullmatch(text):
        return ""
    return text


def song_continues(title, pending):
    """A credit or occasion line belongs to the hymn above it."""
    if not pending:
        return False
    if re.match(r"(?i)^and\b", title):
        return True
    previous = " ".join(pending)
    return bool(re.search(r"\s[-–—]\s", previous)) and not re.search(r"\s[-–—]\s", title)


def extract_songs(blocks):
    songs = []
    seen = set()
    collecting = False
    pending = []

    def flush():
        if not pending:
            return
        title = clean_song_title(" ".join(pending))
        pending.clear()
        if not title:
            return
        key = title.casefold()
        if key in seen or len(songs) == 3:
            return
        seen.add(key)
        songs.append(title)

    for block in blocks:
        if block["kind"] == "image":
            if collecting:
                flush()
            continue
        if block["kind"] != "text":
            continue
        heading = section_heading(block["text"])
        if heading:
            if collecting and heading not in _SONG_HEADINGS:
                flush()
                break
            collecting = heading in _SONG_HEADINGS
            continue
        if not collecting:
            continue
        if _URL_TEXT_RE.search(block["text"]) and not clean_song_title(block["text"]):
            flush()
            continue
        title = clean_song_title(block["text"])
        if not title:
            continue
        if pending and not song_continues(title, pending):
            flush()
        if len(songs) == 3:
            pending.clear()
            break
        pending.append(title)
    flush()
    return songs


def extract_homepage_preview(markup):
    blocks = newsletter_blocks(markup)
    return extract_scripture(blocks), extract_songs(blocks)


def read_issue_body(path):
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return ""
    end = text.find("\n---", 3)
    if end == -1:
        return ""
    for line in text[4:end].split("\n"):
        if line.startswith("body:"):
            try:
                value = json.loads(line.split(":", 1)[1].strip())
            except json.JSONDecodeError:
                return ""
            return value if isinstance(value, str) else ""
    return ""


def latest_message_payload(issues):
    payload = {
        "publication_date": None,
        "newsletter_file": None,
        "scripture": None,
        "songs": [],
    }
    if not issues:
        return payload
    latest = issues[0]
    filename = latest.get("filename") or ""
    date = latest.get("date") or ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
        payload["publication_date"] = date
    if _SAFE_ISSUE_RE.fullmatch(filename):
        payload["newsletter_file"] = filename
    path = NEWSLETTERS / filename
    if not payload["newsletter_file"] or not path.is_file():
        return payload
    try:
        scripture, songs = extract_homepage_preview(read_issue_body(path))
    except Exception:
        return payload
    payload["scripture"] = scripture
    payload["songs"] = songs
    return payload


def write_latest_message(issues):
    """Refresh the homepage preview from the newest publication date.

    A failure here must not discard newsletters that were already saved.
    The same inputs always produce the same file, and an unchanged file
    is left untouched.
    """
    try:
        payload = latest_message_payload(issues)
        content = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    except Exception:
        print("Homepage preview was not updated.")
        return False
    if LATEST_MESSAGE_FILE.exists():
        current = LATEST_MESSAGE_FILE.read_text(encoding="utf-8")
        if current == content:
            return False
    LATEST_MESSAGE_FILE.write_text(content, encoding="utf-8")
    return True


# ==========================================
# Rebuild newsletter archive
# ==========================================

def write_sitemap(issues):
    """Keep sitemap.xml aligned with the public newsletter archive."""
    urls = [
        f"{SITE_ORIGIN}/",
        f"{SITE_ORIGIN}/zoom-worship/",
        f"{SITE_ORIGIN}/homebound-worship/",
        f"{SITE_ORIGIN}/online-fellowship/",
        f"{SITE_ORIGIN}/newsletter.html",
    ]
    for issue in issues:
        filename = issue.get("filename") or ""
        if not filename:
            continue
        urls.append(
            f"{SITE_ORIGIN}/newsletter.html?issue={filename}"
        )
    urls.extend(
        [
            f"{SITE_ORIGIN}/privacy.html",
            f"{SITE_ORIGIN}/terms.html",
        ]
    )

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for url in urls:
        lines.append("  <url>")
        lines.append(f"    <loc>{html.escape(url, quote=True)}</loc>")
        lines.append("  </url>")
    lines.append("</urlset>")
    lines.append("")

    SITEMAP_FILE.write_text("\n".join(lines), encoding="utf-8")


def rebuild_index():
    issues = []

    for path in NEWSLETTERS.glob("*.md"):
        metadata = read_metadata(path)

        if not metadata.get("title"):
            continue

        if not metadata.get("date"):
            continue

        issues.append({
            "title": metadata["title"],
            "date": metadata["date"],
            "filename": path.name,
        })

    issues.sort(
        key=lambda issue: (
            issue["date"], issue["filename"]
        ),
        reverse=True,
    )

    INDEX_FILE.write_text(
        json.dumps(issues, indent=2, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    write_latest_message(issues)
    write_sitemap(issues)

    print(f"Archive contains {len(issues)} newsletter(s).")


# ==========================================
# Connect to Purelymail and import
# ==========================================

def mark_seen(mailbox, uid):
    status, _ = mailbox.uid("store", uid, "+FLAGS", r"(\Seen)")
    if status != "OK":
        raise RuntimeError("Could not mark email as seen")


def unique_destination(date, title, message_id):
    """One publication date and title identify one newsletter.

    A later forward has a different message id, but it uses this same
    file so it is not imported again. message_id is retained for callers
    that already track exact messages.
    """
    del message_id
    filename = f"{date}-{slugify(title)}.md"
    return filename, NEWSLETTERS / filename


def main():
    print("Starting newsletter import.")

    imap_user = os.environ.get("NEWSLETTER_IMAP_USER")
    imap_password = os.environ.get("NEWSLETTER_IMAP_PASSWORD")
    if not imap_user or not imap_password:
        raise SystemExit(
            "NEWSLETTER_IMAP_USER and NEWSLETTER_IMAP_PASSWORD are required"
        )

    committed_ids = existing_message_ids()
    committed_files = {
        path.name for path in NEWSLETTERS.glob("*.md")
    }
    known_ids = set(committed_ids)

    imported = 0
    skipped = 0

    context = ssl.create_default_context()

    with imaplib.IMAP4_SSL(
        IMAP_HOST,
        IMAP_PORT,
        ssl_context=context,
        timeout=60,
    ) as mailbox:

        try:
            mailbox.login(imap_user, imap_password)
        except imaplib.IMAP4.error:
            raise RuntimeError("Purelymail rejected the mailbox login") from None

        status, _ = mailbox.select("INBOX")

        if status != "OK":
            raise RuntimeError("Could not open INBOX")

        print("Connected to Purelymail successfully.")

        status, results = mailbox.uid("search", None, "UNSEEN")

        if status != "OK":
            raise RuntimeError("Could not search mailbox")

        message_uids = results[0].split()

        print(f"Found {len(message_uids)} unread message(s).")

        for uid in message_uids:

            status, response = mailbox.uid(
                "fetch", uid, "(BODY.PEEK[])"
            )

            if status != "OK":
                raise RuntimeError("Could not fetch email")

            raw = next(
                (
                    item[1]
                    for item in response
                    if isinstance(item, tuple)
                ),
                None,
            )

            if raw is None:
                raise RuntimeError("Email content unavailable")

            message = email.message_from_bytes(
                raw, policy=policy.default
            )

            allowed, sender, reason = sender_check(message)
            if not allowed:
                print(f"Skipped {sender or 'unknown sender'}: {reason}.")
                skipped += 1
                continue

            message_id = get_message_id(message, raw)
            subject = str(message.get("Subject") or "")
            title = newsletter_title(subject)

            if is_delete(subject):
                date = publication_date_from_subject(subject)
                if date is None:
                    print(
                        "Rejected deletion with no publication "
                        "date in the subject."
                    )
                    skipped += 1
                    continue
                matches = matching_newsletters(date, title)
                if len(matches) > 1:
                    names = ", ".join(path.name for path in matches)
                    print(
                        "Rejected ambiguous deletion matching "
                        f"{len(matches)} newsletters: {names}"
                    )
                    skipped += 1
                    continue
                if matches:
                    destination = matches[0]
                    filename = destination.name
                else:
                    filename, destination = unique_destination(
                        date, title, message_id
                    )
                match_count = len(matches)
            else:
                date = get_issue_date(message)
                filename, destination = unique_destination(
                    date, title, message_id
                )
                match_count = None

            plan = import_plan(
                subject,
                message_id,
                known_ids,
                destination,
                match_count=match_count,
            )

            if plan == "reject":
                if is_delete(subject):
                    print(
                        "Rejected deletion with no matching "
                        f"newsletter: {filename}"
                    )
                else:
                    print(
                        "Rejected correction with no matching "
                        f"newsletter: {filename}"
                    )
                skipped += 1
                continue

            if plan == "skip":
                # Only acknowledge issues that were already
                # present when this workflow checked out main.
                # A message saved or deleted during this run
                # stays unread until a later run sees the
                # committed file or recorded deletion id.
                if should_mark_seen(
                    filename, message_id, committed_files, committed_ids
                ):
                    mark_seen(mailbox, uid)

                print("Skipped existing newsletter.")
                skipped += 1
                continue

            if plan == "delete":
                delete_newsletter(destination, message_id)
                known_ids.add(message_id)
                imported += 1
                print(f"Deleted newsletter: {filename}")
                # Leave deletion messages unread until the
                # next run confirms the recorded id is on main.
                continue

            save_newsletter(
                message, message_id, destination
            )

            known_ids.add(message_id)
            imported += 1

            if plan == "correct":
                print(f"Corrected newsletter: {filename}")
            else:
                print(f"Saved newsletter: {filename}")

            # Leave newly imported messages unread until
            # the next run confirms they exist on main.

    rebuild_index()

    print(f"Imported: {imported}")
    print(f"Skipped: {skipped}")
    print("Newsletter import completed successfully.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--rebuild-index":
        rebuild_index()
    else:
        main()
