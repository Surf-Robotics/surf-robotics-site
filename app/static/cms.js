(() => {
  document.addEventListener('click', event => {
    const move=event.target.closest('[data-move]');
    if(move){const row=move.closest('[data-entry-index]');const sibling=move.dataset.move==='up'?row.previousElementSibling:row.nextElementSibling;if(sibling){if(move.dataset.move==='up')row.parentNode.insertBefore(row,sibling);else row.parentNode.insertBefore(sibling,row);}return;}
    const format=event.target.closest('[data-format]');
    if(format){const value=format.dataset.format==='createLink'?prompt('Link destination (https:// or /path)'):null;if(format.dataset.format!=='createLink'||value)document.execCommand(format.dataset.format,false,value);}
  });
  document.addEventListener('mousedown',event=>{if(event.target.closest('[data-format]'))event.preventDefault();});
  const form=document.getElementById('cmsForm');
  form?.addEventListener('submit',()=>{for(const rich of form.querySelectorAll('.cms-rich'))rich.nextElementSibling.value=rich.innerHTML;});
})();
