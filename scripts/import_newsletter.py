
import os
import re
import ssl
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
IMAP_USER = os.environ["NEWSLETTER_IMAP_USER"]
IMAP_PASSWORD = os.environ["NEWSLETTER_IMAP_PASSWORD"]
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
            href = attrs.get("href") or ""
            try:
                scheme = urlsplit(href).scheme.lower()
            except ValueError:
                scheme = ""

            if scheme in {"https", "http", "mailto"}:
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
            else:
                src = ""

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

def slugify(value):
    value = unicodedata.normalize("NFKD", value)
    value = value.encode("ascii", "ignore").decode()
    value = value.lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")[:80] or "newsletter"


def get_issue_date(message):
    try:
        date = parsedate_to_datetime(message["Date"])
        return date.date().isoformat()
    except (TypeError, ValueError, OverflowError):
        return datetime.now(timezone.utc).date().isoformat()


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

        if key not in {"title", "date", "message_id"}:
            continue

        value = value.strip()

        try:
            metadata[key] = json.loads(value)
        except json.JSONDecodeError:
            metadata[key] = value.strip("'\"")

    return metadata


def existing_message_ids():
    ids = set()

    for path in NEWSLETTERS.glob("*.md"):
        metadata = read_metadata(path)

        if metadata.get("message_id"):
            ids.add(metadata["message_id"])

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
    title = str(message.get("Subject") or "Church Newsletter")
    date = get_issue_date(message)

    images, attachments = save_images(message)
    body = extract_body(message, images, attachments)

    # JSON-quoted strings are also valid YAML scalars.
    content = (
        "---\n"
        f"title: {json.dumps(title, ensure_ascii=False)}\n"
        f"date: {json.dumps(date)}\n"
        f"message_id: {json.dumps(message_id)}\n"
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

def main():
    print("Starting newsletter import.")

    known_ids = existing_message_ids()
    committed_files = {
        path.name for path in NEWSLETTERS.glob("*.md")
    }

    imported = 0
    skipped = 0

    context = ssl.create_default_context()

    with imaplib.IMAP4_SSL(
        IMAP_HOST,
        IMAP_PORT,
        ssl_context=context,
        timeout=60,
    ) as mailbox:

        mailbox.login(IMAP_USER, IMAP_PASSWORD)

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

            sender = parseaddr(
                str(message.get("From", ""))
            )[1].lower()

            if sender not in AUTHORIZED_SENDERS:
                print("Skipped unauthorized sender.")
                skipped += 1
                continue

            message_id = get_message_id(message, raw)
            title = str(
                message.get("Subject") or "Church Newsletter"
            )
            date = get_issue_date(message)

            filename = f"{date}-{slugify(title)}.md"
            destination = NEWSLETTERS / filename

            if message_id in known_ids or destination.exists():

                # Only acknowledge issues that were already
                # present when this workflow checked out main.
                if (
                    filename in committed_files
                    or message_id in existing_committed_ids
                ):
                    status, _ = mailbox.uid(
                        "store", uid, "+FLAGS", r"(\Seen)"
                    )

                    if status != "OK":
                        raise RuntimeError(
                            "Could not mark email as seen"
                        )

                print("Skipped existing newsletter.")
                skipped += 1
                continue

            save_newsletter(
                message, message_id, destination
            )

            known_ids.add(message_id)
            imported += 1

            print(f"Saved newsletter: {filename}")

            # Leave newly imported messages unread until
            # the next run confirms they exist on main.

    rebuild_index()

    print(f"Imported: {imported}")
    print(f"Skipped: {skipped}")
    print("Newsletter import completed successfully.")


if __name__ == "__main__":
    existing_committed_ids = existing_message_ids()
    main()
