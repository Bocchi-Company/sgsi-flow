'use strict';
window.addEventListener('DOMContentLoaded', () => {
  const sidebar = document.getElementById('sidebar');
  document.querySelectorAll('[data-nav-toggle]').forEach(el => el.addEventListener('click', () => sidebar?.classList.toggle('open')));
  document.querySelectorAll('[data-dismiss]').forEach(el => el.addEventListener('click', () => el.closest('.alert')?.remove()));
  document.querySelectorAll('[data-toggle-target]').forEach(el => el.addEventListener('click', () => {
    const target = document.getElementById(el.dataset.toggleTarget);
    if (target) {target.hidden = !target.hidden; if (!target.hidden) target.scrollIntoView({behavior:'smooth',block:'start'});}
  }));
  document.querySelectorAll('form[data-confirm]').forEach(form => form.addEventListener('submit', event => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  }));
  const upload = document.getElementById('arquivo');
  if (upload) upload.addEventListener('change', () => {
    const label = document.getElementById('selected-filename');
    if (label) label.textContent = upload.files?.[0]?.name || '';
  });
  document.addEventListener('keyup',e=>{if(e.key==='Escape')sidebar?.classList.remove('open');});
});
