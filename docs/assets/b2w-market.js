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
  let favorites = new Set(), quotes = new Map(), lastAttempt = 0, busy = false, failed = false;
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey)||'[]');
    if(Array.isArray(saved)) favorites = new Set(saved.filter(id=>assets.some(a=>a[0]===id)));
  } catch {}
  const fresh = q => q && q.at <= Date.now()+30000 && Date.now()-q.at <= 300000;
  function node(tag,value,cls) {
    const n = document.createElement(tag); n.textContent = value;
    if(cls) n.className=cls; return n;
  }
  function render() {
    const query = $('market-search').value.trim().toLowerCase();
    let list = assets.filter(a=>(!$('favorites-only').checked||favorites.has(a[0])) && a.join(' ').toLowerCase().includes(query));
    if($('market-sort').value==='change') list.sort((a,b)=>(quotes.get(b[0])?.change??-Infinity)-(quotes.get(a[0])?.change??-Infinity));
    if($('market-sort').value==='name') list.sort((a,b)=>a[2].localeCompare(b[2]));
    const rows=$('market-rows'); rows.replaceChildren();
    if(!list.length){const tr=document.createElement('tr'),td=node('td','Ничего не найдено.');td.colSpan=5;tr.append(td);rows.append(tr);}
    for(const [id,symbol,name] of list) {
      const q=quotes.get(id),tr=document.createElement('tr');
      const label=document.createElement('th');label.scope='row';
      label.append(node('strong',symbol),node('span',name,'asset-name'));
      const change=q?.change;
      const price=node('td',q?money.format(q.price):'—');
      const changeCell=node('td',Number.isFinite(change)?percent.format(change)+'%':'—',Number.isFinite(change)?(change<0?'negative':'positive'):'');
      const stamp=node('td',q?(fresh(q)&&!failed?'Свежая':'Устаревшая'):'Нет данных','quote-state');
      if(q) stamp.append(node('small',new Date(q.at).toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'})));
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
    convert();
  }
  function convert() {
    const q=quotes.get($('convert-asset').value),raw=$('convert-amount').value;
    const amount=Number(raw);
    $('convert-result').textContent=!raw||!Number.isFinite(amount)||amount<0||amount>1e9?'Введите количество от 0 до 1 млрд.':
      !fresh(q)||failed?'Нужна свежая котировка.':money.format(amount*q.price);
  }
  async function refresh() {
    if(busy)return;
    if(Date.now()-lastAttempt<30000){$('market-status').textContent='Подождите 30 секунд между запросами.';return;}
    busy=true;lastAttempt=Date.now();$('market-refresh').disabled=true;
    $('market-status').textContent='Запрашиваем CoinGecko…';
    const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),10000);
    try {
      const params=new URLSearchParams({ids:assets.map(a=>a[0]).join(','),vs_currencies:'usd',include_24hr_change:'true',include_last_updated_at:'true'});
      const response=await fetch('https://api.coingecko.com/api/v3/simple/price?'+params,{signal:controller.signal,credentials:'omit',cache:'no-store',redirect:'error',referrerPolicy:'no-referrer'});
      if(!response.ok)throw Error('HTTP '+response.status);
      const data=await response.json(),next=new Map();
      for(const [id] of assets){
        const q=data?.[id],at=q?.last_updated_at*1000;
        if(typeof q?.usd!=='number'||!Number.isFinite(q.usd)||q.usd<=0||q.usd>1e12||!Number.isSafeInteger(q.last_updated_at)||at<=0||at>Date.now()+30000)continue;
        const change=typeof q.usd_24h_change==='number'&&Number.isFinite(q.usd_24h_change)?q.usd_24h_change:null;
        next.set(id,{price:q.usd,change,at});
      }
      if(!next.size)throw Error('No usable quotes');
      quotes=next;failed=false;
      $('market-status').textContent='CoinGecko · свежие котировки: '+[...quotes.values()].filter(fresh).length+' из '+assets.length+'. Обновление вручную.';
    }catch{
      failed=true;$('market-status').textContent='Источник недоступен. Сохранённые в этой вкладке котировки помечены устаревшими. Повторите позже.';
    }finally{
      clearTimeout(timer);busy=false;$('market-refresh').disabled=false;render();
    }
  }
  for(const id of ['market-search','favorites-only','market-sort','convert-asset','convert-amount']) {
    $(id).disabled=false;
    $(id).addEventListener(id==='market-search'||id==='convert-amount'?'input':'change',render);
  }
  for(const [id,symbol] of assets){const option=node('option',symbol);option.value=id;$('convert-asset').append(option);}
  $('market-refresh').disabled=false;$('market-refresh').addEventListener('click',refresh);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)render();});
  setInterval(()=>{if(quotes.size&&!document.hidden)render();},60000);
  render();
})();
