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
            importer.LATEST_MESSAGE_FILE,
            importer.SITEMAP_FILE,
        )
        importer.NEWSLETTERS = root / "newsletters"
        importer.MEDIA = root / "media"
        importer.INDEX_FILE = importer.NEWSLETTERS / "index.json"
        importer.LATEST_MESSAGE_FILE = importer.NEWSLETTERS / "latest-message.json"
        importer.SITEMAP_FILE = root / "sitemap.xml"
        importer.NEWSLETTERS.mkdir()
        importer.MEDIA.mkdir()

    def tearDown(self):
        (
            importer.NEWSLETTERS,
            importer.MEDIA,
            importer.INDEX_FILE,
            importer.LATEST_MESSAGE_FILE,
            importer.SITEMAP_FILE,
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

    def test_outlook_authorized_sender_is_accepted(self):
        message, _ = self.message(
            "gbi4u@outlook.com",
            "mx.purelymail.com; spf=pass smtp.mailfrom=outlook.com; dkim=pass header.d=outlook.com; dmarc=pass header.from=outlook.com",
        )
        allowed, sender, reason = importer.sender_check(message)
        self.assertTrue(allowed, reason)
        self.assertEqual(sender, "gbi4u@outlook.com")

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

    def newsletter_markup(self):
        return (
            "<style>"
            "p.headline { font-family: Georgia, \"Times New Roman\", serif; "
            "color: #123456; text-align: center; font-size: 22px; font-weight: bold; }"
            ".bad { background: url(https://evil.test/x.png); position: fixed; top: 0; }"
            "@import url(\"https://evil.test/x.css\");"
            "</style>"
            "<div onclick=\"alert(1)\" style=\"background-color: #fffaf0; padding: 12px; "
            "font-family: Georgia, serif; line-height: 1.5;\">"
            "<h1 style=\"text-align: center; color: #4a1c6b; font-size: 28px;\">Sunday News</h1>"
            "<p class=\"headline\"><b>Welcome</b> <i>friends</i> <u>today</u></p>"
            "<ul><li style=\"color: #333333;\">Prayer at 11</li></ul>"
            "<table border=\"1\" cellpadding=\"4\" style=\"border-collapse: collapse;\">"
            "<tr><td bgcolor=\"#efe6f7\" style=\"background-color: #efe6f7; padding: 8px;\">Service</td></tr>"
            "</table>"
            "<img src=\"cid:pic@church\" alt=\"Altar\" width=\"320\" height=\"180\" align=\"center\">"
            "<p style=\"text-align: center;\"><a href=\"https://njcogchurch.org/\">Church site</a></p>"
            "<p>Peace and Blessings,<br>Pastor Glen Benson<br>"
            "New Jerusalem Church of God<br>pastor@njcogchurch.org</p>"
            "</div>"
            "<p>Sent from my iPhone</p>"
        )

    def assert_original_formatting(self, published):
        self.assertIn("Sunday News", published)
        self.assertIn("<b>Welcome</b>", published)
        self.assertIn("<i>friends</i>", published)
        self.assertIn("<u>today</u>", published)
        self.assertIn("Pastor Glen Benson", published)
        self.assertIn("pastor@njcogchurch.org", published)
        self.assertIn("font-family: Georgia", published)
        self.assertIn("text-align: center", published)
        self.assertIn("#4a1c6b", published)
        self.assertIn("#123456", published)
        self.assertIn("background-color: #fffaf0", published)
        self.assertIn("line-height: 1.5", published)
        self.assertIn("border-collapse: collapse", published)
        self.assertIn('width="320"', published)
        self.assertIn('height="180"', published)
        self.assertIn("width: 320px", published)
        self.assertIn("height: 180px", published)
        self.assertIn('align="center"', published)
        self.assertIn('src="media/', published)
        self.assertIn("https://njcogchurch.org/", published)
        self.assertIn("<ul>", published)
        self.assertIn(".newsletter-content", published)
        self.assertNotIn("Sent from my iPhone", published)
        self.assertNotIn("onclick", published.lower())
        self.assertNotIn("<script", published.lower())
        self.assertNotIn("javascript:", published.lower())
        self.assertNotIn("@import", published.lower())
        self.assertNotIn("expression", published.lower())
        self.assertNotIn("url(", published.lower())
        self.assertNotIn("position:", published.lower())
        self.assertNotIn("evil.test", published)

    def test_direct_newsletter_keeps_formatting_without_email_chrome(self):
        published = importer.prepare_newsletter_html(
            "<html><head><link rel=\"stylesheet\" href=\"https://evil.test/a.css\"></head><body>"
            "<script>alert(1)</script>"
            + self.newsletter_markup()
            + "</body></html>",
            {"pic@church": "media/pic.png"},
        )
        self.assert_original_formatting(published)
        self.assertNotIn("evil.test", published)

    def test_forwarded_newsletters_keep_formatting_without_email_chrome(self):
        newsletter = self.newsletter_markup()
        wrappers = {
            "gmail": (
                "<div>Please post this on the website.</div>"
                "<div class=\"gmail_signature\">Lyndon B<br>lyndonb1001@gmail.com</div>"
                "<div class=\"gmail_quote\"><div class=\"gmail_attr\">"
                "---------- Forwarded message ---------<br>"
                "From: Mole Daughtry &lt;moledaughtry@aol.com&gt;<br>"
                "Date: Sun, Nov 1, 2026 at 9:00 AM<br>"
                "Subject: News<br>To: newsletter@njcogchurch.org<br>"
                "</div><blockquote>" + newsletter + "</blockquote></div>"
            ),
            "outlook": (
                "<html><head><style>h1 { font-weight: bold; }</style></head><body>"
                "<div>FYI, posting the attached news.</div>"
                "<div id=\"divRplyFwdMsg\"><p><b>From:</b> Mole Daughtry<br>"
                "<b>Sent:</b> Sunday, November 1, 2026 9:00 AM<br>"
                "<b>To:</b> newsletter@njcogchurch.org<br>"
                "<b>Cc:</b> office@example.com<br>"
                "<b>Subject:</b> News</p></div>"
                + newsletter + "</body></html>"
            ),
            "apple": (
                "<div>Begin forwarded message:</div><blockquote type=\"cite\">"
                "<div>From: Mole Daughtry &lt;moledaughtry@aol.com&gt;<br>"
                "Subject: News<br>Date: November 1, 2026<br>"
                "To: newsletter@njcogchurch.org<br></div>"
                + newsletter + "</blockquote>"
            ),
            "aol": (
                "<div>-----Original Message-----<br>"
                "From: Mole Daughtry<br>Sent: Sunday, November 1, 2026<br>"
                "To: newsletter@njcogchurch.org<br>Subject: News<br><br>"
                "Sunday News is continued below.</div>"
                + newsletter
            ),
        }
        for name, markup in wrappers.items():
            published = importer.prepare_newsletter_html(
                markup, {"pic@church": "media/pic.png"}
            )
            self.assert_original_formatting(published)
            self.assertNotIn("Forwarded message", published, name)
            self.assertNotIn("Begin forwarded message", published, name)
            self.assertNotIn("Original Message", published, name)
            self.assertNotIn("newsletter@njcogchurch.org", published, name)
            self.assertNotIn("Lyndon B", published, name)
            self.assertNotIn("Please post this", published, name)
            self.assertNotIn("FYI, posting", published, name)

    def test_corrected_newsletter_keeps_formatting_and_publication_date(self):
        subject = "News -- November 1, 2026"
        correction_subject = "Fwd: CORRECTION: " + subject
        title = importer.newsletter_title(subject)
        _filename, destination = importer.unique_destination("2026-11-01", title, "<original@church>")
        original = self.message_with_subject(subject, message_id="<original@church>")
        importer.save_newsletter(original, "<original@church>", destination)
        corrected = self.message_with_subject(
            correction_subject,
            sent="Wed, 18 Nov 2026 15:00:00 +0000",
            message_id="<correction-format@church>",
        )
        corrected.set_content(
            "<div>Please replace the saved issue.</div>"
            "<div>---------- Forwarded message ---------<br>"
            "From: Mole Daughtry<br>Sent: Sunday, November 1, 2026<br>"
            "To: newsletter@njcogchurch.org<br>Subject: News</div>"
            + self.newsletter_markup(),
            subtype="html",
        )
        corrected.add_related(
            bytes.fromhex(
                "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
                "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
            ),
            maintype="image",
            subtype="png",
            cid="pic@church",
        )
        self.assertEqual(
            importer.import_plan(
                correction_subject, "<correction-format@church>", set(), destination
            ),
            "correct",
        )
        importer.save_newsletter(corrected, "<correction-format@church>", destination)
        metadata = importer.read_metadata(destination)
        published = destination.read_text(encoding="utf-8")
        body = importer.json.loads(published.split("body: ", 1)[1].split("\n---", 1)[0])
        self.assertEqual(metadata["date"], "2026-11-01")
        self.assertEqual(metadata["title"], title)
        self.assert_original_formatting(body)
        published = body
        self.assertNotIn("Please replace the saved issue", published)
        self.assertNotIn("Hello from the church", published)
        self.assertNotIn("newsletter@njcogchurch.org", published)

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

    def test_forward_of_the_same_issue_uses_the_same_file(self):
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
        self.assertEqual(filename, first.name)
        self.assertTrue(destination.exists())

    def message_with_subject(self, subject, sent="Sat, 14 Nov 2026 15:00:00 +0000", message_id="<issue@church>"):
        raw = (
            "From: moledaughtry@aol.com\r\n"
            f"Subject: {subject}\r\n"
            f"Date: {sent}\r\n"
            f"Message-ID: {message_id}\r\n"
            "Authentication-Results: purelymail.com; dmarc=pass header.from=aol.com\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            "\r\n"
            "Hello from the church.\r\n"
        ).encode()
        return email.message_from_bytes(raw, policy=policy.default)

    def test_secretary_subject_uses_publication_date_not_sent_date(self):
        subject = (
            "New-Jerusalem-Church-of-God NEWS -- Sunday, NOVEMBER 1, 2026 "
            "-- https://njcogchurch.org/"
        )
        message = self.message_with_subject(subject)
        self.assertEqual(importer.get_issue_date(message), "2026-11-01")
        self.assertEqual(
            importer.newsletter_title(subject),
            "New-Jerusalem-Church-of-God NEWS",
        )
        filename, _destination = importer.unique_destination(
            importer.get_issue_date(message),
            importer.newsletter_title(subject),
            "<issue@church>",
        )
        self.assertEqual(
            filename,
            "2026-11-01-new-jerusalem-church-of-god-news.md",
        )

    def test_subject_date_formats(self):
        subjects = [
            "News -- November 1, 2026",
            "News -- Nov 1, 2026",
            "News -- NOV. 01, 2026",
            "News -- november 1, 2026",
            "News -- Sunday, November 1, 2026",
            "News -- 1 November 2026",
            "News -- 2026-11-01",
            "FW: RE: Fwd: News -- November 1, 2026 -- https://njcogchurch.org/",
        ]
        for subject in subjects:
            with self.subTest(subject=subject):
                message = self.message_with_subject(subject)
                self.assertEqual(importer.get_issue_date(message), "2026-11-01")
                self.assertNotIn("2026", importer.newsletter_title(subject))
                self.assertNotIn("http", importer.newsletter_title(subject).lower())
                self.assertNotIn("fwd", importer.newsletter_title(subject).lower())
                self.assertNotIn("sunday", importer.newsletter_title(subject).lower())

    def test_invalid_subject_date_falls_back_to_sent_date(self):
        message = self.message_with_subject(
            "News -- February 31, 2026",
            sent="Sat, 14 Nov 2026 15:00:00 +0000",
        )
        self.assertEqual(importer.get_issue_date(message), "2026-11-14")

    def test_missing_subject_date_falls_back_to_sent_date(self):
        message = self.message_with_subject(
            "News without a date",
            sent="Sat, 14 Nov 2026 15:00:00 +0000",
        )
        self.assertEqual(importer.get_issue_date(message), "2026-11-14")
        self.assertEqual(importer.newsletter_title("News without a date"), "News without a date")

    def test_forward_on_a_later_day_is_the_same_newsletter(self):
        original = (
            "New-Jerusalem-Church-of-God NEWS -- Sunday, NOVEMBER 1, 2026 "
            "-- https://njcogchurch.org/"
        )
        forwarded = "Fwd: " + original
        first = self.message_with_subject(original, message_id="<original@church>")
        second = self.message_with_subject(
            forwarded,
            sent="Wed, 18 Nov 2026 15:00:00 +0000",
            message_id="<forward@church>",
        )
        self.assertEqual(importer.get_issue_date(first), importer.get_issue_date(second))
        self.assertEqual(
            importer.newsletter_title(original),
            importer.newsletter_title(forwarded),
        )
        filename, destination = importer.unique_destination(
            importer.get_issue_date(first),
            importer.newsletter_title(original),
            "<original@church>",
        )
        destination.write_text("---\ntitle: \"News\"\ndate: \"2026-11-01\"\n---\n", encoding="utf-8")
        again_name, again_path = importer.unique_destination(
            importer.get_issue_date(second),
            importer.newsletter_title(forwarded),
            "<forward@church>",
        )
        self.assertEqual(again_name, filename)
        self.assertTrue(again_path.exists())
        self.assertTrue(filename.startswith("2026-11-01-"))

    def test_correction_replaces_content_and_keeps_the_publication_date(self):
        subject = (
            "New-Jerusalem-Church-of-God NEWS -- Sunday, NOVEMBER 1, 2026 "
            "-- https://njcogchurch.org/"
        )
        correction_subject = "Fwd: CORRECTION: " + subject
        title = importer.newsletter_title(subject)
        date = "2026-11-01"
        self.assertEqual(importer.newsletter_title(correction_subject), title)
        self.assertTrue(importer.is_correction(correction_subject))
        self.assertTrue(importer.is_correction("correction: " + subject))
        filename, destination = importer.unique_destination(date, title, "<original@church>")
        original = self.message_with_subject(subject, message_id="<original@church>")
        importer.save_newsletter(original, "<original@church>", destination)
        kept = importer.MEDIA / "kept-from-another-issue.png"
        kept.write_bytes(b"keep")
        corrected = self.message_with_subject(
            correction_subject,
            sent="Wed, 18 Nov 2026 15:00:00 +0000",
            message_id="<correction@church>",
        )
        corrected.set_content(
            "<p>Corrected announcement</p><script>alert(1)</script>"
            '<img src="https://example.com/photo.jpg" alt="Corrected photo">',
            subtype="html",
        )
        self.assertEqual(
            importer.import_plan(correction_subject, "<correction@church>", set(), destination),
            "correct",
        )
        importer.save_newsletter(corrected, "<correction@church>", destination)
        metadata = importer.read_metadata(destination)
        text = destination.read_text(encoding="utf-8")
        self.assertEqual(metadata["date"], date)
        self.assertEqual(metadata["title"], title)
        self.assertEqual(destination.name, filename)
        self.assertIn("Corrected announcement", text)
        self.assertNotIn("Hello from the church", text)
        self.assertNotIn("<script>", text.lower())
        self.assertIn("https://example.com/photo.jpg", text)
        self.assertIn("<correction@church>", metadata["message_ids"])
        self.assertIn("<original@church>", metadata["message_ids"])
        self.assertTrue(kept.exists())
        known = importer.existing_message_ids()
        self.assertEqual(
            importer.import_plan(correction_subject, "<correction@church>", known, destination),
            "skip",
        )

    def test_ordinary_duplicate_is_not_a_correction(self):
        subject = "News -- November 1, 2026"
        filename, destination = importer.unique_destination(
            "2026-11-01", importer.newsletter_title(subject), "<original@church>"
        )
        destination.write_text('---\ntitle: "News"\ndate: "2026-11-01"\n---\n', encoding="utf-8")
        self.assertEqual(
            importer.import_plan("Fwd: " + subject, "<forward@church>", set(), destination),
            "skip",
        )
        self.assertTrue(filename.startswith("2026-11-01-"))

    def test_correction_without_a_matching_newsletter_is_rejected(self):
        subject = "CORRECTION: News -- November 1, 2026"
        _filename, destination = importer.unique_destination(
            "2026-11-01", importer.newsletter_title(subject), "<missing@church>"
        )
        self.assertFalse(destination.exists())
        self.assertEqual(
            importer.import_plan(subject, "<missing@church>", set(), destination),
            "reject",
        )
        self.assertFalse(destination.exists())

    def test_unauthorized_correction_is_rejected(self):
        message, _raw = self.message(
            "stranger@example.com",
            "mx.purelymail.com; dmarc=pass header.from=example.com",
        )
        message.replace_header(
            "Subject",
            "CORRECTION: News -- November 1, 2026",
        )
        allowed, sender, reason = importer.sender_check(message)
        self.assertFalse(allowed)
        self.assertEqual(sender, "stranger@example.com")
        self.assertEqual(reason, "unauthorized sender")

    def test_authorized_deletion_removes_the_matching_newsletter(self):
        subject = (
            "New-Jerusalem-Church-of-God NEWS -- Sunday, NOVEMBER 1, 2026 "
            "-- https://njcogchurch.org/"
        )
        delete_subject = "DELETE: " + subject
        title = importer.newsletter_title(subject)
        date = "2026-11-01"
        self.assertEqual(importer.newsletter_title(delete_subject), title)
        self.assertTrue(importer.is_delete(delete_subject))
        self.assertTrue(importer.is_delete("delete: " + subject))
        self.assertFalse(importer.is_correction(delete_subject))
        filename, destination = importer.unique_destination(date, title, "<original@church>")
        original = self.message_with_subject(subject, message_id="<original@church>")
        importer.save_newsletter(original, "<original@church>", destination)
        kept = importer.MEDIA / "kept-from-another-issue.png"
        kept.write_bytes(b"keep")
        self.assertEqual(
            importer.import_plan(delete_subject, "<delete@church>", set(), destination),
            "delete",
        )
        importer.delete_newsletter(destination, "<delete@church>")
        self.assertFalse(destination.exists())
        self.assertTrue(kept.exists())
        self.assertIn("<delete@church>", importer.load_deleted_message_ids())
        self.assertIn("<delete@church>", importer.existing_message_ids())
        importer.rebuild_index()
        issues = importer.json.loads(importer.INDEX_FILE.read_text(encoding="utf-8"))
        self.assertEqual(issues, [])
        self.assertEqual(
            importer.import_plan(delete_subject, "<delete@church>", importer.existing_message_ids(), destination),
            "skip",
        )
        self.assertTrue(
            importer.should_mark_seen(
                filename,
                "<delete@church>",
                set(),
                {"<delete@church>"},
            )
        )
        self.assertFalse(
            importer.should_mark_seen(
                filename,
                "<delete@church>",
                set(),
                set(),
            )
        )

    def test_unauthorized_deletion_is_rejected(self):
        message, _raw = self.message(
            "stranger@example.com",
            "mx.purelymail.com; dmarc=pass header.from=example.com",
        )
        message.replace_header(
            "Subject",
            "DELETE: News -- November 1, 2026",
        )
        allowed, sender, reason = importer.sender_check(message)
        self.assertFalse(allowed)
        self.assertEqual(sender, "stranger@example.com")
        self.assertEqual(reason, "unauthorized sender")
        self.assertTrue(importer.is_delete(str(message.get("Subject") or "")))

    def test_deletion_without_a_matching_newsletter_is_rejected(self):
        subject = "DELETE: News -- November 1, 2026"
        _filename, destination = importer.unique_destination(
            "2026-11-01", importer.newsletter_title(subject), "<missing@church>"
        )
        self.assertFalse(destination.exists())
        self.assertEqual(
            importer.import_plan(subject, "<missing@church>", set(), destination),
            "reject",
        )
        self.assertFalse(destination.exists())
        self.assertEqual(importer.load_deleted_message_ids(), [])

    def test_ambiguous_deletion_is_rejected(self):
        first = importer.NEWSLETTERS / "2026-11-01-news.md"
        second = importer.NEWSLETTERS / "2026-11-01-news-copy.md"
        first.write_text(
            '---\ntitle: "News"\ndate: "2026-11-01"\nbody: "<p>First</p>"\n---\n',
            encoding="utf-8",
        )
        second.write_text(
            '---\ntitle: "News"\ndate: "2026-11-01"\nbody: "<p>Second</p>"\n---\n',
            encoding="utf-8",
        )
        matches = importer.matching_newsletters("2026-11-01", "News")
        self.assertEqual(len(matches), 2)
        subject = "DELETE: News -- November 1, 2026"
        self.assertEqual(
            importer.import_plan(
                subject, "<ambiguous@church>", set(), first, match_count=len(matches)
            ),
            "reject",
        )
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())

    def test_duplicate_deletion_request_is_idempotent(self):
        subject = "News -- November 1, 2026"
        delete_subject = "DELETE: " + subject
        title = importer.newsletter_title(subject)
        filename, destination = importer.unique_destination(
            "2026-11-01", title, "<original@church>"
        )
        destination.write_text(
            '---\ntitle: "News"\ndate: "2026-11-01"\nbody: "<p>Keep me once</p>"\n---\n',
            encoding="utf-8",
        )
        other = importer.NEWSLETTERS / "2026-10-04-other-news.md"
        other.write_text(
            '---\ntitle: "Other News"\ndate: "2026-10-04"\nbody: "<p>Stay</p>"\n---\n',
            encoding="utf-8",
        )
        self.assertEqual(
            importer.import_plan(delete_subject, "<delete-once@church>", set(), destination),
            "delete",
        )
        importer.delete_newsletter(destination, "<delete-once@church>")
        known = importer.existing_message_ids()
        self.assertEqual(
            importer.import_plan(delete_subject, "<delete-once@church>", known, destination),
            "skip",
        )
        self.assertFalse(destination.exists())
        self.assertTrue(other.exists())
        self.assertEqual(
            importer.import_plan(
                "DELETE: Other News -- October 4, 2026",
                "<delete-once@church>",
                known,
                other,
            ),
            "skip",
        )
        self.assertTrue(other.exists())
        self.assertEqual(filename, destination.name)

    def test_forwarded_deletion_request_is_recognized(self):
        subject = "News -- November 1, 2026"
        delete_subject = "Fwd: DELETE: " + subject
        title = importer.newsletter_title(subject)
        self.assertTrue(importer.is_delete(delete_subject))
        self.assertEqual(importer.newsletter_title(delete_subject), title)
        self.assertEqual(
            importer.publication_date_from_subject(delete_subject),
            "2026-11-01",
        )
        _filename, destination = importer.unique_destination(
            "2026-11-01", title, "<original@church>"
        )
        destination.write_text(
            '---\ntitle: "News"\ndate: "2026-11-01"\nbody: "<p>Body</p>"\n---\n',
            encoding="utf-8",
        )
        self.assertEqual(
            importer.import_plan(delete_subject, "<fwd-delete@church>", set(), destination),
            "delete",
        )

    def test_deletion_without_a_subject_date_is_rejected(self):
        self.assertIsNone(
            importer.publication_date_from_subject("DELETE: News without a date")
        )
        self.assertIsNone(
            importer.publication_date_from_subject("DELETE: News -- February 31, 2026")
        )
        message = self.message_with_subject(
            "DELETE: News without a date",
            sent="Sat, 14 Nov 2026 15:00:00 +0000",
            message_id="<no-date-delete@church>",
        )
        self.assertEqual(importer.get_issue_date(message), "2026-11-14")
        self.assertIsNone(
            importer.publication_date_from_subject(str(message.get("Subject") or ""))
        )

    def test_deletion_allows_an_empty_email_body(self):
        subject = "DELETE: News -- November 1, 2026"
        title = importer.newsletter_title(subject)
        _filename, destination = importer.unique_destination(
            "2026-11-01", title, "<original@church>"
        )
        destination.write_text(
            '---\ntitle: "News"\ndate: "2026-11-01"\nbody: "<p>Body</p>"\n---\n',
            encoding="utf-8",
        )
        raw = (
            "From: moledaughtry@aol.com\r\n"
            f"Subject: {subject}\r\n"
            "Date: Sat, 14 Nov 2026 15:00:00 +0000\r\n"
            "Message-ID: <empty-delete@church>\r\n"
            "Authentication-Results: purelymail.com; dmarc=pass header.from=aol.com\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n"
            "\r\n"
        ).encode()
        message = email.message_from_bytes(raw, policy=policy.default)
        self.assertTrue(importer.is_delete(str(message.get("Subject") or "")))
        allowed, _, reason = importer.sender_check(message)
        self.assertTrue(allowed, reason)
        self.assertEqual(
            importer.import_plan(subject, "<empty-delete@church>", set(), destination),
            "delete",
        )
        importer.delete_newsletter(destination, "<empty-delete@church>")
        self.assertFalse(destination.exists())

    def test_deleting_the_latest_newsletter_updates_the_homepage(self):
        newer = (
            "<div>SERMON</div><div>Psalm 23:1 \"The Lord is my shepherd; I shall not want.\"</div>"
            "<div>HYMNS</div><div>Blessed Assurance</div>"
        )
        older = (
            "<div>SERMON</div><div>John 1:1 \"In the beginning was the Word, and the Word was with God.\"</div>"
            "<div>HYMNS</div><div>Old Song</div>"
        )
        latest = self.write_issue("2026-11-29-newer-news.md", "2026-11-29", newer)
        self.write_issue("2026-10-04-older-news.md", "2026-10-04", older)
        before = self.preview()
        self.assertEqual(before["publication_date"], "2026-11-29")
        self.assertEqual(before["scripture"]["reference"], "Psalm 23:1")
        self.assertEqual(before["songs"], ["Blessed Assurance"])
        importer.delete_newsletter(latest, "<delete-latest@church>")
        after = self.preview()
        self.assertEqual(after["publication_date"], "2026-10-04")
        self.assertEqual(after["newsletter_file"], "2026-10-04-older-news.md")
        self.assertEqual(after["scripture"]["reference"], "John 1:1")
        self.assertEqual(after["songs"], ["Old Song"])
        self.assertFalse(latest.exists())

    def test_deleting_an_older_newsletter_does_not_change_the_homepage(self):
        newer = (
            "<div>SERMON</div><div>Psalm 23:1 \"The Lord is my shepherd; I shall not want.\"</div>"
            "<div>HYMNS</div><div>Blessed Assurance</div>"
        )
        older = (
            "<div>SERMON</div><div>John 1:1 \"In the beginning was the Word, and the Word was with God.\"</div>"
            "<div>HYMNS</div><div>Old Song</div>"
        )
        self.write_issue("2026-11-29-newer-news.md", "2026-11-29", newer)
        older_path = self.write_issue("2026-10-04-older-news.md", "2026-10-04", older)
        before = self.preview()
        importer.delete_newsletter(older_path, "<delete-older@church>")
        after = self.preview()
        self.assertEqual(after, before)
        self.assertFalse(older_path.exists())
        issues = importer.json.loads(importer.INDEX_FILE.read_text(encoding="utf-8"))
        self.assertEqual([issue["filename"] for issue in issues], ["2026-11-29-newer-news.md"])

    def test_deleting_the_final_newsletter_hides_the_homepage_preview(self):
        only = self.write_issue(
            "2026-11-29-only-news.md",
            "2026-11-29",
            "<div>SERMON</div><div>Psalm 23:1 \"The Lord is my shepherd; I shall not want.\"</div>"
            "<div>HYMNS</div><div>Blessed Assurance</div>",
        )
        before = self.preview()
        self.assertEqual(before["publication_date"], "2026-11-29")
        importer.delete_newsletter(only, "<delete-final@church>")
        after = self.preview()
        self.assertEqual(after, {
            "publication_date": None,
            "newsletter_file": None,
            "scripture": None,
            "songs": [],
        })
        self.assertFalse(only.exists())
        issues = importer.json.loads(importer.INDEX_FILE.read_text(encoding="utf-8"))
        self.assertEqual(issues, [])

    def test_publication_date_sorts_ahead_of_a_later_sent_newsletter(self):
        older = importer.NEWSLETTERS / "2026-11-01-november-news.md"
        newer = importer.NEWSLETTERS / "2026-12-06-december-news.md"
        older.write_text('---\ntitle: "November News"\ndate: "2026-11-01"\n---\n', encoding="utf-8")
        newer.write_text('---\ntitle: "December News"\ndate: "2026-12-06"\n---\n', encoding="utf-8")
        importer.rebuild_index()
        issues = importer.json.loads(importer.INDEX_FILE.read_text(encoding="utf-8"))
        self.assertEqual(issues[0]["date"], "2026-12-06")
        self.assertEqual(issues[1]["date"], "2026-11-01")
        self.assertEqual(issues[1]["date"][:7], "2026-11")

    def test_index_lists_newest_issue_first(self):
        older = importer.NEWSLETTERS / "2025-12-14-older.md"
        newer = importer.NEWSLETTERS / "2025-12-21-newer.md"
        older.write_text('---\ntitle: "Older"\ndate: "2025-12-14"\n---\n', encoding="utf-8")
        newer.write_text('---\ntitle: "Newer"\ndate: "2025-12-21"\n---\n', encoding="utf-8")
        importer.rebuild_index()
        issues = importer.json.loads(importer.INDEX_FILE.read_text(encoding="utf-8"))
        self.assertEqual([issue["filename"] for issue in issues], [newer.name, older.name])

    def test_rebuild_index_lists_newsletter_issues_in_sitemap(self):
        older = importer.NEWSLETTERS / "2025-12-14-older.md"
        newer = importer.NEWSLETTERS / "2025-12-21-newer.md"
        older.write_text('---\ntitle: "Older"\ndate: "2025-12-14"\n---\n', encoding="utf-8")
        newer.write_text('---\ntitle: "Newer"\ndate: "2025-12-21"\n---\n', encoding="utf-8")
        importer.rebuild_index()
        sitemap = importer.SITEMAP_FILE.read_text(encoding="utf-8")
        self.assertIn("<loc>https://njcogchurch.org/</loc>", sitemap)
        self.assertIn("<loc>https://njcogchurch.org/newsletter.html</loc>", sitemap)
        self.assertIn(
            f"<loc>https://njcogchurch.org/newsletter.html?issue={newer.name}</loc>",
            sitemap,
        )
        self.assertIn(
            f"<loc>https://njcogchurch.org/newsletter.html?issue={older.name}</loc>",
            sitemap,
        )
        self.assertIn("<loc>https://njcogchurch.org/privacy.html</loc>", sitemap)
        self.assertIn("<loc>https://njcogchurch.org/terms.html</loc>", sitemap)
        self.assertLess(
            sitemap.index(f"issue={newer.name}"),
            sitemap.index(f"issue={older.name}"),
        )

    def write_issue(self, filename, date, body):
        path = importer.NEWSLETTERS / filename
        path.write_text(
            "---\n"
            f"title: {importer.json.dumps(filename)}\n"
            f"date: {importer.json.dumps(date)}\n"
            f"body: {importer.json.dumps(body)}\n"
            "---\n",
            encoding="utf-8",
        )
        return path

    def preview(self):
        importer.rebuild_index()
        return importer.json.loads(importer.LATEST_MESSAGE_FILE.read_text(encoding="utf-8"))

    def test_existing_newsletters_extract_scripture_and_songs(self):
        november = (importer.ROOT / "newsletters" / "2026-11-01-new-jerusalem-church-of-god-news.md").read_text(encoding="utf-8")
        december = (importer.ROOT / "newsletters" / "2025-12-14-new-jerusalem-city-church-of-god-news.md").read_text(encoding="utf-8")
        november_body = importer.json.loads(november.split("body: ", 1)[1].split("\n---", 1)[0])
        december_body = importer.json.loads(december.split("body: ", 1)[1].split("\n---", 1)[0])
        scripture, songs = importer.extract_homepage_preview(november_body)
        self.assertEqual(scripture["reference"], "Psalm 46:1")
        self.assertIn("God is our refuge and strength", scripture["text"])
        self.assertIn("very present help in times of trouble", scripture["text"])
        self.assertFalse(scripture["is_excerpt"])
        self.assertEqual(songs, [
            "Peace Be Still - Nikki Giovanni",
            "You Are Coming Through This - Tasha Cobb",
        ])
        self.assertNotIn("moledaughtry@aol.com", scripture["text"])
        self.assertNotIn("Charlie Wilson", " ".join(songs))
        self.assertNotIn("Deacon Christine", " ".join(songs))
        scripture, songs = importer.extract_homepage_preview(december_body)
        self.assertEqual(scripture["reference"], "Psalm 46:10–11")
        self.assertIn("Be still, and know that I am God", scripture["text"])
        self.assertIn("amongst the heathen", scripture["text"])
        self.assertFalse(scripture["is_excerpt"])
        self.assertEqual(songs, [])
        self.assertNotIn("Aunt Audrey", scripture["text"])

    def test_all_saved_newsletters_keep_real_scripture_and_song_lines(self):
        expected = {
            "2025-12-14-new-jerusalem-city-church-of-god-news.md": (
                "Psalm 46:10–11", False, "Be still, and know that I am God.", []
            ),
            "2026-08-02-new-jerusalem-church-of-god-news.md": (
                "Revelation 19:11-16", True, "Now I saw heaven opened",
                [
                    "GOD IS - Tee Sharee",
                    "RIDE ON KING JESUS - Rev. Ernest Davis Jr. and the Chester/Wilmington Mass Choir",
                ],
            ),
            "2026-10-18-new-jerusalem-church-of-god-news.md": (
                "Psalm 102: 13", False, "Thou shalt arise and have mercy upon Zion",
                [
                    "It’s Your Time - Luther Vandross Tribute and Tri City Singers",
                    "It's Your Time - Vanessa Bell and Donald Lawrence and Tri City Singers",
                ],
            ),
            "2026-11-01-new-jerusalem-church-of-god-news.md": (
                "Psalm 46:1", False, "God is our refuge and strength",
                ["Peace Be Still - Nikki Giovanni", "You Are Coming Through This - Tasha Cobb"],
            ),
            "2026-11-15-new-jerusalem-church-of-god-news.md": (
                "Luke 18:7", False, "And shall not God avenge his own elect",
                [
                    "FREEDOM - Black Panther's Soundtrack",
                    "I SHALL WEAR A CROWN - Zacardi Cortez George Floyd's Homegoing Service",
                ],
            ),
            "2026-11-22-new-jerusalem-church-of-god-news.md": (
                "Jeremiah 6:10-18", True, "To whom can I speak and give warning?",
                [
                    "JUST STAND- DONNIE MCCLURKIN",
                    "NO WEAPON FORMED AGAINST ME SHALL PROSPER - FRED HAMMOND",
                ],
            ),
            "2026-11-29-new-jerusalem-church-of-god-news.md": (
                "1 Peter 2:9", False, "But you are a chosen people",
                [
                    "GO TELL IT ON THE MOUNTAIN - Kirk Franklin",
                    "STIR UP THE GIFT - Colorado Mass Choir",
                ],
            ),
        }
        saved = {path.name for path in (importer.ROOT / "newsletters").glob("*.md")}
        missing = sorted(set(expected) - saved)
        self.assertEqual(missing, [])
        for filename, (reference, excerpt, opening, songs) in expected.items():
            body = importer.read_issue_body(importer.ROOT / "newsletters" / filename)
            scripture, found = importer.extract_homepage_preview(body)
            self.assertEqual(scripture["reference"], reference, filename)
            self.assertEqual(scripture["is_excerpt"], excerpt, filename)
            self.assertIn(opening, scripture["text"], filename)
            self.assertNotIn("[", scripture["text"], filename)
            self.assertFalse(scripture["text"].startswith("."), filename)
            self.assertEqual(found, songs, filename)
            self.assertNotIn("Deacon Christine", " ".join(found), filename)

    def test_homepage_preview_follows_publication_date_not_import_order(self):
        newer = (
            "<div>SERMON</div><div>Psalm 23:1 \"The Lord is my shepherd; I shall not want.\"</div>"
            "<div>HYMNS</div><div>Blessed Assurance</div><div>Blessed Assurance</div>"
            "<img alt=\"song clip\">"
            "<div>Amazing Grace</div><img alt=\"Prayer for Deacon Christine\">"
            "<div>PRAYERS FOR THE PEOPLE</div><div>Singer Charlie Wilson</div>"
        )
        older = (
            "<div>SERMON</div><div>John 1:1 \"In the beginning was the Word, and the Word was with God.\"</div>"
            "<div>HYMNS</div><div>Old Song</div>"
        )
        self.write_issue("2026-11-29-newer-news.md", "2026-11-29", newer)
        self.write_issue("2026-10-04-older-news.md", "2026-10-04", older)
        self.write_issue("2026-09-06-historical-news.md", "2026-09-06", older)
        first = self.preview()
        self.assertEqual(first["publication_date"], "2026-11-29")
        self.assertEqual(first["newsletter_file"], "2026-11-29-newer-news.md")
        self.assertEqual(first["scripture"]["reference"], "Psalm 23:1")
        self.assertEqual(first["songs"], ["Blessed Assurance", "Amazing Grace"])
        self.assertNotIn("Charlie Wilson", first["songs"])
        self.assertNotIn("Deacon Christine", first["songs"])
        again = self.preview()
        self.assertEqual(again, first)
        self.assertFalse(importer.write_latest_message(
            importer.json.loads(importer.INDEX_FILE.read_text(encoding="utf-8"))
        ))

    def test_correcting_an_older_newsletter_does_not_change_the_homepage(self):
        self.write_issue(
            "2026-11-29-newer-news.md", "2026-11-29",
            "<div>SERMON</div><div>Psalm 23:1 \"The Lord is my shepherd; I shall not want.\"</div>",
        )
        self.write_issue(
            "2026-10-04-older-news.md", "2026-10-04",
            "<div>SERMON</div><div>John 1:1 \"In the beginning was the Word, and the Word was with God.\"</div>",
        )
        before = self.preview()
        self.write_issue(
            "2026-10-04-older-news.md", "2026-10-04",
            "<div>SERMON</div><div>John 3:16 \"For God so loved the world, that he gave his only Son.\"</div>"
            "<div>HYMNS</div><div>Corrected Older Song</div>",
        )
        after = self.preview()
        self.assertEqual(after, before)
        self.write_issue(
            "2026-11-29-newer-news.md", "2026-11-29",
            "<div>SERMON</div><div>Psalm 27:1 \"The Lord is my light and my salvation; whom shall I fear?\"</div>"
            "<div>HYMNS</div><div>Corrected Latest Song</div>",
        )
        corrected = self.preview()
        self.assertEqual(corrected["scripture"]["reference"], "Psalm 27:1")
        self.assertEqual(corrected["songs"], ["Corrected Latest Song"])
        self.assertEqual(corrected["publication_date"], "2026-11-29")

    def test_missing_scripture_or_songs_are_omitted(self):
        self.write_issue(
            "2026-11-29-songs-only.md", "2026-11-29",
            "<div>HYMNS</div><div>https://youtu.be/example</div><div>Only a Song</div>"
            "<img alt=\"clip.png\"><div>PRAYERS FOR THE PEOPLE</div><div>Aunt Audrey Johnson</div>",
        )
        songs_only = self.preview()
        self.assertIsNone(songs_only["scripture"])
        self.assertEqual(songs_only["songs"], ["Only a Song"])
        self.write_issue(
            "2026-12-06-scripture-only.md", "2026-12-06",
            "<div>SERMON</div><div>John 3:16</div>"
            "<div>Psalm 46:1 \"God is our refuge and strength, a very present help in trouble.\" NIV</div>"
            "<div>See also Romans 8:28 in the notes.</div>",
        )
        scripture_only = self.preview()
        self.assertEqual(scripture_only["scripture"]["reference"], "Psalm 46:1")
        self.assertEqual(scripture_only["scripture"]["translation"], "NIV")
        self.assertNotIn("Romans", scripture_only["scripture"]["text"])
        self.assertEqual(scripture_only["songs"], [])

    def test_long_scripture_is_marked_as_an_excerpt(self):
        words = " ".join(f"word{number}" for number in range(1, 81))
        self.write_issue(
            "2026-11-29-long-news.md", "2026-11-29",
            f"<div>SERMON</div><div>Isaiah 40:31 \"{words}\"</div>"
            "<div>HYMNS</div>"
            "<div>One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen</div>",
        )
        preview = self.preview()
        self.assertTrue(preview["scripture"]["is_excerpt"])
        self.assertTrue(preview["scripture"]["text"].endswith("…"))
        self.assertEqual(len(preview["scripture"]["text"].replace("…", "").split()), 50)
        self.assertEqual(len(preview["songs"]), 1)
        self.assertGreater(len(preview["songs"][0].split()), 10)

    def test_empty_archive_writes_empty_homepage_metadata(self):
        preview = self.preview()
        self.assertEqual(preview, {
            "publication_date": None,
            "newsletter_file": None,
            "scripture": None,
            "songs": [],
        })

    def test_homepage_keeps_glens_message_and_zoom_link(self):
        page = (importer.ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn(
            "COME AND DRINK OF THE LIVING WATER AT<br>NEW JERUSALEM CITY OF GOD<br>"
            "CHURCH WITHOUT WALLS<br>AND NEVER THIRST AGAIN!",
            page,
        )
        self.assertIn(
            "MAY THE PEACE OF GOD FOREVER BE WITH YOU AND LIGHT YOUR PATH ON THIS JOURNEY!",
            page,
        )
        self.assertIn("Sundays 11:00 AM EST", page)
        self.assertIn('href="https://us02web.zoom.us/j/89889438665"', page)
        self.assertIn("YOUR SUPPORT OF THIS MINISTRY IS DEEPLY APPRECIATED TO ENABLE", page)
        self.assertIn("https://www.paypal.com/ncp/payment/WZ8CTREUWNFB6", page)
        self.assertNotIn("photo-1506059612708-99d6c258160e", page)
        self.assertNotIn('data-lucide="play"', page)
        self.assertIn("WELCOME TO YOUR NEW SPIRITUAL HOME!", page)


if __name__ == "__main__":
    unittest.main()
