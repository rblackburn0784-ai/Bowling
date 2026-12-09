(() => {
  const forms=Array.from(document.querySelectorAll('.practice-action'));
  const panel=document.querySelector('.broadcast');
  let submitting=false;
  const buttons=forms.flatMap(form=>Array.from(form.querySelectorAll('button[type=submit]')));
  const sync=()=>buttons.forEach(b=>b.disabled=submitting||!!panel?.dataset.replaying);
  if(panel)new MutationObserver(sync).observe(panel,{attributes:true,attributeFilter:['data-replaying']});
  forms.forEach(form=>form.addEventListener('submit',event=>{
    if(submitting||panel?.dataset.replaying){event.preventDefault();return;}
    submitting=true;sync();
  }));
  const params=new URLSearchParams(location.search);
  if(params.get('replay')==='1'){
    history.replaceState(null,'',location.pathname);
    panel?.querySelector('.broadcast-replay')?.click();
    sync();
  }
  window.addEventListener('pageshow',()=>{submitting=false;sync();});
})();