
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
}

ROOT = Path(__file__).resolve().parent.parent
NEWSLETTERS = ROOT / "newsletters"
MEDIA = ROOT / "media"
INDEX_FILE = NEWSLETTERS / "index.json"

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
        "strong", "b", "em", "i", "u",
        "ul", "ol", "li", "blockquote",
        "table", "thead", "tbody",
        "tr", "td", "th", "hr",
        "a", "img", "pre", "code",
        "center", "sup", "sub",
    }

    BLOCKED_TAGS = {
        "script", "style", "iframe", "object",
        "embed", "svg", "form", "textarea",
        "button", "head", "template",
    }

    VOID_TAGS = {"br", "hr", "img"}

    def __init__(self, images):
        super().__init__(convert_charrefs=True)
        self.images = images
        self.output = []
        self.blocked = []

    def handle_starttag(self, tag, attrs):
        if self.blocked:
            if tag in self.BLOCKED_TAGS:
                self.blocked.append(tag)
            return

        if tag in self.BLOCKED_TAGS:
            self.blocked.append(tag)
            return

        if tag not in self.ALLOWED_TAGS:
            return

        attrs = dict(attrs)
        safe_attrs = []

        if tag == "a":
            href = safe_url(attrs.get("href") or "", {"https", "http", "mailto"})
            if href:
                safe_attrs.append(
                    'href="' + html.escape(href, quote=True) + '"'
                )
                safe_attrs.append(
                    'rel="noopener noreferrer"'
                )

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
            safe_attrs.append('loading="lazy"')

        attributes = (
            " " + " ".join(safe_attrs)
            if safe_attrs else ""
        )

        self.output.append(f"<{tag}{attributes}>")

    def handle_endtag(self, tag):
        if self.blocked:
            if tag == self.blocked[-1]:
                self.blocked.pop()
            return

        if (
            tag in self.ALLOWED_TAGS
            and tag not in self.VOID_TAGS
        ):
            self.output.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.blocked:
            self.output.append(html.escape(data))

    def result(self):
        return "".join(self.output)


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


def prepare_subject(subject):
    text = _PREFIX_RE.sub("", subject or "").strip()
    text = _CORRECTION_RE.sub("", text, count=1)
    return _URL_RE.sub(" ", text)


def import_plan(subject, message_id, known_ids, destination):
    """Decide what to do with one authenticated message.

    A correction replaces the matching newsletter. An ordinary repeat
    is skipped. A correction with no matching file is rejected and
    must stay unread. A message id that was already saved is skipped
    so the same correction is not applied twice.
    """
    if message_id in known_ids:
        return "skip"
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


def get_issue_date(message):
    subject = str(message.get("Subject") or "")
    found, _span = find_publication_date(prepare_subject(subject))
    if found:
        return found.isoformat()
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
    saved during the current run cannot be marked read before the
    workflow pushes it.
    """
    return filename in committed_files or message_id in committed_ids


def existing_message_ids():
    ids = set()

    for path in NEWSLETTERS.glob("*.md"):
        metadata = read_metadata(path)

        if metadata.get("message_id"):
            ids.add(metadata["message_id"])
        for item in metadata.get("message_ids") or []:
            if item:
                ids.add(item)

    return ids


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
        sanitizer = NewsletterHTML(images)
        sanitizer.feed(body)
        sanitizer.close()
        body = sanitizer.result()
    else:
        body = (
            "<p>"
            + html.escape(body).replace("\n", "<br>")
            + "</p>"
        )

    for image_path in attachments:
        safe_path = html.escape(image_path, quote=True)
        body += (
            f'<p><img src="{safe_path}" '
            'alt="Newsletter image"></p>'
        )

    return body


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


# ==========================================
# Rebuild newsletter archive
# ==========================================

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
            title = newsletter_title(str(message.get("Subject") or ""))
            date = get_issue_date(message)
            filename, destination = unique_destination(
                date, title, message_id
            )

            plan = import_plan(
                str(message.get("Subject") or ""),
                message_id,
                known_ids,
                destination,
            )

            if plan == "reject":
                print(f"Rejected correction with no matching newsletter: {filename}")
                skipped += 1
                continue

            if plan == "skip":
                # Only acknowledge issues that were already
                # present when this workflow checked out main.
                # A message saved during this run stays unread
                # until a later run sees the committed file.
                if should_mark_seen(
                    filename, message_id, committed_files, committed_ids
                ):
                    mark_seen(mailbox, uid)

                print("Skipped existing newsletter.")
                skipped += 1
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
