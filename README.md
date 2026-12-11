# New Jerusalem City of God — Church Without Walls

The public website for New Jerusalem City of God is [https://njcogchurch.org](https://njcogchurch.org). Weekly newsletters are published by email. A secretary does not log in to a content system or open GitHub.

**Send an email. Your website updates automatically.**

Authored by Lyndon John Bethel. The site is a static GitHub Pages project. This repository is the content store, the publishing history, and the automation that keeps the site current.

## Contents

- [Project overview](#project-overview)
- [Architecture](#architecture)
- [Features](#features)
- [GitHub Actions workflows](#github-actions-workflows)
- [Security](#security)
- [Operating costs](#operating-costs)
- [Installation and configuration](#installation-and-configuration)
- [Testing](#testing)
- [Limitations](#limitations)
- [Potential applications](#potential-applications)
- [Local preview and site notes](#local-preview-and-site-notes)

## Project overview

The secretary writes the weekly newsletter in a normal email program and sends it to the church publishing mailbox. Nothing else is required for that issue to reach the website.

About once an hour, GitHub Actions signs in to that mailbox over IMAP, reads unread messages, and checks that the sender is allowed. Accepted messages become Markdown files under `newsletters/` and image files under `media/`. The same run rebuilds the archive index and the homepage preview. It commits those files and asks the publishing workflow to deploy the site.

Readers then see the new issue in the newsletter archive and, when the newsletter contains a recognizable scripture or worship section, on the homepage. Older issues stay addressable. A correction email replaces an existing issue without changing its public address. A deletion email removes an issue from the archive while leaving it recoverable from Git history. Every accepted change remains in Git history.

The rest of the site — the welcome message, service time, Zoom link, donation link, contact form, privacy page, and terms page — is ordinary static HTML edited in this repository. The mailbox does not change those pages except for the Latest Message preview, which is filled from the newest newsletter.

## Architecture

```mermaid
flowchart TD
  secretary[Secretary sends a newsletter email]
  mailbox[Publishing mailbox]
  schedule[Import workflow<br/>hourly at minute 15 UTC]
  importer[scripts/import_newsletter.py]
  files[newsletters/ media/<br/>index.json latest-message.json]
  commit[Commit and push with GITHUB_TOKEN]
  dispatch[workflow_dispatch of pages.yml]
  pages[Publish website workflow]
  site[GitHub Pages<br/>njcogchurch.org]
  keepalive[Keep-alive workflow<br/>daily at 07:30 UTC]
  quiet{Last commit on main<br/>is 45 days old or older?}
  heartbeat[Commit .github/keep-alive.txt]
  unchanged[Exit without changing the repository]

  secretary --> mailbox
  schedule --> mailbox
  mailbox --> importer
  importer --> files
  files --> commit
  commit --> dispatch
  dispatch --> pages
  pages --> site
  keepalive --> quiet
  quiet -->|Yes| heartbeat
  quiet -->|No| unchanged
  heartbeat -.->|Does not deploy the website| unchanged
```

The import job uses `BODY.PEEK[]`, so reading a message does not by itself mark it read. A message is marked read only on a later run, after its file, newsletter message id, or recorded deletion message id was already present on `main` at the start of that run. A failed push therefore leaves the message unread and eligible to be tried again.

## Features

### Email-driven content management

An authorized person publishes by sending mail. The subject supplies the issue title and, when it contains a date, the publication date. The HTML body is what readers see. Forwarded mail from Outlook, Gmail, AOL, and Apple Mail is accepted: forwarding headers, client introductions, and client signatures such as "Sent from my iPhone" are removed. The pastor's signature and contact details that belong to the newsletter are kept.

### Automated hourly newsletter retrieval via IMAP

`.github/workflows/import-newsletter.yml` runs at minute 15 of every hour, UTC, and can also be started with **Run workflow**. It connects with IMAP over TLS on port 993 and searches the inbox for unread mail.

### Authorized sender verification

The `From` address must be on the allowlist in `scripts/import_newsletter.py`. The mailbox provider's own topmost `Authentication-Results` header must show SPF, DKIM, or DMARC passing for that same domain. A DMARC failure is rejected. A result for a different domain, a header added by the sender, and ARC results are ignored. Rejected mail stays unread.

### Newsletter date detection and organization

A date in the subject is the publication date. The importer accepts a month name with a day and year, a day before the month name, an optional weekday, and an ISO `YYYY-MM-DD` date. Impossible calendar dates are ignored. If the subject has no usable date, the message `Date` header is used. The file name is `{date}-{slug}.md`. The archive index is sorted by publication date, not by the time the email arrived. A forward sent on a later day refers to the same file.

### HTML sanitization and image processing

Newsletter HTML is parsed with an allowlist. Scripts, frames, embedded objects, forms, and external stylesheets are removed. Links may use `http`, `https`, or `mailto`, and they receive `rel="noopener noreferrer"`. CSS is reduced to a property allowlist, scoped under `.newsletter-content`, and rejected when a value contains `url(`, expressions, or other active content. Embedded images are stored by SHA-256 under `media/` when they are JPEG, PNG, GIF, or WebP and no larger than 20 MB. Remote images are kept only for `https` URLs. The newsletter is rendered inside its own container so its fonts, colors, tables, and alignment do not restyle the navigation, background, or footer. On a narrow screen, images shrink to the viewport.

### Duplicate detection, newsletter corrections, and deletions

An ordinary repeat of an issue that already exists is skipped. The same is true of a message id that was already recorded.

A correction is an authorized message whose subject starts with `CORRECTION:`, after any `Fwd:` or `Re:` prefix. The prefix is not part of the title. The matching issue is identified by publication date and normalized title. Its body and image references are replaced. The original date, file name, and `newsletter.html?issue=` address stay the same. The previous body remains available in Git history. Images are not deleted, because another issue may use the same file. A correction that does not match an existing issue is not published, and that message stays unread. A correction that was already applied is not applied again.

A deletion is an authorized message whose subject starts with `DELETE:`, after any `Fwd:` or `Re:` prefix. The prefix is not part of the title. The matching issue is identified by publication date and normalized title. The subject must contain an explicit valid publication date; the email's sent date is never used as a fallback. Exactly one matching newsletter is required. If none match, or more than one match, nothing is deleted and the message stays unread. An empty body is allowed. The matching Markdown file is removed from `newsletters/`, then `index.json` and `latest-message.json` are rebuilt. Embedded images under `media/` are left in place, because another issue may still reference them. The deleted file remains recoverable from Git history. The deletion message id is recorded in `newsletters/deleted-message-ids.json` so the same request is not applied twice and can be marked read only after that record is on `main`.

Example:

```text
Subject: DELETE: New-Jerusalem-Church-of-God NEWS -- Sunday, NOVEMBER 1, 2026
```

To recover a deleted newsletter, restore the Markdown file from an earlier commit (for example with `git checkout <commit> -- newsletters/<filename>.md`), then rebuild the archive index locally with `python scripts/import_newsletter.py --rebuild-index`, or let the next successful import rebuild it.

### Searchable historical newsletter archive

`newsletter.html` loads `newsletters/index.json`. The newest issue opens first. Previous issues are grouped by year and month. Readers can search titles and dates. Choosing an older issue updates the page address. A safe file-name pattern is required before that address is used. **Return to Latest Newsletter** comes back to the current issue. One preserved December 2025 issue is rendered from its stored HTML when its historical file name is selected.

### Automatic homepage updates

Importing, correcting, or deleting an issue rebuilds `newsletters/latest-message.json` from the newest publication date. Importing or correcting an older issue does not replace a newer homepage preview. Deleting the newest issue promotes the next newest, including its scripture and worship songs. Deleting the last remaining issue writes empty homepage metadata so the dynamic preview stays hidden. If the generated JSON is unchanged, the file is left untouched. A failure while writing the preview does not discard newsletters that were already saved.

The homepage reads that file in the browser. Newsletter text is inserted with `textContent`. The link to the issue is built only when the file name matches the same safe pattern; otherwise the button opens the archive.

### Weekly scripture and worship song extraction

Scripture is taken from a section headed Sermon, Scripture, or Weekly Scripture. The first Bible reference in that section that has a quotation of at least a few words is used. Later references, including references in a prayer list, are not treated as the weekly scripture. A passage longer than 50 words is stored as a verbatim excerpt with an ellipsis and an excerpt flag. A translation is recorded only when the section names one, such as KJV or NIV.

Song titles are taken from a section headed Hymns, Songs, Songs of Worship, Worship Songs, or Music. Titles keep their original spelling and order. Exact duplicates are removed. At most three titles are shown. They are plain text: they are not links, and the site does not invent a recording or video. Prayer lines, images, and announcements are not used as song titles.

If scripture cannot be identified, the Weekly Scripture panel is omitted. If songs cannot be identified, Songs of Worship is omitted. The permanent welcome text and the Sunday Zoom link in `index.html` are not rewritten by this extraction.

### Responsive desktop and mobile presentation

The Latest Message area places scripture and songs side by side on a wide screen and stacks them on a small screen. The newsletter page isolates imported formatting from the site theme and lets wide images fit the screen. The static pages use Tailwind CSS from a CDN and Lucide icons.

### Git-based content version history

Each import that changes `newsletters/` or `media/` becomes a commit by `github-actions[bot]` with the message `Add newsletter issues from the mailbox`. Replacing a corrected issue updates that path. Deleting an issue removes that Markdown file in the same commit. The prior version remains in the commit history and can be restored from Git. People can also commit site edits directly to `main`.

### Automated website deployment

`.github/workflows/pages.yml` uploads the repository root and deploys it with GitHub Pages. `.nojekyll` disables Jekyll processing. The `CNAME` file sets the public host to `njcogchurch.org`.

### Repository inactivity protection through the 45-day keep-alive mechanism

GitHub may disable scheduled workflows in a public repository after 60 days without repository activity. `.github/workflows/keep-alive.yml` runs once a day. It reads the date of the latest commit on `main`. If that commit is less than 45 days old, the job exits and changes nothing. A recent newsletter commit is enough to keep it quiet. At 45 days or more, it writes the current UTC time to `.github/keep-alive.txt`, commits that file as `github-actions[bot]`, and pushes to `main` with `GITHUB_TOKEN`. The push is never forced. If `main` moved, the job rebases once and checks the age again. A newer commit cancels the heartbeat. A second push failure stops the job and leaves `main` unchanged.

This does not revive a workflow GitHub has already disabled. Someone would need to enable that workflow once from the Actions page. See [Limitations](#limitations) for what GitHub's documentation does and does not say about these commits.

## GitHub Actions workflows

All three workflows use the free `ubuntu-latest` runner and can be started manually with **Run workflow**.

| Workflow | File | Schedule (UTC) | Permissions | What it does |
| --- | --- | --- | --- | --- |
| Import newsletter | `.github/workflows/import-newsletter.yml` | `15 * * * *` | `contents: write`, `actions: write` | Reads the mailbox, writes newsletter files, commits them, and deploys when something changed |
| Publish website | `.github/workflows/pages.yml` | On every push to `main` by a person, and on manual dispatch | `contents: read`, `pages: write`, `id-token: write` | Uploads the repository and deploys GitHub Pages |
| Keep scheduled workflows active | `.github/workflows/keep-alive.yml` | `30 7 * * *` | `contents: write` | Commits a heartbeat only after 45 quiet days |

The import and keep-alive schedules use different minutes so they do not start together. Each workflow has its own concurrency group and does not cancel a run that is already in progress.

### Why the importer dispatches publishing

A push made with the workflow's `GITHUB_TOKEN` does not start other workflows that listen for `push`. GitHub also documents that those commits do not trigger a GitHub Pages build. The newsletter job therefore pushes with `GITHUB_TOKEN` and, only when that commit changed the tree, runs:

```bash
gh workflow run pages.yml --ref main
```

`workflow_dispatch` is one of the events that still creates a run when the caller uses `GITHUB_TOKEN`. The `actions: write` permission is what allows that dispatch. A direct push to `main` by a person still starts Publish website through its `push` trigger.

### Why a heartbeat does not deploy the site

The keep-alive job also pushes with `GITHUB_TOKEN`, so that push does not start Publish website and does not request a Pages build. The job never runs `gh workflow run`. Its only permission is `contents: write`, which is enough to push the heartbeat file and is not enough to dispatch another workflow. The heartbeat file is `.github/keep-alive.txt`. It is not part of the pages visitors read.

## Security

- **Authentication.** The mailbox connection uses IMAP over TLS. The password is the Actions secret `NEWSLETTER_IMAP_PASSWORD`. The importer does not print it. A rejected login is reported as "Purelymail rejected the mailbox login" without the provider's error text.
- **Authorization.** Publication requires both an allowlisted `From` address and an aligned SPF, DKIM, or DMARC pass from the mailbox provider's own authentication header. Unauthorized mail, rejected corrections, and rejected deletions stay unread, so they are not silently dropped from review, and they are not published or removed.
- **Sanitization.** Imported HTML is filtered before it is stored. Event handlers, scripts, frames, external stylesheets, and unsafe URLs are removed. The homepage does not use `innerHTML` for newsletter-derived text. Issue addresses must match the file-name pattern before a link is built.
- **Secrets.** The only repository secret this automation requires is the mailbox password. The host name and mailbox user are workflow environment values, not the password. Do not commit a password, a token, or a filled-in secret file.
- **What this README does not publish.** Authorized sender addresses live in the importer source. They are not repeated here. The publishing mailbox address is set in the import workflow.

The homepage preview includes the publication date, a scripture excerpt, song titles, and a link to the issue. It does not add prayer-list text or forwarding headers to the homepage.

## Operating costs

For a **public** repository, this design adds no website hosting bill and no automation bill:

- GitHub Pages hosting for a public repository is included with GitHub Free.
- GitHub-hosted Actions minutes for a public repository are included. The import job runs hourly. The keep-alive job runs daily and, on a quiet repository, only fetches history and prints the commit age. A heartbeat commit is at most one extra commit every 45 days.
- There is no separate application server, database, or paid CMS account.

These costs are separate from hosting and are paid to their own providers:

- **Domain registration and DNS** for `njcogchurch.org`.
- **The email mailbox** that receives the newsletters. This repository uses Purelymail. The hosting automation does not include that subscription.

GitHub Pages still has product limits. A published site may not be larger than 1 GB. There is a soft bandwidth limit of 100 GB per month. A deployment that runs longer than 10 minutes times out. The documented soft limit of 10 builds per hour does not apply to a site published by a custom Actions workflow, which is how this repository publishes. GitHub Pages is not a service for payment-card handling or for a site whose purpose is online commerce. The donation button on this site links to PayPal; card details are not collected here.

If the repository were made private, Actions minutes and Pages availability would follow the paid GitHub plan. The zero-automation-cost description above applies to the public repository.

## Installation and configuration

These steps adapt the same pattern for another organization. They describe this repository's layout; they are not a hosted service.

1. Create a **public** GitHub repository and put the static site on `main`.
2. Under **Settings → Pages**, set the source to **GitHub Actions**. The Publish website workflow deploys the site. A branch source alone will not publish commits that the import job pushes with `GITHUB_TOKEN`.
3. Create a mailbox that supports IMAP over TLS. Put its password in a repository secret named `NEWSLETTER_IMAP_PASSWORD`. In `.github/workflows/import-newsletter.yml`, set the host and mailbox with placeholders of your own:

   ```yaml
   NEWSLETTER_IMAP_HOST: imap.example.com
   NEWSLETTER_IMAP_USER: newsletter@example.org
   NEWSLETTER_IMAP_PASSWORD: ${{ secrets.NEWSLETTER_IMAP_PASSWORD }}
   ```

4. Edit `AUTHORIZED_SENDERS` in `scripts/import_newsletter.py` so only the people who may publish are accepted. Leave the authentication checks in place.
5. Point the domain's DNS at GitHub Pages and put the hostname in `CNAME`. Enable HTTPS in the Pages settings.
6. Confirm the three workflow files are on `main`. Use **Run workflow** on Import newsletter to process the current unread mail, and on Publish website to deploy. Keep scheduled workflows active can be run the same way; on a repository with a recent commit it will exit without writing a file.
7. If branch protection blocks `github-actions[bot]` from pushing to `main`, allow that push. The import job and the keep-alive job use the built-in `GITHUB_TOKEN`. No personal access token is required.

Python 3.12 is installed in the import job. The keep-alive job uses `python3` on the runner and the standard library only. Local checks use the standard library as well.

## Testing

Regression tests live beside the importer and do not connect to the mailbox.

```bash
python -m unittest scripts.test_import_newsletter scripts.test_keep_alive
```

The current suite contains **56 tests**: 46 in `scripts/test_import_newsletter.py` and 10 in `scripts/test_keep_alive.py`.

The importer tests cover sender acceptance and rejection, DMARC failure, missing or forged authentication headers, read-state handling, HTML sanitization, preserved formatting for direct and forwarded mail, publication dates, duplicates, forwards, corrections, deletions (authorized, unauthorized, missing, ambiguous, duplicate, forwarded, missing date, empty body, latest, older, and final issue), archive order, scripture and song extraction, and homepage preview behavior including an empty archive.

The keep-alive tests cover the inactivity thresholds at 0, 44, 45, 46, and 60 days, a boundary one second under 45 days, a recent newsletter commit, a quiet repository, a commit that arrives while a push is in progress, a rejected push, refusal of a force-push, and the workflow file's permissions.

A full run on the current archive collects all 56 tests, and all 56 pass. `test_all_saved_newsletters_keep_real_scripture_and_song_lines` checks scripture and worship songs for seven known issues. Newsletters added by later imports do not fail that test, and a missing known issue still does.

## Limitations

- **Scheduled runs can start late.** GitHub's `schedule` event is best-effort. During busy periods a job can start after its cron minute. The import schedule requests minute 15 of each hour. The keep-alive schedule requests 07:30 UTC. Neither is a promise that work begins at that exact second.
- **The 60-day inactivity rule is only partly specified.** GitHub's documentation says that in a public repository, scheduled workflows are disabled when no repository activity has occurred for 60 days. It does not define "repository activity," and it does not say that a commit pushed with `GITHUB_TOKEN` resets that timer. This repository records a heartbeat before that window, but that behavior is not an official guarantee. A workflow that GitHub has already disabled will not run again until someone enables it.
- **Pages and Actions limits still apply.** See [Operating costs](#operating-costs). A public Actions minute allowance is not a promise about schedule punctuality or about bandwidth above GitHub's soft limits.
- **Extraction is conservative.** Scripture and songs appear on the homepage only when a recognized section heading identifies them. The importer does not call a Bible service and does not invent a missing passage or title.
- **Only unread mail is considered.** Mail that is already marked read is outside the import search.
- **The static pages are not edited by email.** Service time, the Zoom link, donations, and the welcome text change only when those HTML files change in Git.

## Potential applications

The useful idea is small on purpose. A person who already knows how to send email can update a public page, and Git keeps the history.

The same shape — an allowlisted sender, an IMAP mailbox, a sanitizing importer, a commit on `main`, and a Pages deploy — can publish:

- church or parish newsletters and weekly readings
- nonprofit announcements and volunteer notes
- homeowners association notices
- club minutes and event bulletins
- community bulletins for a neighborhood or civic group
- a simple news page for a small business whose site is otherwise static

Each organization would choose its own allowlist, mailbox, and section headings. GitHub Pages is a poor fit for checkout, accounts, or card payments, so a business site built this way should keep transactions on a provider built for them and use the mailbox for announcements.

**Send an email. Your website updates automatically.**

## Local preview and site notes

Preview the static site from the repository root:

```bash
python -m http.server 8000
```

Then open `http://127.0.0.1:8000`.

Sunday worship on the current homepage is at 11:00 AM EST via Zoom: [https://us02web.zoom.us/j/89889438665](https://us02web.zoom.us/j/89889438665). Donations use the PayPal link labeled **DONATE HERE** on the site. Domain ownership for Google Search Console was verified with a DNS TXT record.

The pages are HTML, Tailwind CSS from a CDN, Lucide icons, and a small amount of JavaScript. Newsletter issues live in `newsletters/`. Images extracted from those messages live in `media/`.

```
churchoflivingwaters/
├── index.html
├── newsletter.html
├── newsletters/
├── media/
├── scripts/import_newsletter.py
├── scripts/keep_alive.py
├── .github/workflows/
├── CNAME
├── .nojekyll
└── README.md
```

This project is licensed under the MIT License. See `LICENSE`.

---

*"YOU ARE THE TEMPLE OF THE MOST HIGH GOD AND GOD DWELLS IN YOU!" — 1 Corinthians 3:16*
