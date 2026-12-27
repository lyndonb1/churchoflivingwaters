# Contact & Prayer Worker

GitHub Pages continues serving the church site. Deploy the Worker from this branch before merging the homepage. Use a separate Cloudflare Workers project with the .contact-worker directory as its root. The Worker handles only the contact route. Keep the apex DNS record proxied through Cloudflare and confirm njcogchurch.org is active in the account. The hostname must serve the form at the apex.

1. Confirm the existing widget identified by TURNSTILE_SITE_KEY in wrangler.jsonc permits njcogchurch.org. The site key is public.
2. In Cloudflare Email Sending, onboard notify.njcogchurch.org and verify jesus@njcogchurch.org as a destination in the same account. Leave the root mailbox MX records alone. The sender is website@notify.njcogchurch.org.
3. From this directory, run node --test worker.test.mjs. Deploy the Worker from this branch with the Cloudflare dashboard or a trusted Wrangler installation. In njcog-contact → Settings → Variables and secrets, add TURNSTILE_SECRET as an encrypted runtime secret using the matching widget secret, then deploy. Requests return 503 until configured. Never put the secret in Git, build variables or chat.

4. Confirm GET https://njcogchurch.org/api/contact returns only the public siteKey. Check that a same-origin form POST without a token fails with 403. Verify the homepage and newsletter still load normally.
5. After merging, confirm the GitHub Pages deployment succeeded. With approval, send a non-sensitive test, confirm inbox receipt and Reply-To, then replay the same test request once. Expect 204 for the first request and 403 for replay, with one email total. Never log the token or use an actual prayer request as test data. Retire the old Web3Forms integration only after receipt. For rollback, revert the homepage switch before disabling the Worker.
