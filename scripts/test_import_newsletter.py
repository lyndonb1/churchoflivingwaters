import email
import sys
import tempfile
import unittest
from email import policy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import import_newsletter as importer


class NewsletterImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.original = (
            importer.NEWSLETTERS,
            importer.MEDIA,
            importer.INDEX_FILE,
        )
        importer.NEWSLETTERS = root / "newsletters"
        importer.MEDIA = root / "media"
        importer.INDEX_FILE = importer.NEWSLETTERS / "index.json"
        importer.NEWSLETTERS.mkdir()
        importer.MEDIA.mkdir()

    def tearDown(self):
        (
            importer.NEWSLETTERS,
            importer.MEDIA,
            importer.INDEX_FILE,
        ) = self.original
        self.temp.cleanup()

    def message(self, sender, results):
        raw = (
            f"From: {sender}\r\n"
            "Subject: Weekly News\r\n"
            "Date: Tue, 16 Dec 2025 12:00:00 +0000\r\n"
            "Message-ID: <weekly@church>\r\n"
            f"Authentication-Results: {results}\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            "\r\n"
            "Hello\r\n"
        ).encode()
        return email.message_from_bytes(raw, policy=policy.default), raw

    def test_authorized_authenticated_sender_is_accepted(self):
        message, _ = self.message(
            "Mole Daughtry <moledaughtry@aol.com>",
            "mx.purelymail.com; dkim=pass header.d=aol.com; dmarc=pass header.from=aol.com",
        )
        allowed, sender, reason = importer.sender_check(message)
        self.assertTrue(allowed, reason)
        self.assertEqual(sender, "moledaughtry@aol.com")

    def test_second_authorized_sender_is_accepted(self):
        message, _ = self.message(
            "lyndonb1001@gmail.com",
            "mx.purelymail.com; spf=pass smtp.mailfrom=gmail.com; dkim=pass header.d=gmail.com; dmarc=pass header.from=gmail.com",
        )
        allowed, _, reason = importer.sender_check(message)
        self.assertTrue(allowed, reason)

    def test_unauthorized_sender_is_rejected(self):
        message, _ = self.message(
            "stranger@example.com",
            "mx.purelymail.com; dmarc=pass header.from=example.com",
        )
        allowed, sender, reason = importer.sender_check(message)
        self.assertFalse(allowed)
        self.assertEqual(sender, "stranger@example.com")
        self.assertEqual(reason, "unauthorized sender")

    def test_dmarc_failure_is_rejected(self):
        message, _ = self.message(
            "moledaughtry@aol.com",
            "mx.purelymail.com; dmarc=fail header.from=aol.com",
        )
        allowed, _, reason = importer.sender_check(message)
        self.assertFalse(allowed)
        self.assertEqual(reason, "DMARC failed")

    def test_missing_authentication_results_are_rejected(self):
        raw = (
            "From: moledaughtry@aol.com\r\n"
            "Subject: Weekly News\r\n"
            "Content-Type: text/plain\r\n"
            "\r\n"
            "Hello\r\n"
        ).encode()
        message = email.message_from_bytes(raw, policy=policy.default)
        allowed, _, reason = importer.sender_check(message)
        self.assertFalse(allowed)
        self.assertEqual(reason, "missing Authentication-Results")

    def test_forged_pass_does_not_override_purelymail_failure(self):
        raw = (
            "From: moledaughtry@aol.com\r\n"
            "Authentication-Results: mx.purelymail.com; dmarc=fail header.from=aol.com\r\n"
            "Authentication-Results: forged.example; dmarc=pass header.from=aol.com\r\n"
            "Content-Type: text/plain\r\n"
            "\r\n"
            "Hello\r\n"
        ).encode()
        message = email.message_from_bytes(raw, policy=policy.default)
        allowed, _, reason = importer.sender_check(message)
        self.assertFalse(allowed)
        self.assertEqual(reason, "DMARC failed")

    def test_sender_supplied_authentication_header_is_rejected(self):
        message, _ = self.message(
            "moledaughtry@aol.com",
            "forged.example; dmarc=pass header.from=aol.com",
        )
        allowed, _, reason = importer.sender_check(message)
        self.assertFalse(allowed)
        self.assertEqual(reason, "untrusted Authentication-Results")

    def test_passing_result_for_a_different_domain_is_rejected(self):
        message, _ = self.message(
            "moledaughtry@aol.com",
            "purelymail.com; dkim=pass header.d=evil.example",
        )
        allowed, _, reason = importer.sender_check(message)
        self.assertFalse(allowed)
        self.assertIn("does not match", reason)

    def test_message_is_not_marked_read_before_the_file_is_on_main(self):
        self.assertFalse(
            importer.should_mark_seen("2025-12-21-news.md", "<new@church>", set(), set())
        )
        self.assertTrue(
            importer.should_mark_seen(
                "2025-12-21-news.md", "<new@church>", {"2025-12-21-news.md"}, set()
            )
        )

    def test_mismatched_authenticated_domain_is_rejected(self):
        message, _ = self.message(
            "moledaughtry@aol.com",
            "mx.purelymail.com; dmarc=pass header.from=example.net",
        )
        allowed, _, reason = importer.sender_check(message)
        self.assertFalse(allowed)
        self.assertIn("does not match", reason)

    def test_html_keeps_embedded_and_https_images_and_drops_scripts(self):
        parser = importer.NewsletterHTML({"pic@church": "media/pic.png"})
        parser.feed(
            "<p>Hello</p>"
            '<img src="cid:pic@church" alt="Altar">'
            "<script>alert(1)</script>"
            '<a href="javascript:alert(1)">bad</a>'
            '<a href="https://njcogchurch.org/newsletter.html">site</a>'
            '<img src="https://example.com/photo.jpg" alt="Photo">'
        )
        parser.close()
        result = parser.result()
        self.assertIn("media/pic.png", result)
        self.assertIn("https://example.com/photo.jpg", result)
        self.assertIn("https://njcogchurch.org/newsletter.html", result)
        self.assertNotIn("alert", result)
        self.assertNotIn("javascript:", result)
        parser = importer.NewsletterHTML({})
        parser.feed('<a href="https://ok.example/\"><script>alert(1)</script>">x</a>')
        parser.close()
        self.assertNotIn("<script>", parser.result().lower())
        self.assertNotIn("alert", parser.result())

    def test_duplicate_message_uses_the_existing_file(self):
        message, raw = self.message(
            "moledaughtry@aol.com",
            "mx.purelymail.com; dmarc=pass header.from=aol.com",
        )
        message_id = importer.get_message_id(message, raw)
        filename, destination = importer.unique_destination(
            "2025-12-16", "Weekly News", message_id
        )
        destination.write_text(
            "---\n"
            'title: "Weekly News"\n'
            'date: "2025-12-16"\n'
            f"message_id: {importer.json.dumps(message_id)}\n"
            "---\n",
            encoding="utf-8",
        )
        again_name, again_path = importer.unique_destination(
            "2025-12-16", "Weekly News", message_id
        )
        self.assertEqual(again_name, filename)
        self.assertTrue(again_path.exists())

    def test_different_message_with_the_same_title_gets_its_own_file(self):
        first = importer.NEWSLETTERS / "2025-12-16-weekly-news.md"
        first.write_text(
            "---\n"
            'title: "Weekly News"\n'
            'date: "2025-12-16"\n'
            'message_id: "<first@church>"\n'
            "---\n",
            encoding="utf-8",
        )
        filename, destination = importer.unique_destination(
            "2025-12-16", "Weekly News", "<second@church>"
        )
        self.assertNotEqual(filename, first.name)
        self.assertFalse(destination.exists())

    def test_index_lists_newest_issue_first(self):
        older = importer.NEWSLETTERS / "2025-12-14-older.md"
        newer = importer.NEWSLETTERS / "2025-12-21-newer.md"
        older.write_text('---\ntitle: "Older"\ndate: "2025-12-14"\n---\n', encoding="utf-8")
        newer.write_text('---\ntitle: "Newer"\ndate: "2025-12-21"\n---\n', encoding="utf-8")
        importer.rebuild_index()
        issues = importer.json.loads(importer.INDEX_FILE.read_text(encoding="utf-8"))
        self.assertEqual([issue["filename"] for issue in issues], [newer.name, older.name])


if __name__ == "__main__":
    unittest.main()
