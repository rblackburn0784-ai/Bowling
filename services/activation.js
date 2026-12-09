(() => {
  const field=document.querySelector('input[name=token]');
  if(!field)return;
  const token=new URLSearchParams(location.hash.slice(1)).get('token');
  if(token&&/^[A-Za-z0-9_-]{43}$/.test(token))field.value=token;
  if(location.hash||location.search)history.replaceState(null,'',location.pathname);
})();