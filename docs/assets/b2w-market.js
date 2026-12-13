/* Public market desk: no credentials, no orders, no requests before opt-in. */
(() => {
  'use strict';
  const assets = [
    ['bitcoin','BTC','Bitcoin'], ['ethereum','ETH','Ethereum'],
    ['solana','SOL','Solana'], ['chainlink','LINK','Chainlink'],
    ['avalanche-2','AVAX','Avalanche'], ['cardano','ADA','Cardano'],
    ['dogecoin','DOGE','Dogecoin'], ['ripple','XRP','XRP']
  ];
  const $ = id => document.getElementById(id);
  const storageKey = 'b2w-market-favorites-v1';
  const money = new Intl.NumberFormat('ru-RU',{style:'currency',currency:'USD',maximumFractionDigits:8});
  const percent = new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2,signDisplay:'exceptZero'});
  let favorites = new Set(), quotes = new Map(), lastAttempt = -Infinity, busy = false, failed = false;
  let retryAfter = 0;
  const portfolioKey = 'b2w-local-portfolio-v1';
  const positions = new Map();
  function validAmount(value,zero=false) {
    return typeof value==='string' && /^\d{1,10}(?:\.\d{1,8})?$/.test(value)
      && Number(value)<=1e9 && (zero||Number(value)>0);
  }
  try {
    const saved=JSON.parse(localStorage.getItem(portfolioKey)||'[]');
    if(Array.isArray(saved)) for(const row of saved.slice(0,8)) {
      if(row && assets.some(a=>a[0]===row.id) && validAmount(row.quantity) && validAmount(row.cost,true))
        positions.set(row.id,{quantity:row.quantity,cost:row.cost});
    }
  } catch {}
  function savePositions() {
    try {
      localStorage.setItem(portfolioKey,JSON.stringify([...positions].map(([id,row])=>({id,...row}))));
      $('local-portfolio-status').textContent='Сохранено в этом браузере.';
    } catch {
      $('local-portfolio-status').textContent='Хранилище недоступно. Записи сохраняются только до закрытия вкладки.';
    }
  }
  function renderPortfolio() {
    const rows=$('local-portfolio-rows');
    const focused=rows.contains(document.activeElement)?document.activeElement.getAttribute('aria-label'):null;
    rows.replaceChildren();
    let total=0,pnl=0,complete=true;
    for(const [id,symbol] of assets) {
      const position=positions.get(id);
      if(!position)continue;
      const quote=quotes.get(id),quantity=Number(position.quantity),cost=Number(position.cost);
      const value=fresh(quote)?quantity*quote.price:null;
      const result=value===null?null:value-quantity*cost;
      if(value===null)complete=false;else{total+=value;pnl+=result;}
      const tr=document.createElement('tr'),label=node('th',symbol);label.scope='row';
      const cell=document.createElement('td'),remove=node('button','Удалить','portfolio-remove');
      remove.type='button';remove.setAttribute('aria-label','Удалить '+symbol+' из портфеля');
      remove.addEventListener('click',()=>{
        positions.delete(id);savePositions();renderPortfolio();$('local-asset').focus();
      });
      cell.append(remove);
      tr.append(label,node('td',position.quantity),node('td',money.format(cost)),node('td',value===null?'—':money.format(value)),node('td',result===null?'—':money.format(result)),cell);
      rows.append(tr);
    }
    if(!positions.size){const tr=document.createElement('tr'),td=node('td','Добавь первую позицию.');td.colSpan=6;tr.append(td);rows.append(tr);}
    $('local-total').textContent=positions.size&&complete?money.format(total):'—';
    $('local-pnl').textContent=positions.size&&complete?money.format(pnl):'—';
    $('local-valuation-note').textContent=!positions.size?'Нет позиций.':complete?'Оценка по свежим котировкам.':'Не все цены свежие: итог и общий результат скрыты.';
    if(focused)[...rows.querySelectorAll('button')].find(b=>b.getAttribute('aria-label')===focused)?.focus();
  }
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey)||'[]');
    if(Array.isArray(saved)) favorites = new Set(saved.filter(id=>assets.some(a=>a[0]===id)));
  } catch {}
  const fresh = q => Boolean(q && !failed && !q.missing && q.at <= Date.now()+30000 && Date.now()-q.at <= 300000);
  const changes = id => fresh(quotes.get(id)) ? quotes.get(id).change : null;
  function updateStatus() {
    if (busy || failed || !quotes.size) return;
    $('market-status').textContent='CoinGecko · свежие котировки: '+[...quotes.values()].filter(fresh).length+' из '+assets.length+'. Обновление вручную.';
  }
  function node(tag,value,cls) {
    const n = document.createElement(tag); n.textContent = value;
    if(cls) n.className=cls; return n;
  }
  function render() {
    const query = $('market-search').value.trim().toLowerCase();
    let list = assets.filter(a=>(!$('favorites-only').checked||favorites.has(a[0])) && a.join(' ').toLowerCase().includes(query));
    if($('market-sort').value==='change') list.sort((a,b)=>(changes(b[0])??-Infinity)-(changes(a[0])??-Infinity));
    if($('market-sort').value==='name') list.sort((a,b)=>a[2].localeCompare(b[2]));
    const rows=$('market-rows');
    const focusLabel=rows.contains(document.activeElement)?document.activeElement.getAttribute('aria-label'):null;
    rows.replaceChildren();
    if(!list.length){const tr=document.createElement('tr'),td=node('td','Ничего не найдено.');td.colSpan=5;tr.append(td);rows.append(tr);}
    for(const [id,symbol,name] of list) {
      const q=quotes.get(id),tr=document.createElement('tr');
      const label=document.createElement('th');label.scope='row';
      label.append(node('strong',symbol),node('span',name,'asset-name'));
      const change=q?.change;
      const price=node('td',q?money.format(q.price):'—');
      const changeCell=node('td',Number.isFinite(change)?percent.format(change)+'%':'—',Number.isFinite(change)?(change<0?'negative':'positive'):'');
      const stamp=node('td',q?(fresh(q)&&!failed?'Свежая':'Устаревшая'):'Нет данных','quote-state');
      if(q) {
        const stampText=node('small',new Date(q.at).toLocaleString('ru-RU',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'}));
        stampText.title=new Date(q.at).toISOString();stamp.append(stampText);
      }
      const cell=document.createElement('td'),star=node('button',favorites.has(id)?'★':'☆','favorite');
      star.type='button';star.setAttribute('aria-label',symbol+' в избранном');star.setAttribute('aria-pressed',String(favorites.has(id)));
      star.addEventListener('click',()=>{
        if(favorites.has(id))favorites.delete(id);else favorites.add(id);
        try{localStorage.setItem(storageKey,JSON.stringify([...favorites]));}catch{}
        render();
        const replacement=[...rows.querySelectorAll('button')].find(b=>b.getAttribute('aria-label')===symbol+' в избранном');
        (replacement||$('favorites-only')).focus();
      });
      cell.append(star);tr.append(label,price,changeCell,stamp,cell);rows.append(tr);
    }
    if(focusLabel) [...rows.querySelectorAll('button')].find(b=>b.getAttribute('aria-label')===focusLabel)?.focus();
    convert();
    renderPortfolio();
  }
  function convert() {
    const q=quotes.get($('convert-asset').value),raw=$('convert-amount').value;
    const amount=Number(raw);
    $('convert-result').textContent=!raw||!Number.isFinite(amount)||amount<0||amount>1e9?'Введите количество от 0 до 1 млрд.':
      !fresh(q)||failed?'Нужна свежая котировка.':money.format(amount*q.price);
  }
  let historyBusy=false;
  const historyCache=new Map();
  function historySelection() {
    return [$('history-asset').value,Number($('history-days').value)];
  }
  function showHistory(points,id,days) {
    const first=points[0],last=points.at(-1);
    const lo=Math.min(...points.map(p=>p[1])),hi=Math.max(...points.map(p=>p[1]));
    const coords=points.map(([at,price])=>[
      12+616*(at-first[0])/(last[0]-first[0]),
      hi===lo?110:20+180*(hi-price)/(hi-lo)
    ]);
    const line=coords.map(p=>p.map(n=>n.toFixed(2)).join(',')).join(' ');
    $('history-line').setAttribute('points',line);
    $('history-fill').setAttribute('d','M12 200 L'+line.replaceAll(' ',' L')+' L628 200 Z');
    const change=(last[1]/first[1]-1)*100;
    const symbol=assets.find(a=>a[0]===id)[1];
    $('history-last').textContent=money.format(last[1]);
    $('history-change').textContent=Number.isFinite(change)?percent.format(change)+'%':'—';
    $('history-change').className=change<0?'negative':'positive';
    $('history-range').textContent=money.format(lo)+' — '+money.format(hi);
    $('history-chart-title').textContent=symbol+' / USD · '+days+' дн.';
    $('history-chart-desc').textContent=points.length+' наблюдений. Первая цена '+money.format(first[1])+', последняя '+money.format(last[1])+'.';
    $('history-from').textContent=new Date(first[0]).toLocaleString('ru-RU');
    $('history-through').textContent=new Date(last[0]).toLocaleString('ru-RU');
    $('history-data').hidden=false;
    $('history-status').textContent=symbol+' · CoinGecko · '+points.length+' точек · время устройства.';
  }
  function selectHistory() {
    $('history-data').hidden=true;
    const [id,days]=historySelection(),entry=historyCache.get(id+':'+days);
    if(entry&&performance.now()-entry.loaded<300000)showHistory(entry.points,id,days);
    else $('history-status').textContent='Нажми «Загрузить график», чтобы запросить историю.';
  }
  async function refreshHistory() {
    if(historyBusy||busy)return;
    const [id,days]=historySelection();
    if(!assets.some(a=>a[0]===id)||![1,7,30].includes(days))return;
    const key=id+':'+days,entry=historyCache.get(key);
    if(entry&&performance.now()-entry.loaded<300000){showHistory(entry.points,id,days);return;}
    const remaining=Math.max(30000-(performance.now()-lastAttempt),retryAfter-performance.now());
    if(remaining>0){$('history-status').textContent='Лимит запросов. Повтори через '+Math.ceil(remaining/1000)+' сек.';return;}
    historyBusy=true;lastAttempt=performance.now();
    $('history-refresh').disabled=true;$('market-refresh').disabled=true;
    $('history-data').hidden=true;$('history-status').textContent='Запрашиваем исторические цены…';
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),10000);
    try {
      const response=await fetch('https://api.coingecko.com/api/v3/coins/'+id+'/market_chart?vs_currency=usd&days='+days,
        {signal:controller.signal,credentials:'omit',cache:'no-store',redirect:'error',referrerPolicy:'no-referrer'});
      if(response.status===429){
        const raw=response.headers.get('Retry-After'),seconds=raw&&/^\d+$/.test(raw)?Number(raw):60;
        retryAfter=performance.now()+Math.max(60,Math.min(3600,seconds))*1000;
      }
      if(!response.ok)throw Error('HTTP '+response.status);
      const data=await response.json(),now=Date.now(),unique=new Map();
      if(!Array.isArray(data?.prices)||data.prices.length>10000)throw Error('Invalid history');
      for(const p of data.prices) {
        if(Array.isArray(p)&&Number.isSafeInteger(p[0])&&p[0]>=now-(days+1)*86400000&&p[0]<=now+30000
          &&typeof p[1]==='number'&&Number.isFinite(p[1])&&p[1]>=1e-12&&p[1]<=1e12)unique.set(p[0],p[1]);
      }
      const points=[...unique].sort((a,b)=>a[0]-b[0]);
      if(points.length<2)throw Error('Insufficient history');
      historyCache.set(key,{points,loaded:performance.now()});
      const [selectedId,selectedDays]=historySelection();
      if(selectedId===id&&selectedDays===days)showHistory(points,id,days);
    }catch{
      const [selectedId,selectedDays]=historySelection();
      if(selectedId===id&&selectedDays===days)$('history-status').textContent='История недоступна. Источник может требовать ключ API. Учебные данные не подставляются.';
    }finally{
      clearTimeout(timer);historyBusy=false;
      $('history-refresh').disabled=false;$('market-refresh').disabled=false;
    }
  }
  async function refresh() {
    if(busy||historyBusy)return;
    if(performance.now()-lastAttempt<30000 || performance.now()<retryAfter){$('market-status').textContent='Лимит запросов. Повторите через '+Math.ceil(Math.max(30000-(performance.now()-lastAttempt),retryAfter-performance.now())/1000)+' сек.';return;}
    busy=true;lastAttempt=performance.now();$('market-refresh').disabled=true;$('history-refresh').disabled=true;
    $('market-status').textContent='Запрашиваем CoinGecko…';
    const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),10000);
    try {
      const params=new URLSearchParams({ids:assets.map(a=>a[0]).join(','),vs_currencies:'usd',include_24hr_change:'true',include_last_updated_at:'true'});
      const response=await fetch('https://api.coingecko.com/api/v3/simple/price?'+params,{signal:controller.signal,credentials:'omit',cache:'no-store',redirect:'error',referrerPolicy:'no-referrer'});
      if(response.status===429) {
        const raw=response.headers.get('Retry-After');
        const seconds=raw && /^\d+$/.test(raw)?Number(raw):60;
        retryAfter=performance.now()+Math.max(60,Math.min(3600,seconds))*1000;
      }
      if(!response.ok)throw Error('HTTP '+response.status);
      const data=await response.json(),next=new Map();
      for(const [id] of assets){
        const q=data?.[id],at=q?.last_updated_at*1000;
        if(typeof q?.usd!=='number'||!Number.isFinite(q.usd)||q.usd<=0||q.usd>1e12||!Number.isSafeInteger(q.last_updated_at)||at<=0||at>Date.now()+30000)continue;
        const change=typeof q.usd_24h_change==='number'&&Number.isFinite(q.usd_24h_change)?q.usd_24h_change:null;
        const previous=quotes.get(id);
        if(previous && previous.at>at)continue;
        next.set(id,{price:q.usd,change,at});
      }
      if(!next.size)throw Error('No usable quotes');
      for(const [id,previous] of quotes)if(!next.has(id))next.set(id,{...previous,missing:true});
      quotes=next;failed=false;retryAfter=0;
    }catch{
      failed=true;$('market-status').textContent='Источник недоступен. Сохранённые в этой вкладке котировки помечены устаревшими. Повторите позже.';
    }finally{
      clearTimeout(timer);busy=false;$('market-refresh').disabled=false;$('history-refresh').disabled=false;render();updateStatus();
    }
  }
  for(const id of ['market-search','favorites-only','market-sort','convert-asset','convert-amount']) {
    $(id).disabled=false;
    $(id).addEventListener(id==='market-search'||id==='convert-amount'?'input':'change',render);
  }
  for(const [id,symbol] of assets){const option=node('option',symbol);option.value=id;$('convert-asset').append(option);}
  for(const [id,symbol] of assets){const option=node('option',symbol);option.value=id;$('local-asset').append(option);}
  for(const id of ['local-asset','local-quantity','local-cost','local-save','local-clear'])$(id).disabled=false;
  $('local-portfolio-form').addEventListener('submit',event=>{
    event.preventDefault();
    const id=$('local-asset').value,quantity=$('local-quantity').value.trim(),cost=$('local-cost').value.trim();
    if(!assets.some(a=>a[0]===id)||!validAmount(quantity)||!validAmount(cost,true)){
      $('local-portfolio-status').textContent='Проверь количество и цену: до 1 млрд, не более 8 знаков после точки.';return;
    }
    positions.set(id,{quantity,cost});savePositions();renderPortfolio();
  });
  $('local-clear').addEventListener('click',()=>{
    if(!positions.size||!window.confirm('Удалить все локальные позиции B2W?'))return;
    positions.clear();savePositions();renderPortfolio();
  });
  for(const [id,symbol] of assets){const option=node('option',symbol);option.value=id;$('history-asset').append(option);}
  for(const id of ['history-asset','history-days']){$(id).disabled=false;$(id).addEventListener('change',selectHistory);}
  $('history-refresh').disabled=false;$('history-refresh').addEventListener('click',refreshHistory);
  $('market-refresh').disabled=false;$('market-refresh').addEventListener('click',refresh);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden){render();updateStatus();}});
  setInterval(()=>{if(quotes.size&&!document.hidden){render();updateStatus();}},15000);
  render();
})();
