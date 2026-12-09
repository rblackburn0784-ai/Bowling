(() => {
  const region=document.getElementById('friendly-matches');
  const status=document.getElementById('friendly-status');
  if(!region||!status)return;
  let submitting=false,busy=false,timer,last=null;
  const seen=new Map();
  const matches=()=>Array.from(region.querySelectorAll('.friendly-match'));
  const locked=()=>submitting||!!region.querySelector('[data-replaying],.broadcast-expanded')||!!document.fullscreenElement;
  function remember(play=false){
    let replay=null;
    for(const match of matches()){
      const key=match.dataset.matchKey,n=Number(match.dataset.deliveryNo);
      if(play&&seen.has(key)&&n>seen.get(key)&&!replay)replay=match.querySelector('.broadcast-replay');
      seen.set(key,n);
    }
    while(seen.size>64)seen.delete(seen.keys().next().value);
    if(replay&&!matchMedia('(prefers-reduced-motion: reduce)').matches)replay.click();
  }
  remember();
  const replay=new URLSearchParams(location.search).get('replay');
  if(replay){
    history.replaceState(null,'',location.pathname);
    matches().find(m=>m.dataset.matchKey===replay)?.querySelector('.broadcast-replay')?.click();
  }
  document.addEventListener('submit',event=>{
    if(!event.target.matches('.friendly-action'))return;
    if(locked()){event.preventDefault();return;}
    submitting=true;
  });
  window.addEventListener('pageshow',()=>{submitting=false;});
  async function update(){
    if(document.hidden||busy||locked())return;
    busy=true;
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),8000);
    try{
      const response=await fetch('/club/play/friendly/fragment',{cache:'no-store',credentials:'same-origin',signal:controller.signal});
      if(!response.ok)throw Error('Unavailable');
      const data=await response.json();
      if(typeof data.html!=='string')throw Error('Invalid response');
      if(document.hidden||locked())return;
      const focus=document.activeElement;
      const focusedMatch=focus?.closest('.friendly-match');
      const focusKey=focusedMatch?.dataset.matchKey;
      const focusClass=focus?.matches('.broadcast-replay')?'broadcast-replay':focus?.matches('.broadcast-fullscreen')?'broadcast-fullscreen':null;
      const focusAction=focus?.closest('.friendly-action')?.querySelector('[name=action]')?.value;
      if(region.contains(focus)&&!focusClass&&!focusAction)return;
      if(last!==data.html){
        const parsed=new DOMParser().parseFromString(data.html,'text/html');
        region.replaceChildren(...Array.from(parsed.body.childNodes));
        last=data.html;
        const replacement=matches().find(m=>m.dataset.matchKey===focusKey);
        if(focusClass)replacement?.querySelector('.'+focusClass)?.focus({preventScroll:true});
        else if(focusAction)Array.from(replacement?.querySelectorAll('.friendly-action')||[]).find(f=>f.querySelector('[name=action]')?.value===focusAction)?.querySelector('button')?.focus({preventScroll:true});
        remember(true);
      }
      status.textContent='Updated '+new Date().toLocaleTimeString();
    }catch(_){status.textContent='Connection interrupted — showing last saved match. Refresh if needed.';}
    finally{clearTimeout(timeout);busy=false;}
  }
  timer=setInterval(update,5000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)update();});
})();