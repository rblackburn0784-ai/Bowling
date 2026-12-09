(() => {
  const form=document.getElementById('rookie-builder');
  if(!form)return;
  const fields=Array.from(form.querySelectorAll('.rookie-stats input'));
  const output=document.getElementById('rookie-budget');
  const button=form.querySelector('button[type=submit]');
  const update=()=>{
    const values=fields.map(input=>Number(input.value));
    const total=values.reduce((a,b)=>a+b,0);
    const valid=fields.every(input=>input.value!=='' && input.validity.valid)&&total===90;
    output.textContent=total+' / 90 points used · '+(90-total)+' remaining';
    button.disabled=!valid;
  };
  fields.forEach(input=>input.addEventListener('input',update));
  update();
})();