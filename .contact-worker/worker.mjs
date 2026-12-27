const host = 'njcogchurch.org';
const emailPattern = /^[a-z0-9_+%.'-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+$/i;
const headers = { 'Cache-Control': 'no-store' };
const reply = status => new Response(null, { status, headers });

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.origin !== 'https://' + host || url.pathname !== '/api/contact') return reply(404);
    if (!env.TURNSTILE_SECRET || !env.TURNSTILE_SITE_KEY || !env.EMAIL) return reply(503);
    if (request.method === 'GET') {
      return Response.json({ siteKey: env.TURNSTILE_SITE_KEY }, { headers });
    }
    if (request.method !== 'POST') return reply(405);
    if (request.headers.get('Origin') !== url.origin) return reply(403);
    if (request.headers.get('Content-Type')?.split(';')[0] !== 'application/x-www-form-urlencoded')
      return reply(415);
    const length = Number(request.headers.get('Content-Length'));
    if (!length || length > 65536) return reply(413);
    const form = new URLSearchParams(await request.text());
    const field = key => (form.get(key) || '').trim();
    const name = field('name'), email = field('email'), message = field('message');
    const token = field('cf-turnstile-response');
    if (field('botcheck') || !name || name.length > 100 || /[\x00-\x1f]/.test(name) ||
        !message || message.length > 5000 || email.length > 254 || !emailPattern.test(email))
      return reply(400);
    if (!token || token.length > 2048) return reply(403);
    try {
      const check = await fetch('https://challenges.cloudflare.com/turnstile/v0/siteverify', {
        method: 'POST', body: new URLSearchParams({secret: env.TURNSTILE_SECRET, response: token}),
        signal: AbortSignal.timeout(8000)
      });
      if (!check.ok) return reply(503);
      const result = await check.json();
      if (result.success !== true || result.hostname !== host || result.action !== 'contact')
        return reply(403);
    } catch {
      return reply(503);
    }
    try {
      await env.EMAIL.send({
        from: 'website@notify.njcogchurch.org', to: 'jesus@njcogchurch.org', replyTo: email,
        subject: 'Church website inquiry',
        text: 'Name: ' + name + '\nEmail: ' + email + '\n\n' + message
      });
      return reply(204);
    } catch {
      // Never log prayer requests, sender details or credentials.
      return reply(502);
    }
  }
};
