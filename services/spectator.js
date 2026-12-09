/* Public, same-origin spectator fragments only. Never posts game actions. */
(() => {
  'use strict';
  const region = document.getElementById('spectator-content');
  const status = document.getElementById('spectator-status');
  const toggle = document.getElementById('spectator-toggle');
  if (!region || !status || !toggle) return;
  const endpoint = location.pathname === '/club/live' ? '/club/live/fragment' :
    location.pathname === '/club/competitions' ? '/club/competitions/fragment' : null;
  if (!endpoint) return;
  let paused = false, busy = false, timer, failures = 0;
  const schedule = () => {
    clearTimeout(timer);
    if (!paused && !document.hidden) timer = setTimeout(update, failures ? Math.min(60000, 12000 * 2 ** failures) : 12000);
  };
  async function update() {
    if (paused || document.hidden || busy) return;
    busy = true;
    const controller = new AbortController();
    const deadline = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch(endpoint, {cache:'no-store', credentials:'omit', signal:controller.signal});
      if (!response.ok) throw new Error('Unavailable');
      const data = await response.json();
      if (typeof data.html !== 'string') throw new Error('Invalid response');
      if (paused || document.hidden) return;
      // Fragment HTML is escaped server-side. It has no user session or executable content.
      if (region.dataset.last !== data.html && !region.contains(document.activeElement) && !region.querySelector('[data-replaying]')) {
        const parsed = new DOMParser().parseFromString(data.html, 'text/html');
        region.replaceChildren(...Array.from(parsed.body.childNodes));
        region.dataset.last = data.html;
      }
      failures = 0;
      status.textContent = data.available ? 'Updated ' + new Date().toLocaleTimeString() : 'Preview — player records not connected';
    } catch (_) {
      failures = Math.min(failures + 1, 3);
      if (!paused) status.textContent = 'Connection interrupted — showing last saved view; retrying';
    } finally {
      clearTimeout(deadline);
      busy = false;
      schedule();
    }
  }
  toggle.addEventListener('click', () => {
    paused = !paused;
    toggle.textContent = paused ? 'Resume updates' : 'Pause updates';
    toggle.setAttribute('aria-pressed', String(paused));
    if (paused) { clearTimeout(timer); status.textContent = 'Updates paused'; }
    else update();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) clearTimeout(timer);
    else update();
  });
  window.addEventListener('online', update);
  schedule();
})();

/* Manual, bounded playback of a committed delivery's before/after pin truth. */
document.addEventListener('click', async (event) => {
  const button = event.target.closest('.broadcast-replay');
  if (!button) return;
  const panel = button.closest('.broadcast');
  if (!panel || panel.dataset.replaying) return;
  panel.dataset.replaying = '1';
  button.disabled = true;
  const pins = Array.from(panel.querySelectorAll('[data-pin]'));
  const bowler = panel.querySelector('[data-sprite]');
  const key = bowler && bowler.dataset.sprite;
  const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
  try {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    pins.forEach(pin => pin.classList.toggle('pin-hidden', pin.dataset.before !== '1'));
    if (bowler && /^[a-z0-9][a-z0-9_]{0,39}$/.test(key)) {
      for (let i=1;i<=5;i++) {
        bowler.src = '/art/broadcast/sprite/'+key+'/'+i+'.png';
        await delay(180);
      }
    } else await delay(900);
    pins.forEach(pin => pin.classList.toggle('pin-hidden', pin.dataset.after !== '1'));
    await delay(550);
  } finally {
    pins.forEach(pin => pin.classList.toggle('pin-hidden', pin.dataset.after !== '1'));
    if (bowler && key) bowler.src = '/art/broadcast/sprite/'+key+'/1.png';
    delete panel.dataset.replaying;
    button.disabled = false;
  }
});
