(() => {
  'use strict';
  const el=id=>document.getElementById(id);
  const editor=el('quick'), finder=el('finder'), input=el('lookup');
  const rail=el('rail'), focus=el('focus-view');
  const links=[...rail.querySelectorAll(':scope > a')];
  const sections=links.map(a=>document.querySelector(a.hash));
  let active='',receiptTimer;
  function scrollState(){
    const here=sections.findLast(s=>s.getBoundingClientRect().top<=110)||sections[0];
    const id=here.getBoundingClientRect().bottom>90?here.id:'more';
    if(active===id)return;
    active=id;
    for(const a of links){
      if(a.hash==='#'+id)a.setAttribute('aria-current','location');
      else a.removeAttribute('aria-current');
    }
    el('more').classList.toggle('here',id==='more');
  }
  window.addEventListener('scroll',scrollState,{passive:true});
  scrollState();
  function setFocus(on){
    document.body.classList.toggle('wide',on);
    focus.setAttribute('aria-pressed',String(on));
    focus.querySelector('span').textContent=on?'Вернуть карту':'Развернуть график';
    focus.title=focus.querySelector('span').textContent;
    focus.setAttribute('aria-label',focus.title);
    el('overview').scrollIntoView();
  }
  focus.hidden=false;
  focus.onclick=()=>setFocus(!document.body.classList.contains('wide'));
  const search=el('finder-open');
  search.hidden=false;
  let assets=[];
  function results(){
    const query=input.value.toLowerCase().trim();
    const matches=assets.filter(a=>(a.symbol+' '+a.name).toLowerCase().includes(query));
    const area=el('matches');
    area.replaceChildren();
    if(!matches.length)area.textContent='Нет совпадений';
    for(const a of matches){
      const button=document.createElement('button');
      button.type='button';
      button.innerHTML=a.icon+'<strong>'+a.symbol+'</strong><span>'+a.name+'</span><span>$'+a.price+'</span>';
      button.onclick=()=>{
        finder.close();
        document.dispatchEvent(new CustomEvent('b2w:search',{detail:a.symbol}));
      };
      area.append(button);
    }
  }
  function openFinder(){
    assets=[];
    document.dispatchEvent(new CustomEvent('b2w:assets',{detail:assets}));
    input.value='';
    results();
    finder.showModal();
    input.focus();
  }
  search.onclick=openFinder;
  input.oninput=results;
  finder.onkeydown=e=>{
    const buttons=[input,...el('matches').querySelectorAll('button')];
    if(e.key==='Enter'&&e.target===input){
      e.preventDefault();
      buttons[1]?.click();
    }
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){
      e.preventDefault();
      const shift=e.key==='ArrowDown'?1:-1;
      buttons[(buttons.indexOf(e.target)+shift+buttons.length)%buttons.length].focus();
    }
  };
  document.addEventListener('keydown',e=>{
    if(e.defaultPrevented||e.altKey||e.ctrlKey||e.metaKey||editor.open||finder.open)return;
    if(e.key==='Escape'&&document.body.classList.contains('wide')&&!el('more').open)setFocus(false);
    if(e.key==='/'&&!e.target.closest('input,select,textarea,[contenteditable]')){
      e.preventDefault();openFinder();
    }
  });
  for(const dialog of [editor,finder]){
    dialog.querySelector('[data-dismiss]').onclick=()=>dialog.close();
    dialog.addEventListener('click',e=>{
      const r=dialog.getBoundingClientRect();
      if(e.target===dialog&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))dialog.close();
    });
  }

  // Temporarily host the existing form; never discard a draft on the page.
  const amount=value=>Number(value).toFixed(8).replace(/\.?0+$/,'');
  function mount(node,host){
    const marker=document.createComment(node.id);
    node.replaceWith(marker);
    host.append(node);
    return ()=>marker.replaceWith(node);
  }
  document.addEventListener('b2w:quick',event=>{
    if(editor.open||finder.open)return;
    const {type,id,symbol,price,level,position,date}=event.detail;
    const alert=type==='alert', form=el('local-'+type+'-form'), message=el('local-'+type+'-status');
    const draft=[...form.querySelectorAll('input,select')].map(field=>[field,field.value]);
    const restoreForm=mount(form,el('quick-body')),restoreMessage=mount(message,el('quick-status'));
    const previous=message.textContent;
    message.textContent='';
    const asset=el(alert?'local-alert-asset':'local-asset');
    const wasDisabled=asset.disabled;
    asset.value=id;
    asset.disabled=true;
    const shifts=el('jump-prices');
    shifts.hidden=!alert;
    const title=alert?'Ценовой алерт':position?'Изменить позицию':'Добавить позицию';
    el('quick-title').textContent=title;
    el('asset-summary').textContent=symbol+' / USD · Kraken · '+date+' UTC';
    if(alert){
      const threshold=el('local-alert-threshold');
      const suggest=n=>{
        threshold.value=amount(n);
        el('local-alert-direction').value=n<price?'below':'above';
      };
      suggest(level??price);
      for(const button of shifts.children)button.onclick=()=>suggest(price*(1+Number(button.dataset.shift)/100));
      el('quick-note').textContent='Уровень выбран по графику Kraken. Сигнал проверяется при обновлении CoinGecko в открытой вкладке. Первая цена задаёт точку отсчёта.';
    }else{
      el('local-quantity').value=position?.quantity??'';
      el('local-cost').value=position?.cost??'';
      el('quick-note').textContent=position?'Эта запись заменит количество и среднюю цену '+symbol+'.':'Введи количество и фактическую цену покупки. Данные сохраняются в этом браузере.';
    }
    function saved(){
      if(!editor.open)return;
      editor.close();
      clearTimeout(receiptTimer);
      el('receipt').textContent=symbol+' · '+(alert?'Алерт сохранён':'Позиция сохранена');
      el('receipt').hidden=false;
      receiptTimer=setTimeout(()=>el('receipt').hidden=true,3200);
    }
    form.addEventListener('b2w:saved',saved);
    editor.addEventListener('close',()=>{
      form.removeEventListener('b2w:saved',saved);
      for(const [field,value] of draft)field.value=value;
      asset.disabled=wasDisabled;
      message.textContent=previous;
      restoreForm();restoreMessage();
    },{once:true});
    editor.showModal();
    const field=el(alert?'local-alert-threshold':'local-quantity');
    field.focus();field.select();
  });
  const refresh=el('market-refresh'), status=el('market-status');
  const buttons=document.querySelectorAll('[data-quote-refresh]');
  function mirror(){
    for(const button of buttons){
      button.disabled=refresh.disabled;
      if(button.dataset.used)button.parentElement.querySelector('[data-quote-copy]').textContent=status.textContent;
    }
  }
  for(const button of buttons)button.onclick=()=>{
    button.dataset.used='true';
    refresh.click();
    mirror();
  };
  const observer=new MutationObserver(mirror);
  observer.observe(status,{childList:true,subtree:true,characterData:true});
  observer.observe(refresh,{attributes:true,attributeFilter:['disabled']});
  mirror();
})();
