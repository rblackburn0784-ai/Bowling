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
  const auto = document.getElementById('auto-replay');
  const seen = new Map();
  const fullViews = new WeakMap();
  const matches = root => Array.from(root.querySelectorAll('.studio-match[data-match-key]'));
  function remember(root, play=false) {
    let candidate = null;
    const focused = document.fullscreenElement || region.querySelector('.broadcast-expanded');
    for (const match of matches(root)) {
      const key = match.dataset.matchKey;
      const n = Number(match.dataset.deliveryNo);
      if (!key || !Number.isInteger(n)) continue;
      const last = seen.get(key) || 0;
      if (play && n > last && (!focused || match===focused) && !candidate)
        candidate = match.querySelector('.broadcast-replay');
      seen.set(key,Math.max(n,last));
    }
    while(seen.size>128) seen.delete(seen.keys().next().value);
    if (candidate && auto && auto.checked && !matchMedia('(prefers-reduced-motion: reduce)').matches)
      candidate.click();
  }
  remember(region);
  function applyFragment(parsed) {
    const expanded = document.fullscreenElement || region.querySelector('.broadcast-expanded');
    if (expanded && expanded.classList.contains('studio-match')) {
      const replacement = matches(parsed.body).find(m=>m.dataset.matchKey && m.dataset.matchKey===expanded.dataset.matchKey);
      if (!replacement) {
        const old = expanded.querySelector('.studio-ended');
        if (!old) {
          const notice = document.createElement('p');
          notice.className='studio-ended'; notice.textContent='This match is no longer listed as live. Exit fullscreen to return to the alley.';
          expanded.prepend(notice);
        }
        return false;
      }
      const signature = replacement.outerHTML;
      if (fullViews.get(expanded) === signature) return false;
      fullViews.set(expanded,signature);
      const focus = expanded.contains(document.activeElement) ? document.activeElement : null;
      const focusClass = focus && ['broadcast-fullscreen','broadcast-replay'].find(c=>focus.classList.contains(c));
      expanded.replaceChildren(...Array.from(replacement.childNodes));
      expanded.dataset.deliveryNo = replacement.dataset.deliveryNo;
      expanded.classList.toggle('studio-final',replacement.classList.contains('studio-final'));
      const full = expanded.querySelector('.broadcast-fullscreen');
      if(full){full.textContent='Exit fullscreen';full.setAttribute('aria-pressed','true');}
      if(focusClass)expanded.querySelector('.'+focusClass)?.focus({preventScroll:true});
      remember(expanded.parentElement,true);
      return false;
    }
    const focus = document.activeElement;
    const focusMatch = focus?.closest('.studio-match');
    const focusClass = focusMatch && ['broadcast-fullscreen','broadcast-replay'].find(c=>focus.classList.contains(c));
    const focusKey = focusMatch?.dataset.matchKey;
    region.replaceChildren(...Array.from(parsed.body.childNodes));
    if (focusClass && focusKey) matches(region).find(m=>m.dataset.matchKey===focusKey)?.querySelector('.'+focusClass)?.focus({preventScroll:true});
    remember(region,true);
    return true;
  }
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
      if (region.dataset.last !== data.html && !region.querySelector('[data-replaying]') && (!region.contains(document.activeElement) || document.activeElement?.matches('.broadcast-fullscreen,.broadcast-replay') || document.fullscreenElement || region.querySelector('.broadcast-expanded'))) {
        const parsed = new DOMParser().parseFromString(data.html, 'text/html');
        if (applyFragment(parsed)) region.dataset.last = data.html;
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

/* Cinematic playback only: same saved pin truth in every camera. */
document.addEventListener('click', async (event) => {
  const full = event.target.closest('.broadcast-fullscreen');
  if (full) {
    const panel = full.closest('.studio-match') || full.closest('.broadcast');
    if (!panel) return;
    if (document.fullscreenElement === panel) { await document.exitFullscreen(); return; }
    if (panel.classList.contains('broadcast-expanded')) {
      panel.classList.remove('broadcast-expanded'); full.textContent='Fullscreen';
      full.setAttribute('aria-pressed','false'); return;
    }
    try {
      if (panel.requestFullscreen) { await panel.requestFullscreen(); return; }
    } catch (_) {}
    panel.classList.add('broadcast-expanded'); full.textContent='Exit fullscreen';
    full.setAttribute('aria-pressed','true'); return;
  }
  const button = event.target.closest('.broadcast-replay');
  if (!button) return;
  const panel = button.closest('.broadcast');
  if (!panel || panel.dataset.replaying) return;
  panel.dataset.replaying = '1';
  button.disabled = true;
  const pins = Array.from(panel.querySelectorAll('[data-pin]'));
  const bowler = panel.querySelector('[data-sprite]');
  const ball = panel.querySelector('.cinematic-ball');
  const banner = panel.querySelector('.cinematic-banner');
  const key = bowler && bowler.dataset.sprite;
  const validKey = key && /^[a-z0-9][a-z0-9_]{0,39}$/.test(key);
  const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
  let motion = null;
  try { motion = JSON.parse(panel.dataset.motion || 'null'); } catch (_) {}
  const highlight = name => panel.querySelectorAll('.broadcast-camera').forEach(cam=>cam.classList.toggle('director-focus',cam.classList.contains(name)));
  const reset = () => {
    highlight('none');
    pins.forEach(pin => {
      pin.classList.remove('pin-impact');
      pin.classList.toggle('pin-hidden', pin.dataset.after !== '1');
    });
    if (ball) ball.hidden = true;
    if (banner) banner.hidden = true;
    if (validKey) bowler.src = '/art/broadcast/sprite/'+key+'/1.png';
  };
  try {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    highlight('hero');
    pins.forEach(pin => pin.classList.toggle('pin-hidden', pin.dataset.before !== '1'));
    if (validKey) {
      const poses = Array.from({length:5},(_,i)=>'/art/broadcast/sprite/'+key+'/'+(i+1)+'.png');
      poses.forEach(src => {const image = new Image(); image.src=src;});
      for (const src of poses) { bowler.src = src; await delay(180); }
    } else await delay(900);
    if (ball && motion) {
      const path = motion.path;
      ball.hidden=false;
      const keyframes=path.map((p,i)=>({left:p[0]+'%',top:p[1]+'%',width:p[2]+'%',
        transform:'translate(-50%,-50%) rotate('+(i*85)+'deg)',offset:i/(path.length-1)}));
      if (ball.animate) {
        const animation=ball.animate(keyframes,{duration:1450,fill:'forwards',easing:'linear'});
        await animation.finished; ball.hidden=true; animation.cancel();
      } else { ball.hidden=true; }
    }
    highlight('overhead');
    const falling = pins.filter(pin=>pin.dataset.before==='1' && pin.dataset.after==='0');
    const order = motion ? motion.order : [...new Set(falling.map(pin=>Number(pin.dataset.pin)))].sort((a,b)=>a-b);
    for (const n of order) {
      falling.filter(pin=>Number(pin.dataset.pin)===n).forEach(pin=>pin.classList.add('pin-impact'));
      await delay(55);
    }
    await delay(320);
    pins.forEach(pin=>pin.classList.toggle('pin-hidden',pin.dataset.after!=='1'));
    highlight('pit');
    if (banner) banner.hidden=false;
    if (validKey && panel.dataset.cheer==='1') bowler.src='/art/broadcast/sprite/'+key+'/cheer.png';
    await delay(1100);
  } finally {
    reset(); delete panel.dataset.replaying; button.disabled=false;
  }
});
document.addEventListener('fullscreenchange',()=>{
  document.querySelectorAll('.broadcast-fullscreen').forEach(button=>{
    const active=document.fullscreenElement===(button.closest('.studio-match') || button.closest('.broadcast'));
    button.textContent=active?'Exit fullscreen':'Fullscreen';
    button.setAttribute('aria-pressed',String(active));
  });
});
document.addEventListener('keydown',event=>{
  if(event.key!=='Escape')return;
  document.querySelectorAll('.broadcast-expanded').forEach(panel=>{
    panel.classList.remove('broadcast-expanded');
    const button=panel.querySelector('.broadcast-fullscreen');
    if(button){button.textContent='Fullscreen';button.setAttribute('aria-pressed','false');}
  });
});
