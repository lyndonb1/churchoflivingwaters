(() => {
  const form = document.getElementById('church-contact');
  const button = form.querySelector('button[type=submit]');
  const status = document.getElementById('contact-status');
  const container = document.getElementById('contact-verification');
  let widget;
  const unavailable = () => {
    button.disabled = true;
    status.textContent = 'Verification is unavailable. Please reload the page or try again later.';
  };

  async function start() {
    const response = await fetch(form.action, {cache: 'no-store', redirect: 'error'});
    if (!response.ok) throw Error();
    const {siteKey} = await response.json();
    if (!siteKey) throw Error();
    const script = document.createElement('script');
    script.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit';
    script.onerror = unavailable;
    script.onload = () => {
      try {
        widget = window.turnstile.render(container, {
          sitekey: siteKey, action: 'contact', size: 'flexible', theme: 'dark',
          callback: () => { button.disabled = false; },
          'expired-callback': () => { button.disabled = true; },
          'error-callback': unavailable
        });
        status.textContent = '';
      } catch { unavailable(); }
    };
    document.head.append(script);
  }

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = true;
    status.textContent = 'Sending…';
    try {
      const response = await fetch(form.action, {
        method: 'POST', body: new URLSearchParams(new FormData(form)), redirect: 'error'
      });
      if (response.status === 204) {
        form.reset();
        status.textContent = 'Thank you. Your message has been sent.';
      } else if (response.status === 403) {
        status.textContent = 'Verification expired or failed. Please verify again.';
      } else if (response.status === 400 || response.status === 413) {
        status.textContent = 'Please check your name, email address and message length.';
      } else {
        status.textContent = 'We could not confirm delivery. Please try again later.';
      }
    } catch {
      status.textContent = 'Connection interrupted. We could not confirm delivery.';
    }
    window.turnstile.reset(widget);
  });
  start().catch(unavailable);
})();
