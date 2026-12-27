# Contact & Prayer Worker

GitHub Pages continues serving the church site. Deploy the Worker from this branch before merging the homepage. Use a separate Cloudflare Workers project with the .contact-worker directory as its root. The Worker handles only the contact route. Keep the apex DNS record proxied through Cloudflare and confirm njcogchurch.org is active in the account. The hostname must serve the form at the apex.

1. Create a Managed Turnstile widget for njcogchurch.org. Use its own keys, separate from other sites.
2. In Cloudflare Email Sending, onboard notify.njcogchurch.org and verify jesus@njcogchurch.org as a destination in the same account. Leave the root mailbox MX records alone. The sender is website@notify.njcogchurch.org.
3. From this directory, run node --test worker.test.mjs. Run npx wrangler deploy from this directory. Until both keys exist the endpoint returns 503. In the njcog-contact Worker settings, add two encrypted runtime secrets and deploy. Use TURNSTILE_SITE_KEY for the public widget key (returned to browsers) and TURNSTILE_SECRET for the private key. Keep keys out of build variables and source control.

4. Confirm GET https://njcogchurch.org/api/contact returns only the public siteKey. Check that a same-origin form POST without a token fails with 403. Verify the homepage and newsletter still load normally.
5. After merging, confirm the GitHub Pages deployment succeeded. With approval, send a non-sensitive test, confirm inbox receipt and Reply-To. Retire the old Web3Forms integration only after receipt. For rollback, revert the homepage switch before disabling the Worker.
