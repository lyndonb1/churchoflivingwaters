(() => {
  const button = document.getElementById('menu-toggle');
  const links = document.getElementById('nav-links');
  const nav = button.closest('nav');

  function setOpen(open) {
    button.setAttribute('aria-expanded', String(open));
    links.classList.toggle('hidden', !open);
    links.classList.toggle('flex', open);
  }

  button.addEventListener('click', () => setOpen(button.getAttribute('aria-expanded') !== 'true'));
  links.addEventListener('click', event => {
    if (event.target.closest('a')) setOpen(false);
  });
  function closeOutside(event) {
    if (!nav.contains(event.target)) setOpen(false);
  }
  document.addEventListener('click', closeOutside);
  document.addEventListener('focusin', closeOutside);
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && button.getAttribute('aria-expanded') === 'true') {
      setOpen(false);
      button.focus();
    }
  });
  window.matchMedia('(min-width: 768px)').addEventListener('change', () => setOpen(false));
})();
