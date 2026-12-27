import test from 'node:test';
import assert from 'node:assert/strict';
import worker from './worker.mjs';

test('only verified contact submissions reach the configured mailbox', async t => {
  const sent = [];
  const env = {TURNSTILE_SECRET:'secret', TURNSTILE_SITE_KEY:'public',
    EMAIL:{send: mail => sent.push(mail)}};
  const origin = 'https://njcogchurch.org';
  const url = origin + '/api/contact';
  const fields = {name:'Visitor', email:'v@example.org', message:'Hello', 'cf-turnstile-response':'test'};
  const submit = async (changes = {}, source = origin) => {
    const body = new URLSearchParams({...fields, ...changes});
    const req = new Request(url, {method:'POST', body,
      headers:{Origin:source,'Content-Length':String(body.toString().length)}});
    return (await worker.fetch(req, env)).status;
  };
  const result = {success:false, hostname:'njcogchurch.org', action:'contact'};
  t.mock.method(globalThis, 'fetch', async () => Response.json(result));
  assert.deepEqual(await (await worker.fetch(new Request(url), env)).json(), {siteKey:'public'});
  assert.equal(await submit({},'https://example.org'),403);
  assert.equal(await submit({email:'v@example.org\r\nBcc: x@example.org'}),400);
  assert.equal(await submit({message:'  '}),400);
  assert.equal(await submit({botcheck:'on'}),400);
  assert.equal(await submit({'cf-turnstile-response':''}),403);
  assert.equal(await submit(),403);
  result.success = true;
  result.hostname = 'other.example';
  assert.equal(await submit(),403);
  result.hostname = 'njcogchurch.org';
  result.action = 'other';
  assert.equal(await submit(),403);
  result.action = 'contact';
  assert.equal(sent.length,0);
  assert.equal(await submit({to:'other@example.org'}),204);
  assert.equal(sent.length,1);
  assert.equal(sent[0].to,'jesus@njcogchurch.org');
  assert.equal(sent[0].replyTo,fields.email);
  result.success = false;
  result['error-codes'] = ['timeout-or-duplicate'];
  assert.equal(await submit({to:'other@example.org'}),403);
  assert.equal(sent.length,1);
  result.success = true;
  delete result['error-codes'];
  env.EMAIL.send = () => {throw Error()};
  assert.equal(await submit(),502);
  delete env.TURNSTILE_SECRET;
  assert.equal(await submit(),503);
});
