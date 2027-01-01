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
  let autoDue=Infinity;
  let renderedFreshness='';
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
  const workspaceKey='b2w-workspace-v1';
  let workspacePreview=null, fileGeneration=0, workspaceRaw=null, workspaceInvalid=false;
  function snapshot(){
    return {version:1,favorites:[...favorites],positions:[...positions].map(([id,row])=>({id,...row})),
      alerts:localAlerts.map(({id,asset,direction,threshold,hit})=>({id,asset,direction,threshold,hit}))};
  }
  const supported=id=>assets.some(a=>a[0]===id);
  function validateWorkspace(data){
    if(!data||data.version!==1||!Array.isArray(data.favorites)||!Array.isArray(data.positions)||!Array.isArray(data.alerts)
      ||data.favorites.length>assets.length||data.positions.length>assets.length||data.alerts.length>20)throw Error('Неподдерживаемый формат копии.');
    const fav=new Set(),pos=new Map(),rules=[],ids=new Set();
    for(const id of data.favorites){
      if(!supported(id)||fav.has(id))throw Error('Некорректное избранное.');
      fav.add(id);
    }
    for(const p of data.positions){
      if(!p||!supported(p.id)||pos.has(p.id)||!validAmount(p.quantity)||!validAmount(p.cost,true))throw Error('Некорректная позиция.');
      pos.set(p.id,{quantity:p.quantity,cost:p.cost});
    }
    for(const a of data.alerts){
      if(!a||typeof a.id!=='string'||!/^\d{1,16}-\d{1,10}$/.test(a.id)||ids.has(a.id)
        ||!supported(a.asset)||!['above','below'].includes(a.direction)||!validAmount(a.threshold))throw Error('Некорректное ценовое правило.');
      let hit=null;
      if(a.hit!==null){
        if(!a.hit||!Number.isSafeInteger(a.hit.at)||a.hit.at<=0||a.hit.at>8640000000000000
          ||typeof a.hit.price!=='number'||!Number.isFinite(a.hit.price)||a.hit.price<=0||a.hit.price>1e12
          ||!(a.direction==='above'?a.hit.price>=Number(a.threshold):a.hit.price<=Number(a.threshold)))throw Error('Некорректное событие сигнала.');
        hit={at:a.hit.at,price:a.hit.price};
      }
      ids.add(a.id);rules.push({id:a.id,asset:a.asset,direction:a.direction,threshold:a.threshold,hit,baseline:null});
    }
    return {fav,pos,rules};
  }
  function adoptWorkspace(state,preserveBaseline=false){
    if(preserveBaseline){
      const previous=new Map(localAlerts.map(a=>[a.id,a]));
      for(const rule of state.rules){
        const old=previous.get(rule.id);
        if(old&&!old.hit&&!rule.hit&&old.asset===rule.asset&&old.direction===rule.direction&&old.threshold===rule.threshold)
          rule.baseline=old.baseline;
      }
    }
    favorites=state.fav;
    positions.clear();for(const [id,p] of state.pos)positions.set(id,p);
    localAlerts=state.rules;
  }
  function readWorkspace(raw){
    workspaceRaw=raw;
    try{
      adoptWorkspace(raw===null?{fav:new Set(),pos:new Map(),rules:[]}:validateWorkspace(JSON.parse(raw)),true);
      workspaceInvalid=false;
    }catch{
      workspaceInvalid=true;
      $('workspace-status').textContent='Сохранённые данные повреждены. Скачай исходную копию перед восстановлением.';
    }
  }
  async function editWorkspace(change,statusId,message,recover=false){
    const expected=workspaceRaw,status=$(statusId);
    if(!navigator.locks?.request){
      status.textContent='Без безопасной блокировки хранилища изменения недоступны. Используй современный браузер через HTTPS.';
      return false;
    }
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),5000);
    try{
      return await navigator.locks.request(workspaceKey,{signal:controller.signal},()=>{
        const actual=localStorage.getItem(workspaceKey);
        if(actual!==expected){
          readWorkspace(actual);discardPreview();render();
          status.textContent='Данные изменились в другой вкладке. Повтори действие после проверки.';
          return false;
        }
        if(workspaceInvalid&&!recover){
          status.textContent='Запись заблокирована: сначала скачай исходную копию и восстанови данные.';
          return false;
        }
        const before={fav:new Set(favorites),pos:new Map(positions),rules:localAlerts.map(a=>({...a}))};
        try{
          change();
          const next=JSON.stringify(snapshot());
          validateWorkspace(JSON.parse(next));
          localStorage.setItem(workspaceKey,next);
          workspaceRaw=next;workspaceInvalid=false;
        }catch(err){
          adoptWorkspace(before);render();
          status.textContent='Изменение не сохранено. Предыдущие данные сохранены; проверь хранилище и повтори.';
          return false;
        }
        // Legacy cleanup is best-effort only after the canonical snapshot is durable.
        for(const key of [storageKey,portfolioKey,alertKey]){
          try{localStorage.removeItem(key);}catch{}
        }
        render();status.textContent=message+' Сохранено в браузере.';
        return true;
      });
    }catch{
      status.textContent='Хранилище занято или недоступно. Изменение не сохранено. Повтори позже.';
      return false;
    }finally{clearTimeout(timer);}
  }
  function discardPreview(){
    ++fileGeneration;workspacePreview=null;$('workspace-preview').hidden=true;
    $('workspace-apply').disabled=true;$('workspace-file').value='';
  }
  function initWorkspace(){
    try{
      const raw=localStorage.getItem(workspaceKey);
      if(raw!==null)readWorkspace(raw);
      else if(favorites.size||positions.size||localAlerts.length)
        void editWorkspace(()=>{},'workspace-status','Старые записи перенесены.');
    }catch{
      workspaceInvalid=true;
      $('workspace-status').textContent='Хранилище недоступно. Изменения заблокированы.';
    }
    for(const id of ['workspace-export','workspace-clear','workspace-file'])$(id).disabled=false;
    $('workspace-export').addEventListener('click',()=>{
      const raw=workspaceInvalid&&workspaceRaw!==null?workspaceRaw:JSON.stringify(snapshot(),null,2);
      const blob=new Blob([raw],{type:'application/json'});
      const url=URL.createObjectURL(blob),link=node('a','');
      link.href=url;link.download=workspaceInvalid?'b2w-workspace-recovery.json':'b2w-workspace.json';document.body.append(link);link.click();link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
      $('workspace-status').textContent='Копия подготовлена. Храни файл приватно.';
    });
    $('workspace-file').addEventListener('change',async()=>{
      const file=$('workspace-file').files[0],ticket=++fileGeneration;
      workspacePreview=null;$('workspace-preview').hidden=true;$('workspace-apply').disabled=true;
      if(!file)return;
      try{
        if(file.size>32768)throw Error('Размер копии не должен превышать 32 КБ.');
        const raw=await file.text();
        if(ticket!==fileGeneration)return;
        workspacePreview=validateWorkspace(JSON.parse(raw));
        $('workspace-summary').textContent='Избранное: '+workspacePreview.fav.size+' · позиции: '+workspacePreview.pos.size+' · правила: '+workspacePreview.rules.length+'.';
        $('workspace-preview').hidden=false;$('workspace-apply').disabled=false;
        $('workspace-status').textContent='Проверь состав копии перед заменой.';
      }catch(err){
        if(ticket!==fileGeneration)return;
        $('workspace-status').textContent='Импорт отклонён: '+(err instanceof SyntaxError?'некорректный JSON.':err.message);
      }
    });
    $('workspace-cancel').addEventListener('click',()=>{discardPreview();$('workspace-status').textContent='Импорт отменён.';});
    $('workspace-apply').addEventListener('click',()=>{
      if(!workspacePreview)return;
      const preview=workspacePreview;
      void editWorkspace(()=>{adoptWorkspace(preview);discardPreview();},'workspace-status','Рабочая копия восстановлена.',true);
    });
    $('workspace-clear').addEventListener('click',()=>{
      if(!window.confirm('Удалить избранное, портфель и все локальные ценовые правила B2W?'))return;
      void editWorkspace(()=>{favorites.clear();positions.clear();localAlerts=[];discardPreview();},'workspace-status','Локальные записи очищены.',true);
    });
    window.addEventListener('storage',event=>{
      if(event.key!==workspaceKey&&event.key!==null)return;
      try{
        const raw=localStorage.getItem(workspaceKey);
        readWorkspace(raw);discardPreview();render();
        if(!workspaceInvalid)$('workspace-status').textContent='Рабочая копия обновлена из другой вкладки.';
      }catch{$('workspace-status').textContent='Не удалось прочитать изменение другой вкладки.';}
    });
  }
  const savePositions=change=>editWorkspace(change,'local-portfolio-status','Позиции обновлены.');
  const livePrices=new Map();
  const idsBySymbol=new Map(assets.map(([id,symbol])=>[symbol,id]));
  const clock=new Intl.DateTimeFormat('ru-RU',{hour:'2-digit',minute:'2-digit',second:'2-digit',timeZone:'UTC'});
  const dayStamp=new Intl.DateTimeFormat('ru-RU',{day:'2-digit',month:'2-digit',timeZone:'UTC'});
  const cash=new Intl.NumberFormat('ru-RU',{style:'currency',currency:'USD',maximumFractionDigits:2});
  const compactCash=n=>n!==0&&Math.abs(n)<.01?money.format(n):cash.format(n);
  let kraken=false,stopTrades,feedState='',dirty=false,noticeTimer;
  const equity=[];
  let historyPacket=null,dayMode=true;
  document.addEventListener('b2w:history',e=>{
    historyPacket=e.detail;
    dirty=true;
  });
  $('equity-day').onclick=()=>{dayMode=true;renderPortfolio(true);};
  $('equity-session').onclick=()=>{dayMode=false;renderPortfolio(true);};
  function dayCurve(total,now){
    if(!historyPacket||now-historyPacket.packet.seen>300000)return null;
    const {packet,step}=historyPacket;
    const size=86400000/step;
    const rows=assets.filter(([id])=>positions.has(id)).map(([id,symbol])=>({
      qty:Number(positions.get(id).quantity),bars:packet.result[symbol].slice(-size)
    }));
    const points=Array.from({length:size},(_,i)=>({
      at:packet.end-(size-i)*step,
      total:rows.reduce((sum,row)=>sum+row.qty*(i?row.bars[i-1][3]:row.bars[0][0]),0)
    }));
    points.push({at:now,total});
    return points;
  }
  let composition='';
  function personalPrice(id){
    if(!kraken){
      const q=quotes.get(id);
      return fresh(q)?q:null;
    }
    const q=livePrices.get(id);
    return q&&q.at<=Date.now()+30000&&Date.now()-q.at<=300000?q:null;
  }
  function display(el,text){
    if(el.textContent!==text)el.textContent=text;
  }
  let curve=[],pointer=null;
  const graph=$('equity-view'),readout=$('equity-readout');
  function probe(){
    if(pointer===null||curve.length<2){readout.hidden=true;return;}
    const at=curve[0].at+pointer*(curve.at(-1).at-curve[0].at);
    const point=curve.reduce((a,b)=>Math.abs(a.at-at)<=Math.abs(b.at-at)?a:b);
    readout.hidden=false;
    graph.style.setProperty('--probe',pointer*100+'%');
    readout.textContent=clock.format(point.at)+' · '+compactCash(point.total);
    readout.style.left=Math.max(0,Math.min(graph.clientWidth-readout.offsetWidth,pointer*graph.clientWidth-readout.offsetWidth/2))+'px';
  }
  graph.onpointermove=e=>{
    const rect=graph.getBoundingClientRect();
    pointer=Math.max(0,Math.min(1,(e.clientX-rect.left)/rect.width));
    probe();
  };
  graph.onpointerleave=graph.onpointercancel=()=>{pointer=null;probe();};
  function drawEquity(total){
    const signature=JSON.stringify([...positions]);
    if(signature!==composition||!total||!kraken)equity.length=0;
    composition=signature;
    $('equity').hidden=!total||!kraken;
    if($('equity').hidden)return;
    const now=Date.now();
    const previous=equity.at(-1);
    if(!previous||now-previous.at>=1000)equity.push({at:now,total});
    else if(equity.length>1)previous.total=total;
    // Keep the entire session, gradually reducing the resolution of older points.
    if(equity.length>480)equity.splice(0,320,...equity.slice(0,320).filter((_,i)=>i%2===0));
    const day=dayCurve(total,now);
    const points=dayMode&&day?day:equity;
    $('equity-day').disabled=!day;
    $('equity-day').setAttribute('aria-pressed',String(points===day));
    $('equity-session').setAttribute('aria-pressed',String(points===equity));
    $('equity-hint').textContent=points===day?'Текущий состав':'С начала сессии';
    $('equity-plot').setAttribute('aria-label',points===day?'Стоимость текущего состава за последние сутки':'Стоимость с начала сессии');
    curve=points;probe();
    const first=points[0];
    const values=points.map(item=>item.total);
    const lo=Math.min(...values),hi=Math.max(...values);
    const y=v=>hi===lo?46:84-76*(v-lo)/(hi-lo);
    const tail=Math.max(1,points.at(-1).at-first.at);
    const d='M'+points.map(point=>(4+492*(point.at-first.at)/tail).toFixed(2)+' '+y(point.total).toFixed(2)).join('L');
    $('equity').dataset.trend=total<first.total?'down':'up';
    $('capital-line').setAttribute('d',d);
    $('capital-area').setAttribute('d',points.length>1?d+'V92H4Z':'');
    $('capital-dot').setAttribute('cx',points.length>1?496:4);
    $('capital-dot').setAttribute('cy',y(points.at(-1).total));
    $('session-return').textContent=percent.format(100*(total/first.total-1))+'%';
    $('session-from').textContent=(points===day?dayStamp.format(first.at)+' · ':'')+clock.format(first.at);
    $('session-to').textContent=clock.format(now)+' UTC';
  }
  const coinMap=[];
  document.dispatchEvent(new CustomEvent('b2w:assets',{detail:coinMap}));
  function tickerButton(label,symbol){
    const button=node('button',symbol,'position-link');
    button.type='button';
    button.title='К графику '+symbol;
    const asset=coinMap.find(c=>c.symbol===symbol);
    if(asset)button.insertAdjacentHTML('afterbegin',asset.icon);
    button.onclick=()=>document.dispatchEvent(new CustomEvent('b2w:search',{detail:symbol}));
    label.replaceChildren(button);
  }
  function labelCells(rows,tr){
    const headers=rows.closest('table').tHead.rows[0].cells;
    for(let i=1;i<tr.cells.length-1;i++)tr.cells[i].dataset.label=headers[i].textContent;
  }
  function priceCell(tr,index,text,sign){
    const cell=tr.cells[index];
    display(cell,text);
    cell.className=sign>0?'positive':sign<0?'negative':'';
  }
  function renderPortfolio(pricesOnly=false) {
    const rows=$('local-portfolio-rows');
    const focused=rows.contains(document.activeElement)?document.activeElement.getAttribute('aria-label'):null;
    if(!pricesOnly)rows.replaceChildren();
    let total=0,pnl=0,basis=0,complete=true;
    const allocation=[];
    for(const [id,symbol] of assets) {
      const position=positions.get(id);
      if(!position)continue;
      const quote=personalPrice(id),quantity=Number(position.quantity),cost=Number(position.cost);
      const value=quote?quantity*quote.price:null;
      const result=value===null?null:value-quantity*cost;
      basis+=quantity*cost;
      if(value===null)complete=false;else{total+=value;pnl+=result;allocation.push({id,symbol,value});}
      if(pricesOnly){
        const tr=rows.querySelector('[data-id="'+id+'"]');
        if(tr)updateHolding(tr,quote,value,result);
        continue;
      }
      const tr=document.createElement('tr'),label=node('th',symbol);label.scope='row';
      tr.dataset.id=id;
      tickerButton(label,symbol);
      const cell=document.createElement('td'),remove=node('button','Удалить','portfolio-remove');
      remove.type='button';remove.setAttribute('aria-label','Удалить '+symbol+' из портфеля');
      remove.addEventListener('click',()=>{
        void savePositions(()=>positions.delete(id)).then(()=>$('local-asset').focus());
      });
      const edit=node('button','Редактировать','portfolio-remove');
      edit.type='button';edit.setAttribute('aria-label','Редактировать '+symbol+' в портфеле');
      edit.addEventListener('click',()=>{
        $('local-asset').value=id;$('local-quantity').value=position.quantity;$('local-cost').value=position.cost;
        $('local-quantity').focus();
      });
      cell.append(edit,remove);
      tr.append(label,node('td',position.quantity),node('td',money.format(cost)),node('td',''),node('td',''),node('td',''),cell);
      updateHolding(tr,quote,value,result);
      labelCells(rows,tr);
      rows.append(tr);
    }
    function updateHolding(tr,quote,value,result){
      priceCell(tr,3,quote?money.format(quote.price):'—');
      priceCell(tr,4,value===null?'—':compactCash(value));
      priceCell(tr,5,result===null?'—':compactCash(result),result);
    }
    if(!positions.size&&!pricesOnly){const tr=document.createElement('tr'),td=node('td','Добавь первую позицию.');td.colSpan=7;tr.append(td);rows.append(tr);}
    drawEquity(positions.size&&complete?total:null);
    display($('local-total'),positions.size&&complete?compactCash(total):'—');
    display($('local-pnl'),positions.size&&complete?compactCash(pnl):'—');
    $('local-pnl').dataset.sign=positions.size&&complete?(pnl>0?'positive':pnl<0?'negative':'neutral'):'neutral';
    display($('local-basis'),positions.size?compactCash(basis):'—');
    display($('local-return'),positions.size&&complete&&basis>0?percent.format(pnl/basis*100)+'%':'—');
    $('local-return').dataset.sign=$('local-pnl').dataset.sign;
    renderAllocation(allocation,complete,total);
    const note=$('local-valuation-note');
    note.hidden=complete;
    display(note,complete?'':'Итог скрыт до получения свежих цен всех позиций.');
    if(!pricesOnly&&focused)[...rows.querySelectorAll('button')].find(b=>b.getAttribute('aria-label')===focused)?.focus();
  }
  function renderAllocation(allocation,complete,total){
    const bar=$('allocation-bar'),legend=$('allocation-legend');
    bar.replaceChildren();legend.replaceChildren();
    const ready=complete&&allocation.length>0&&total>0;
    $('allocation-data').hidden=!ready;
    $('allocation-note').textContent=!positions.size?'Добавь активы, чтобы увидеть их доли.':ready?'Доли по текущей стоимости, не по себестоимости.':'Структура скрыта: нужны свежие цены всех позиций.';
    if(!ready)return;
    allocation.sort((a,b)=>b.value-a.value);
    const arcs=[];
    let start=0;
    for(const item of allocation){
      const share=item.value/total*100,index=assets.findIndex(a=>a[0]===item.id);
      const segment=node('span','','allocation-segment');
      segment.dataset.asset=String(index);segment.style.flexGrow=String(share);bar.append(segment);
      const li=node('li',''),swatch=node('span','','allocation-swatch');
      swatch.dataset.asset=String(index);swatch.setAttribute('aria-hidden','true');
      const name=node('strong',item.symbol),value=node('span',compactCash(item.value)),ratio=node('span',new Intl.NumberFormat('ru-RU',{maximumFractionDigits:2}).format(share)+'%','allocation-ratio');
      li.append(swatch,name,value,ratio);legend.append(li);
      const end=start+share;
      arcs.push('var(--coin-'+index+') '+start+'% '+end+'%');
      start=end;
    }
    $('ring').style.background='conic-gradient('+arcs.join(',')+')';
    $('ring-count').textContent=String(allocation.length);
  }
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey)||'[]');
    if(Array.isArray(saved)) favorites = new Set(saved.filter(id=>assets.some(a=>a[0]===id)));
  } catch {}
  const fresh = q => Boolean(q && !failed && !q.missing && q.at <= Date.now()+30000 && Date.now()-q.at <= 300000);
  const changes = id => fresh(quotes.get(id)) ? quotes.get(id).change : null;
  function updateStatus() {
    if (busy || failed || !quotes.size) return;
    const status='CoinGecko · свежие котировки: '+[...quotes.values()].filter(fresh).length+' из '+assets.length+'.';
    if($('market-status').textContent!==status)$('market-status').textContent=status;
  }
  function freshnessKey(){
    return assets.map(([id])=>fresh(quotes.get(id))?'1':'0').join('');
  }
  function node(tag,value,cls) {
    const n = document.createElement(tag); n.textContent = value;
    if(cls) n.className=cls; return n;
  }
  const alertKey='b2w-local-alerts-v1';
  let localAlerts=[];
  try {
    const saved=JSON.parse(localStorage.getItem(alertKey)||'[]');
    if(Array.isArray(saved)) {
      const seen=new Set();
      for(const a of saved.slice(0,20)) {
        if(!a||typeof a.id!=='string'||!/^\d{1,16}-\d{1,10}$/.test(a.id)||seen.has(a.id)
          ||!assets.some(x=>x[0]===a.asset)||!['above','below'].includes(a.direction)
          ||!validAmount(a.threshold))continue;
        seen.add(a.id);
        const hit=a.hit&&Number.isSafeInteger(a.hit.at)&&a.hit.at>0&&a.hit.at<=8640000000000000
          &&typeof a.hit.price==='number'&&Number.isFinite(a.hit.price)&&a.hit.price>0&&a.hit.price<=1e12
          &&(a.direction==='above'?a.hit.price>=Number(a.threshold):a.hit.price<=Number(a.threshold))
          ?{at:a.hit.at,price:a.hit.price}:null;
        localAlerts.push({id:a.id,asset:a.asset,direction:a.direction,threshold:a.threshold,hit,baseline:null});
      }
    }
  }catch{}
  const saveAlerts=(change,message)=>editWorkspace(change,'local-alert-status',message);
  const onSide=(a,price)=>a.direction==='above'?price>=Number(a.threshold):price<=Number(a.threshold);
  function baselineFor(a) {
    const q=personalPrice(a.asset);
    return q?{at:q.at,side:onSide(a,q.price)}:null;
  }
  async function checkAlerts() {
    if(kraken)return;
    const hits=[];
    for(const a of localAlerts){
      if(a.hit)continue;
      const q=quotes.get(a.asset);
      if(!fresh(q)){a.baseline=null;continue;}
      const side=onSide(a,q.price),prev=a.baseline&&a.baseline.at<=Date.now()+30000?a.baseline:null;
      if(prev&&q.at<=prev.at)continue;
      if(prev&&!prev.side&&side&&q.at-prev.at<=300000){
        hits.push({id:a.id,hit:{at:q.at,price:q.price}});
      }else a.baseline={at:q.at,side};
    }
    if(hits.length)await saveAlerts(()=>{
      for(const event of hits){
        const rule=localAlerts.find(a=>a.id===event.id);
        if(rule&&!rule.hit){rule.hit=event.hit;rule.baseline=null;}
      }
    },'Новые пересечения: '+hits.length+'.');
  }
  function renderAlerts(pricesOnly=false){
    const rows=$('local-alert-rows');
    const focused=rows.contains(document.activeElement)?document.activeElement.getAttribute('aria-label'):null;
    if(!pricesOnly)rows.replaceChildren();
    let nearest=null;
    const count=localAlerts.filter(a=>a.hit).length;
    display($('watch-count'),'Активны · '+(localAlerts.length-count));
    display($('hit-count'),'Сработали · '+count);
    for(const [index,a] of localAlerts.entries()){
      const symbol=assets.find(x=>x[0]===a.asset)[1];
      const q=personalPrice(a.asset);
      const distance=q?100*(Number(a.threshold)/q.price-1):null;
      if(q&&!a.hit&&!onSide(a,q.price)&&(!nearest||Math.abs(distance)<Math.abs(nearest.distance)))nearest={symbol,distance};
      if(pricesOnly){
        if(rows.rows[index])updateRule(rows.rows[index],a,q,distance);
        continue;
      }
      const tr=document.createElement('tr'),label=node('th',symbol);label.scope='row';
      const cell=document.createElement('td');
      const description=symbol+' '+(a.direction==='above'?'выше ':'ниже ')+a.threshold+' ('+a.id+')';
      if(a.hit){
        const rearm=node('button','Повторить','portfolio-remove');
        rearm.type='button';rearm.setAttribute('aria-label','Повторить '+description);
        rearm.addEventListener('click',()=>{
          void saveAlerts(()=>{const rule=localAlerts.find(x=>x.id===a.id);if(rule){rule.hit=null;rule.baseline=baselineFor(rule);}},'Правило снова активно.').then(()=>$('local-alert-asset').focus());
        });cell.append(rearm);
      }
      const remove=node('button','Удалить','portfolio-remove');
      remove.type='button';remove.setAttribute('aria-label','Удалить правило '+description);
      remove.addEventListener('click',()=>{
        void saveAlerts(()=>{localAlerts=localAlerts.filter(x=>x.id!==a.id);},'Правило удалено.').then(()=>$('local-alert-asset').focus());
      });cell.append(remove);
      tickerButton(label,symbol);
      tr.append(label,node('td',(a.direction==='above'?'≥ ':'≤ ')+money.format(Number(a.threshold))),
        node('td',''),node('td',''),node('td',''),
        node('td',a.hit?money.format(a.hit.price)+' · '+new Date(a.hit.at).toLocaleString('ru-RU'):'—'),cell);
      updateRule(tr,a,q,distance);
      labelCells(rows,tr);
      rows.append(tr);
    }
    function updateRule(tr,a,q,distance){
      priceCell(tr,2,q?money.format(q.price):'—');
      priceCell(tr,3,!q||a.hit?'—':percent.format(distance)+'%',a.hit?0:distance);
      tr.dataset.state=a.hit?'hit':a.baseline&&q?'watch':'waiting';
      display(tr.cells[4],a.hit?(a.hit.at>Date.now()+30000?'Сработало · проверь часы':'Сработало'):a.baseline&&q?'Ожидает пересечения':'Ожидает наблюдения');
    }
    display($('nearest'),nearest?'Ближе всего · '+nearest.symbol+' '+percent.format(nearest.distance)+'%':'');
    const nav=document.querySelector('#rail a[href="#local-alerts"]');
    nav.dataset.hits=count||'';
    if(!localAlerts.length&&!pricesOnly){const tr=document.createElement('tr'),td=node('td','Нет ценовых правил.');td.colSpan=7;tr.append(td);rows.append(tr);}
    if(!pricesOnly&&focused)[...rows.querySelectorAll('button')].find(b=>b.getAttribute('aria-label')===focused)?.focus();
  }
  function render() {
    renderedFreshness=freshnessKey();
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
      const label=document.createElement('th');label.scope='row';label.dataset.ticker=symbol;
      const chartLink=node('button',symbol,'market-asset-link');chartLink.type='button';
      chartLink.setAttribute('aria-label','Открыть график '+symbol);
      chartLink.addEventListener('click',()=>{
        $('history-asset').value=id;selectHistory();
        $('history-asset').focus();
      });
      label.append(chartLink,node('span',name,'asset-name'));
      const change=changes(id);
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
        void editWorkspace(()=>{if(favorites.has(id))favorites.delete(id);else favorites.add(id);},'workspace-status','Избранное обновлено.');
        const replacement=[...rows.querySelectorAll('button')].find(b=>b.getAttribute('aria-label')===symbol+' в избранном');
        (replacement||$('favorites-only')).focus();
      });
      cell.append(star);tr.append(label,price,changeCell,stamp,cell);rows.append(tr);
    }
    if(focusLabel) [...rows.querySelectorAll('button')].find(b=>b.getAttribute('aria-label')===focusLabel)?.focus();
    convert();
    renderPortfolio();
    renderAlerts();
    updatePresets();
    document.dispatchEvent(new CustomEvent('b2w:levels',{detail:{
      holdings:new Map(positions),
      alerts:localAlerts.filter(a=>!a.hit).map(({asset,threshold,direction})=>({asset,threshold,direction}))
    }}));
  }
  function convert() {
    const q=quotes.get($('convert-asset').value),raw=$('convert-amount').value;
    const amount=Number(raw);
    $('convert-result').textContent=!raw||!Number.isFinite(amount)||amount<0||amount>1e9?'Введите количество от 0 до 1 млрд.':
      !fresh(q)||failed?'Нужна свежая котировка.':money.format(amount*q.price);
  }
  let historyBusy=false;
  const historyCache=new Map();
  let displayedHistory=null;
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
    displayedHistory={points,coords,id,days};
    $('history-point').max=String(points.length-1);
    $('history-point').value=String(points.length-1);
    inspectHistory(points.length-1);
    const line=coords.map(p=>p.map(n=>n.toFixed(2)).join(',')).join(' ');
    $('history-line').setAttribute('points',line);
    $('history-fill').setAttribute('d','M12 200 L'+line.replaceAll(' ',' L')+' L628 200 Z');
    const change=(last[1]-first[1])/first[1]*100;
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
    $('history-status').textContent=symbol+' · CoinGecko · '+points.length+' точек · местное время. Последнее наблюдение: '+new Date(last[0]).toLocaleString('ru-RU')+'.';
  }
  function inspectHistory(index){
    if(!displayedHistory)return;
    const {points,coords}=displayedHistory;
    const i=Math.max(0,Math.min(points.length-1,Math.round(index)));
    if(!Number.isFinite(i))return;
    const [at,price]=points[i],[x,y]=coords[i];
    $('history-point').value=String(i);
    for(const attr of ['x1','x2'])$('history-cursor').setAttribute(attr,String(x));
    $('history-dot').setAttribute('cx',String(x));$('history-dot').setAttribute('cy',String(y));
    const label=new Date(at).toLocaleString('ru-RU')+' · '+money.format(price);
    $('history-point-value').textContent=label;
    $('history-point').setAttribute('aria-valuetext',label);
  }
  $('history-point').addEventListener('input',()=>inspectHistory(Number($('history-point').value)));
  $('history-chart').addEventListener('pointermove',event=>{
    if(event.pointerType!=='mouse'||!displayedHistory)return;
    const matrix=$('history-chart').getScreenCTM();
    if(!matrix)return;
    const x=new DOMPoint(event.clientX,event.clientY).matrixTransform(matrix.inverse()).x;
    const coords=displayedHistory.coords;
    let low=0,high=coords.length-1;
    while(low<high){const mid=(low+high)>>1;if(coords[mid][0]<x)low=mid+1;else high=mid;}
    inspectHistory(low>0&&Math.abs(coords[low-1][0]-x)<Math.abs(coords[low][0]-x)?low-1:low);
  });
  $('history-export').addEventListener('click',()=>{
    if(!displayedHistory||$('history-data').hidden)return;
    const {points,id,days}=displayedHistory;
    const csv='timestamp_utc,price_usd\r\n'+points.map(([at,price])=>new Date(at).toISOString()+','+String(price)).join('\r\n')+'\r\n';
    const url=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'})),link=node('a','');
    link.href=url;link.download='b2w-'+id+'-'+days+'d.csv';document.body.append(link);link.click();link.remove();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  });
  function selectHistory() {
    displayedHistory=null;
    $('history-data').hidden=true;
    const [id,days]=historySelection(),entry=historyCache.get(id+':'+days);
    if(entry&&performance.now()-entry.loaded<300000)showHistory(entry.points,id,days);
    else $('history-status').textContent='Нажми «Загрузить график», чтобы запросить историю.';
  }
  async function boundedJson(response,maxBytes){
    if(!response.body)throw Error('Missing response body');
    const reader=response.body.getReader(),decoder=new TextDecoder('utf-8',{fatal:true});
    let size=0,text='';
    try{
      while(true){
        const {done,value}=await reader.read();
        if(done)break;
        size+=value.byteLength;
        if(size>maxBytes)throw Error('Response too large');
        text+=decoder.decode(value,{stream:true});
      }
      return JSON.parse(text+decoder.decode());
    }catch(err){
      void reader.cancel().catch(()=>{});
      throw err;
    }finally{reader.releaseLock();}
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
    displayedHistory=null;$('history-data').hidden=true;$('history-status').textContent='Запрашиваем исторические цены…';
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),10000);
    try {
      const response=await fetch('https://api.coingecko.com/api/v3/coins/'+id+'/market_chart?vs_currency=usd&days='+days,
        {signal:controller.signal,credentials:'omit',cache:'no-store',redirect:'error',referrerPolicy:'no-referrer'});
      if(response.status===429){
        const raw=response.headers.get('Retry-After'),seconds=raw&&/^\d+$/.test(raw)?Number(raw):60;
        retryAfter=performance.now()+Math.max(60,Math.min(3600,seconds))*1000;
      }
      if(!response.ok)throw Error('HTTP '+response.status);
      const data=await boundedJson(response,1048576),now=Date.now(),unique=new Map();
      if(!Array.isArray(data?.prices)||data.prices.length>10000)throw Error('Invalid history');
      for(const p of data.prices) {
        if(Array.isArray(p)&&Number.isSafeInteger(p[0])&&p[0]>=now-(days+1)*86400000&&p[0]<=now+30000
          &&typeof p[1]==='number'&&Number.isFinite(p[1])&&p[1]>=1e-12&&p[1]<=1e12){
          if(unique.has(p[0])&&unique.get(p[0])!==p[1])throw Error('Conflicting history observations');
          unique.set(p[0],p[1]);
        }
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
    busy=true;lastAttempt=performance.now();
    if($('market-auto').checked)autoDue=lastAttempt+60000;
    $('market-refresh').disabled=true;$('history-refresh').disabled=true;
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
      const data=await boundedJson(response,65536),next=new Map();
      // A corrected device clock must not leave an alert comparing against a future observation.
      const now=Date.now();
      if(!kraken)for(const rule of localAlerts){
        if(rule.baseline&&rule.baseline.at>now+30000)rule.baseline=null;
      }
      for(const [id] of assets){
        const q=data?.[id],at=q?.last_updated_at*1000;
        if(typeof q?.usd!=='number'||!Number.isFinite(q.usd)||q.usd<=0||q.usd>1e12||!Number.isSafeInteger(q.last_updated_at)||at<=0||at>Date.now()+30000)continue;
        const change=typeof q.usd_24h_change==='number'&&Number.isFinite(q.usd_24h_change)?q.usd_24h_change:null;
        const previous=quotes.get(id);
        if(previous && previous.at<=now+30000 && (previous.at>at || (previous.at===at && previous.price!==q.usd)))continue;
        next.set(id,{price:q.usd,change,at});
      }
      if(!next.size)throw Error('No usable quotes');
      for(const [id,previous] of quotes)if(!next.has(id))next.set(id,{...previous,missing:true});
      quotes=next;failed=false;retryAfter=0;await checkAlerts();
    }catch{
      failed=true;await checkAlerts();$('market-status').textContent='Источник недоступен. Сохранённые в этой вкладке котировки помечены устаревшими. Повторите позже.';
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
  async function submitEdit(form,save){
    const button=form.querySelector('button[type=submit]');
    if(button.disabled)return;
    button.disabled=true;
    try{
      if(await save())form.dispatchEvent(new Event('b2w:saved'));
    }finally{button.disabled=false;}
  }
  $('local-portfolio-form').addEventListener('submit',event=>{
    event.preventDefault();
    const id=$('local-asset').value,quantity=$('local-quantity').value.trim().replace(',','.'),cost=$('local-cost').value.trim().replace(',','.');
    if(!assets.some(a=>a[0]===id)||!validAmount(quantity)||!validAmount(cost,true)){
      $('local-portfolio-status').textContent='Проверь количество и цену: до 1 млрд, не более 8 знаков после точки.';return;
    }
    void submitEdit(event.currentTarget,()=>savePositions(()=>positions.set(id,{quantity,cost})));
  });
  $('local-clear').addEventListener('click',()=>{
    if(!positions.size||!window.confirm('Удалить все локальные позиции B2W?'))return;
    void savePositions(()=>positions.clear());
  });
  for(const [id,symbol] of assets){const option=node('option',symbol);option.value=id;$('history-asset').append(option);}
  for(const id of ['history-asset','history-days']){$(id).disabled=false;$(id).addEventListener('change',selectHistory);}
  $('history-refresh').disabled=false;$('history-refresh').addEventListener('click',refreshHistory);
  for(const [id,symbol] of assets){const option=node('option',symbol);option.value=id;$('local-alert-asset').append(option);}
  for(const id of ['local-alert-asset','local-alert-direction','local-alert-threshold','local-alert-add'])$(id).disabled=false;
  $('local-alert-form').addEventListener('submit',event=>{
    event.preventDefault();
    const asset=$('local-alert-asset').value,direction=$('local-alert-direction').value,threshold=$('local-alert-threshold').value.trim().replace(',','.');
    if(!assets.some(x=>x[0]===asset)||!['above','below'].includes(direction)||!validAmount(threshold)){
      $('local-alert-status').textContent='Укажи положительный порог до 1 млрд с точностью до 8 знаков.';return;
    }
    if(localAlerts.length>=20){$('local-alert-status').textContent='Достигнут лимит 20 правил.';return;}
    let id;do{id=Date.now()+'-'+Math.floor(Math.random()*1e9);}while(localAlerts.some(a=>a.id===id));
    const a={id,asset,direction,threshold,hit:null,baseline:null};
    a.baseline=baselineFor(a);void submitEdit(event.currentTarget,()=>saveAlerts(()=>localAlerts.push(a),'Правило создано.'));
  });
  $('market-refresh').disabled=false;$('market-refresh').addEventListener('click',refresh);
  function autoTick(){
    if(!$('market-auto').checked){$('market-auto-status').textContent='Выключено. Котировки запрашиваются вручную.';return;}
    if(document.hidden){$('market-auto-status').textContent='Приостановлено: вкладка скрыта.';return;}
    if(busy||historyBusy){$('market-auto-status').textContent='Ожидаем завершения запроса.';return;}
    const remaining=Math.max(autoDue,lastAttempt+30000,retryAfter)-performance.now();
    if(remaining>0){$('market-auto-status').textContent='Следующее обновление через '+Math.ceil(remaining/1000)+' сек.';return;}
    autoDue=performance.now()+60000;
    void refresh();
  }
  $('market-auto').disabled=false;
  $('market-auto').checked=false;
  $('market-auto').addEventListener('change',()=>{
    autoDue=$('market-auto').checked?performance.now()+60000:Infinity;
    autoTick();
  });
  document.addEventListener('visibilitychange',()=>{
    if(!document.hidden){render();updateStatus();}
    autoTick();
  });
  setInterval(autoTick,1000);
  setInterval(()=>{
    if(quotes.size&&!document.hidden&&renderedFreshness!==freshnessKey()){
      render();updateStatus();
    }
  },1000);
  // The graph can replay archived candles. Only the independent trade stream
  // is allowed to update this book of prices and cross a live threshold.
  const pendingHits=new Map();
  let savingHits=false;
  async function persistHits(){
    if(savingHits||!pendingHits.size)return;
    savingHits=true;
    const batch=[...pendingHits.values()];
    const saved=await saveAlerts(()=>{
      for(const {rule,hit} of batch){
        if(!localAlerts.includes(rule)||rule.hit)continue;
        rule.hit=hit;
        rule.baseline=null;
      }
    },'Пересечений уровня · '+batch.length+'.');
    for(const {rule} of batch)pendingHits.delete(rule.id);
    savingHits=false;
    if(saved){
      const fired=batch.filter(e=>e.rule.hit===e.hit);
      if(fired.length){
        const notice=$('trigger-notice');
        notice.textContent=fired.map(({symbol,hit,rule})=>symbol+(rule.direction==='above'?' ↑ ':' ↓ ')+money.format(hit.price)).join('  ·  ');
        notice.hidden=false;
        clearTimeout(noticeTimer);
        noticeTimer=setTimeout(()=>notice.hidden=true,9000);
      }
    }
    void persistHits();
  }
  $('trigger-notice').onclick=()=>$('trigger-notice').hidden=true;
  function receiveTrades(batch,snapshot){
    document.dispatchEvent(new CustomEvent('b2w:prints',{detail:batch}));
    const now=Date.now();
    // Never replay the 50 historical trades Kraken sends on subscription.
    const ticks=snapshot?[...new Map(batch.map(t=>[t.symbol,t])).values()]:batch;
    for(const {symbol,price,at} of ticks){
      const asset=idsBySymbol.get(symbol);
      if(!asset||at>now+30000||now-at>300000)continue;
      const previous=livePrices.get(asset);
      if(previous&&at<previous.at)continue;
      livePrices.set(asset,{price,at});
      for(const rule of localAlerts){
        if(rule.asset!==asset||rule.hit||pendingHits.has(rule.id))continue;
        const prior=rule.baseline;
        const side=onSide(rule,price);
        if(!snapshot&&prior&&!prior.side&&side&&at>=prior.at&&at-prior.at<=300000){
          pendingHits.set(rule.id,{rule,symbol,hit:{price,at}});
        }
        rule.baseline={at,side};
      }
    }
    dirty=true;
    void persistHits();
  }
  const presetBox=$('rule-presets');
  function updatePresets(){
    const id=$('local-alert-asset').value;
    const price=personalPrice(id)?.price;
    presetBox.hidden=!price||$('quick').open;
    if(price)display($('rule-current'),assets.find(a=>a[0]===id)[1]+' · '+money.format(price));
  }
  $('local-alert-asset').addEventListener('change',updatePresets);
  $('quick').addEventListener('close',()=>queueMicrotask(updatePresets));
  presetBox.onclick=e=>{
    const shift=Number(e.target.dataset.pct);
    const price=personalPrice($('local-alert-asset').value)?.price;
    if(!shift||!price)return;
    $('local-alert-threshold').value=(price*(1+shift/100)).toFixed(8).replace(/\.?0+$/,'');
    $('local-alert-direction').value=shift>0?'above':'below';
    $('local-alert-threshold').focus();
  };
  function markSource(){
    updatePresets();
    const valid=assets.filter(([id])=>personalPrice(id)).length;
    const connected=kraken&&stopTrades&&valid>0;
    const label=!kraken?'CoinGecko · вручную':connected?'Kraken · LIVE · '+valid+'/8':feedState;
    for(const source of document.querySelectorAll('[data-price-feed]')){
      display(source,label);
      source.dataset.online=String(!!connected);
    }
    for(const button of document.querySelectorAll('[data-start-live]'))button.hidden=!!stopTrades||!navigator.onLine;
  }
  function clearPrices(state){
    feedState=state;
    historyPacket=null;
    livePrices.clear();
    equity.length=0;
    for(const rule of localAlerts)rule.baseline=null;
    document.dispatchEvent(new CustomEvent('b2w:prints',{detail:null}));
    renderPortfolio(true);
    renderAlerts(true);
    markSource();
  }
  function setTrades(on){
    stopTrades?.();
    stopTrades=null;
    kraken=true;
    clearPrices(!navigator.onLine?'Kraken · нет сети':on?'Kraken · подключение':'Kraken · пауза');
    if(on&&navigator.onLine){
      stopTrades=window.krakenStream.trades(assets.map(a=>a[1]),receiveTrades,()=>clearPrices('Kraken · переподключение'));
      markSource();
    }
  }
  const enabled=()=>$('stream').getAttribute('aria-pressed')==='true';
  document.addEventListener('b2w:stream',e=>setTrades(e.detail));
  window.addEventListener('offline',()=>{if(kraken)setTrades(false);});
  window.addEventListener('online',()=>{if(kraken)setTrades(enabled());});
  for(const button of document.querySelectorAll('[data-start-live]'))button.onclick=()=>{
    if(!enabled())$('stream').click();
    else setTrades(true);
  };
  setInterval(()=>{
    if(!kraken)return;
    for(const [id] of livePrices){
      if(personalPrice(id))continue;
      livePrices.delete(id);
      for(const rule of localAlerts)if(rule.asset===id)rule.baseline=null;
      dirty=true;
    }
    if(!dirty)return;
    dirty=false;
    markSource();
    if(positions.size)renderPortfolio(true);
    if(localAlerts.length)renderAlerts(true);
  },300);
  initWorkspace();
  render();
  if(enabled())setTrades(true);
  else markSource();
})();
