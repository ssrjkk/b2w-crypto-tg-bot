'use strict';
window.addEventListener('DOMContentLoaded', () => {
  const base='/api/pilot';
  const tg=window.Telegram?.WebApp;
  const systemTheme=window.matchMedia('(prefers-color-scheme: dark)');
  function applyTheme(){
    const scheme=tg?.colorScheme;
    document.documentElement.dataset.theme=scheme==='dark'||(scheme!=='light'&&systemTheme.matches)?'dark':'light';
  }
  applyTheme();
  if(systemTheme.addEventListener)systemTheme.addEventListener('change',applyTheme);
  else systemTheme.addListener?.(applyTheme);
  try{tg?.onEvent?.('themeChanged',applyTheme);}catch{}
  const $=id=>document.getElementById(id);
  const views=['market','alerts','portfolio'];
  const entry=new URLSearchParams(location.search).get('view');
  const back=tg?.BackButton;
  const symbols=['BTC','ETH'];
  const fmt=new Intl.NumberFormat('ru-RU',{maximumFractionDigits:8});
  const dt=new Intl.DateTimeFormat('ru-RU',{dateStyle:'short',timeStyle:'short'});
  let accessToken=null, expiry=0, expiryTimer=0, generation=0, opening=false, locked=false, view='market';
  const serial={market:0,alerts:0,portfolio:0};
  let editingAlert=null, startAlert=null, historySerial=0, activitySerial=0, operationsSerial=0, operationAttempt=null, shareReport=null, importContent=null;
  const journalKey='b2w-pilot-pending-operation-v1';
  const active=new AbortController();
  let sessionRequests=new AbortController();
  const tabs=[...document.querySelectorAll('[data-view]')];
  function e(tag,text,cls){
    const n=document.createElement(tag);
    if(text!==undefined)n.textContent=text;
    if(cls)n.className=cls;
    return n;
  }
  function button(text,fn,cls='btn'){
    const n=e('button',text,cls);n.type='button';n.addEventListener('click',fn);return n;
  }
  function dollars(v){const value=number(v);return value==='—'?value:value+' USD';}
  function number(v){
    if(typeof v==='number')return Number.isFinite(v)?fmt.format(v):'—';
    if(typeof v!=='string')return '—';
    const m=/^(-?)(\d+)(?:\.(\d+))?$/.exec(v);
    if(!m)return '—';
    // The API supplies exact Decimal strings, including values above the safe
    // precision of Number. Round to eight display places with integer arithmetic.
    const fraction=m[3]||'', scale=100000000n;
    const tail=BigInt((fraction+'00000000').slice(0,8));
    const scaled=BigInt(m[2])*scale+tail+(fraction.length>8&&fraction[8]>='5'?1n:0n);
    const rest=String(scaled%scale).padStart(8,'0').replace(/0+$/,'');
    const sign=m[1]&&scaled!==0n?'-':'';
    return sign+fmt.format(scaled/scale)+(rest?','+rest:'');
  }
  function date(v){if(!v)return '—';const x=new Date(v);return Number.isNaN(x.getTime())?'—':dt.format(x);}
  function notice(text='',bad=false){$('notice').textContent=text;$('notice').classList.toggle('error',bad);}
  function gate(title,text,retry=false){
    $('gate-label').textContent=title;$('gate-text').textContent=text;$('retry').hidden=!retry;
    $('gate').hidden=false;$('pilot').hidden=true;back?.hide?.();
  }
  function endSession(status){
    ++generation;clearTimeout(expiryTimer);accessToken=null;expiry=0;locked=false;startAlert=null;
    sessionRequests.abort();sessionRequests=new AbortController();
    for(const id of ['market-items','watch-items','alerts-items','position-items','history-items','activity-items','operation-items'])$(id).replaceChildren();
    $('market-health').textContent='Проверяем источник цен…';
    $('total-value').textContent='—';$('portfolio-note').textContent='';$('portfolio-loaded').textContent='';
    operationAttempt=null;$('operation-recovery').hidden=true;$('operation-recovery-note').textContent='';resetShare();$('operation-form').reset();$('operations-panel').open=false;
    $('operation-summary').textContent='';$('operation-days').value='30';
    $('activity-total').textContent='';$('portfolio-activity').open=false;$('activity-days').value='7';
    $('position-history').open=false;resetImport();resetAlertForm();$('position-form').reset();notice();controls(false);
    const denied=status===403;
    gate(denied?'Доступ ограничен':'Сессия завершена',denied?'Этот аккаунт не допущен к пилоту.':'Откройте Mini App заново в Telegram или повторите вход.',!denied);
  }
  class RequestError extends Error{
    constructor(status,message){super(message);this.status=status;}
  }
  function message(status,detail){
    if(status===401)return 'Подтвердите вход снова.';
    if(status===403)return 'Этот аккаунт не допущен к пилоту.';
    if(status===503)return 'Пилот временно недоступен. Попробуйте позже.';
    if(status>=400&&status<500&&typeof detail==='string'&&detail.length<=180)return detail;
    return 'Не удалось получить данные. Попробуйте ещё раз.';
  }
  async function request(path,options={}){
    const {method='GET',body,session=false,csv=false}=options, token=accessToken;
    if(!session&&(!token||Date.now()>=expiry)){
      if(token)endSession(401);
      throw new RequestError(401,message(401));
    }
    const headers={Accept:csv?'text/csv':'application/json'};
    if(body!==undefined)headers['Content-Type']='application/json';
    if(!session)headers.Authorization='Bearer '+token;
    let response;
    const controller=new AbortController();
    const abort=()=>controller.abort();
    const parent=sessionRequests.signal;
    for(const signal of [active.signal,parent]){
      if(signal.aborted)abort();else signal.addEventListener('abort',abort,{once:true});
    }
    const cleanup=()=>{
      clearTimeout(timer);
      for(const signal of [active.signal,parent])signal.removeEventListener('abort',abort);
    };
    const timer=setTimeout(abort,15000);
    try{
      response=await fetch(base+path,{method,headers,body:body===undefined?undefined:JSON.stringify(body),cache:'no-store',credentials:'omit',redirect:'error',signal:controller.signal});
    }catch{
      cleanup();
      throw new RequestError(0,'Нет связи с сервисом или истекло время ожидания. Проверьте подключение и повторите.');
    }
    try{
      if(csv&&response.ok){
        if(response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase()!=='text/csv')
          throw new RequestError(0,'Сервис вернул неожиданный формат файла. Повторите выгрузку.');
        const blob=await response.blob();
        if(controller.signal.aborted)throw new RequestError(0,'Нет связи с сервисом или истекло время ожидания. Проверьте подключение и повторите.');
        if(token!==accessToken)throw new RequestError(401,message(401));
        return blob;
      }
      const json=await response.json().catch(()=>null);
      if(controller.signal.aborted)throw new RequestError(0,'Нет связи с сервисом или истекло время ожидания. Проверьте подключение и повторите.');
      if(!session&&token!==accessToken)throw new RequestError(401,message(401));
      if(!response.ok){
        if(!session&&(response.status===401||response.status===403))endSession(response.status);
        throw new RequestError(response.status,message(response.status,json?.detail));
      }
      if(!json||typeof json!=='object')throw new RequestError(0,'Сервис вернул неожиданный ответ. Повторите загрузку.');
      return json;
    }catch(err){
      if(controller.signal.aborted)throw new RequestError(0,'Нет связи с сервисом или истекло время ожидания. Проверьте подключение и повторите.');
      throw err;
    }finally{
      cleanup();
    }
  }
  function items(o){return Array.isArray(o?.items)?o.items:[];}
  function hasSymbol(v){return symbols.includes(v);}
  function placeholder(box,text){box.replaceChildren(e(box.tagName==='UL'?'li':'p',text,'empty'));}
  function controls(busy){
    $('pilot').querySelectorAll('button, input, select').forEach(n=>{n.disabled=busy;});
  }
  async function mutate(op,after,label,busyLabel='Сохраняем…',invalidate=null){
    if(locked||!accessToken)return;
    locked=true;const g=generation;controls(true);notice(busyLabel);
    try{
      const data=await op();
      if(!accessToken||g!==generation)return;
      // Only writes rendering a replacement snapshot invalidate that view.
      // CSV downloads and previews must not discard legitimate in-flight reads.
      if(invalidate)++serial[invalidate];
      await after(data);
      if(accessToken&&g===generation)notice(label);
    }catch(err){
      if(accessToken&&g===generation)notice(err.message,true);
    }finally{
      if(g===generation){locked=false;controls(false);}
    }
  }
  function currencyChip(rec){
    return e('span',rec.price==null?'Нет цены':rec.stale?'Устарела':'Актуальная',rec.price==null||rec.stale?'chip warn':'chip good');
  }
  function historyPanel(symbol){
    const panel=e('details'), out=e('div'), summary=e('summary','История цены за 24 ч');
    panel.append(summary,out);
    panel.addEventListener('toggle',async()=>{
      if(!panel.open||out.dataset.loading)return;
      out.dataset.loading='true';out.replaceChildren(e('p','Загрузка…','note'));
      try{
        const data=await request('/market/'+symbol+'/history');
        const points=items(data).map(p=>[Date.parse(p.observed_at),Number(p.price)]).filter(p=>p.every(Number.isFinite));
        if(points.length<2){
          out.replaceChildren(e('p','Пока мало наблюдений для графика.','note'));return;
        }
        const prices=points.map(p=>p[1]), times=points.map(p=>p[0]);
        const low=Math.min(...prices),high=Math.max(...prices), span=high-low;
        const last=points.at(-1)[0], svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
        svg.setAttribute('viewBox','0 0 320 80');svg.setAttribute('role','img');
        svg.setAttribute('aria-label','Наблюдения цены '+symbol+' за 24 часа');svg.setAttribute('class','chart');
        for(const [ts,price] of points){
          const dot=document.createElementNS(svg.namespaceURI,'circle');
          dot.setAttribute('cx',String(4+312*Math.max(0,1-(last-ts)/86400000)));
          dot.setAttribute('cy',String(span?72-64*(price-low)/span:40));
          dot.setAttribute('r','2.25');svg.append(dot);
        }
        out.replaceChildren(svg,e('p',dollars(low)+' — '+dollars(high)+' · '+data.source,'note'),
          e('p',points.length+' наблюдений · последнее '+date(points.at(-1)[0]),'note'));
      }catch(err){out.replaceChildren(e('p',err.message,'note'));}
      finally{delete out.dataset.loading;}
    });
    return panel;
  }
  function showMarket(data){
    const box=$('market-items');box.replaceChildren();
    for(const sym of symbols){
      const q=items(data).find(x=>x.symbol===sym)||{symbol:sym};
      const card=e('article',undefined,'card');const row=e('div',undefined,'row');
      row.append(e('h3',sym),currencyChip(q));card.append(row,e('p',dollars(q.price),'number'));
      const meta=[q.source,q.observed_at?date(q.observed_at):null].filter(Boolean).join(' · ');
      card.append(e('p',meta||'Нет наблюдений','note'),historyPanel(sym));box.append(card);
    }
  }
  function showWatch(data){
    const box=$('watch-items');box.replaceChildren();
    const saved=Array.isArray(data?.symbols)?data.symbols:[];
    for(const sym of symbols){
      const on=saved.includes(sym);
      const n=button(on?sym+' · в избранном':'+ '+sym,()=>mutate(
        ()=>request('/watchlist/'+sym,{method:on?'DELETE':'PUT'}),showWatch,on?'Удалено из избранного.':'Добавлено в избранное.','Сохраняем…','market'));
      n.setAttribute('aria-pressed',String(on));n.setAttribute('aria-label',sym+' в избранном');box.append(n);
    }
    controls(locked);
  }
  function resetAlertForm(){
    editingAlert=null;
    $('alert-form').reset();
    $('alert-editor-title').textContent='Новый алерт';
    $('alert-submit').textContent='Создать алерт';
    $('alert-cancel').hidden=true;
  }
  function beginAlertEdit(a){
    const form=$('alert-form');
    editingAlert=a.id;
    form.elements.namedItem('symbol').value=a.symbol;
    form.elements.namedItem('direction').value=a.direction;
    form.elements.namedItem('threshold').value=String(a.threshold);
    $('alert-editor-title').textContent='Изменить алерт';
    $('alert-submit').textContent='Сохранить';
    $('alert-cancel').hidden=false;
    form.elements.namedItem('threshold').focus();
  }
  function alertHistory(a){
    const dl=e('details'), summary=e('summary','История срабатываний');
    const box=e('ul',undefined,'list');
    dl.append(summary,box);let loaded=false;
    dl.addEventListener('toggle',async()=>{
      if(!dl.open||loaded)return;
      loaded=true;
      box.replaceChildren(e('li','Загружаю историю…','note'));
      try{
        const data=await request('/alerts/'+a.id+'/events');
        const history=items(data);
        box.replaceChildren();
        for(const evt of history){
          box.append(e('li',[date(evt.observed_at),dollars(evt.price),labels[evt.status]||'Неизвестно'].join(' · '),'note'));
        }
        if(!history.length)box.append(e('li','Срабатываний пока нет.','note'));
      }catch(err){
        box.replaceChildren(e('li',err.message,'note'));
        loaded=false;
      }
    });
    return dl;
  }
  const labels={waiting:'Ожидает',paused:'На паузе',triggered:'Сработал',pending:'В очереди',sent:'Доставлено',failed:'Доставка не подтверждена',unknown:'Результат доставки неизвестен'};
  function showAlerts(data){
    const box=$('alerts-items');box.replaceChildren();
    const rows=items(data).filter(x=>hasSymbol(x.symbol)&&Number.isSafeInteger(x.id)&&x.id>0);
    if(!rows.length){placeholder(box,'Порогов пока нет. Выбери актив и цену, которую хочешь отследить.');return;}
    for(const a of rows){
      const li=e('li',undefined,'card');const row=e('div',undefined,'row');
      li.id='alert-'+a.id;
      row.append(e('h3',a.symbol+' · '+(a.direction==='above'?'выше ':'ниже ')+dollars(a.threshold)),e('span',labels[a.status]||'Неизвестно','chip'));
      li.append(row);
      if(a.triggered_at||a.delivery_status){
        const d=a.delivery_status?labels[a.delivery_status]||'Неизвестно':null;
        li.append(e('p',[a.triggered_at?date(a.triggered_at):null,d].filter(Boolean).join(' · '),'note'));
      }
      const ops={waiting:['pause','Пауза'],paused:['resume','Возобновить'],triggered:['rearm','Отслеживать снова']};
      const acts=e('div',undefined,'actions');
      if(a.has_history)li.append(alertHistory(a));
      if(!a.has_history&&['waiting','paused'].includes(a.status))acts.append(button('Изменить',()=>beginAlertEdit(a)));
      const cmd=ops[a.status];
      if(cmd)acts.append(button(cmd[1],()=>mutate(
        ()=>request('/alerts/'+a.id,{method:'PATCH',body:{operation:cmd[0]}}),()=>load('alerts',true),'Статус алерта обновлён.')));
      acts.append(button('Удалить',()=>mutate(
        ()=>request('/alerts/'+a.id,{method:'DELETE'}),()=>load('alerts',true),'Алерт удалён.')));
      li.append(acts);box.append(li);
    }
    if(startAlert){
      const target=$('alert-'+startAlert);
      if(target){target.tabIndex=-1;target.focus();target.scrollIntoView({block:'nearest'});}
      startAlert=null;
    }
    controls(locked);
  }
  function showPortfolio(data){
    const box=$('position-items');box.replaceChildren();
    if($('position-history').open)void loadPositionHistory();
    if($('portfolio-activity').open)void loadPortfolioActivity();
    $('total-value').textContent=dollars(data?.total_value);
    $('portfolio-loaded').textContent='Получено: '+date(Date.now())+' · для новой оценки обнови портфель.';
    const rows=items(data).filter(x=>hasSymbol(x.symbol));
    const noPrice=rows.some(x=>x.price==null),stale=rows.some(x=>x.stale);
    $('portfolio-note').textContent=noPrice?'Для части позиций нет цены.':stale?'Часть цен устарела.':'';
    if(!rows.length){placeholder(box,'Ручных записей пока нет.');return;}
    for(const p of rows){
      const li=e('li',undefined,'card'),row=e('div',undefined,'row');
      row.append(e('h3',p.symbol),currencyChip(p));li.append(row);
      const dl=e('dl',undefined,'values');
      for(const [label,value] of [['Количество',number(p.quantity)],['Средняя цена',dollars(p.average_cost)],['Стоимость',dollars(p.value)],['Разница',dollars(p.pnl)]]){
        const item=e('div');item.append(e('dt',label),e('dd',value));dl.append(item);
      }
      li.append(dl);
      const acts=e('div',undefined,'actions');
      acts.append(button('Изменить',()=>{
        const f=$('position-form');
        f.elements.symbol.value=p.symbol;f.elements.quantity.value=String(p.quantity);f.elements.average_cost.value=String(p.average_cost);f.elements.quantity.focus();
      }),button('Удалить запись',()=>mutate(
        ()=>request('/portfolio/'+p.symbol,{method:'DELETE'}),showPortfolio,'Запись удалена.','Сохраняем…','portfolio')));
      li.append(acts);box.append(li);
    }
    controls(locked);
  }
  async function loadPositionHistory(){
    const serial=++historySerial, token=accessToken, box=$('history-items');
    if(!token)return;
    placeholder(box,'Загрузка истории…');
    try{
      const data=await request('/portfolio/history');
      if(serial!==historySerial||token!==accessToken)return;
      const history=items(data);
      if(!history.length){placeholder(box,'История пока пуста.');return;}
      box.replaceChildren();
      const actions={added:'Добавлена',updated:'Изменена',removed:'Удалена'};
      const state=(qty,cost)=>qty==null?'—':number(qty)+' по '+dollars(cost);
      for(const row of history){
        const entry=e('li');
        entry.append(e('strong',row.symbol+' · '+actions[row.action]),e('p',date(row.changed_at),'note'),
          e('p','Было: '+state(row.prior_quantity,row.prior_average_cost)+' · Стало: '+state(row.quantity,row.average_cost),'note'));
        box.append(entry);
      }
    }catch(err){
      if(serial===historySerial&&token===accessToken)placeholder(box,err.message);
    }
  }
  async function loadPortfolioActivity(){
    const serial=++activitySerial,token=accessToken,days=$('activity-days').value;
    const box=$('activity-items'),total=$('activity-total');
    if(!token)return;
    box.replaceChildren();
    total.textContent='Загрузка сводки…';
    const latest=()=>serial===activitySerial&&token===accessToken&&$('portfolio-activity').open&&days===$('activity-days').value;
    const counters=row=>'Добавлено: '+row.added+' · Изменено: '+row.updated+' · Удалено: '+row.removed;
    try{
      const data=await request('/portfolio/activity?days='+days);
      if(!latest())return;
      const rows=items(data);
      const start=data.start_at.slice(0,10), end=data.through_at.slice(0,10);
      const limited=data.history_limit_reached?' Журнал хранит до 500 записей: часть периода может отсутствовать.':'';
      total.textContent=start+' — '+end+' UTC. '+(rows.length?counters(data.totals):'За этот период нет сохранённых изменений.')+limited;
      for(const row of rows){
        const li=e('li');li.append(e('strong',row.day+' · '+row.symbol),e('p',counters(row),'note'));box.append(li);
      }
    }catch(err){
      if(latest())total.textContent=err.message;
    }
  }
  async function loadOperations(){
    const serial=++operationsSerial,token=accessToken,days=$('operation-days').value;
    const box=$('operation-items'),summary=$('operation-summary');
    if(!token)return;
    const latest=()=>serial===operationsSerial&&token===accessToken&&$('operations-panel').open;
    resetShare();box.replaceChildren();summary.textContent='Загрузка журнала…';
    try{
      const data=await request('/operations?days='+days);
      if(!latest())return;
      const rows=items(data);
      if(!rows.length){summary.textContent='За этот период записей нет.';return;}
      shareReport=data;$('operation-share').hidden=false;drawShare();
      const outcome=data.realized_usd==null?'Пока нет продаж.':'Результат продаж: '+data.realized_usd+' USD.';
      summary.textContent=data.start+' — '+data.end+' UTC · Покупок: '+data.buy_count+' · Продаж: '+data.sale_count+'. '+outcome
        +(data.records>rows.length?' На экране последние 100 записей, полный период в CSV.':'');
      for(const row of rows){
        const li=e('li');
        const label=row.side==='buy'?'Покупка':'Продажа';
        li.append(e('strong',label+' · '+row.symbol),e('p',row.day+' · '+row.quantity+' × '+row.price+' USD · Комиссия: '+row.fee+' USD','note'));
        if(row.voided){li.append(e('p','Запись отменена.','note'));box.append(li);continue;}
        if(row.realized_usd!=null)li.append(e('p','Результат: '+row.realized_usd+' USD','note'));
        const ask=button('Отменить запись',()=>{
          ask.hidden=true;confirm.hidden=false;cancel.hidden=false;confirm.focus();
        });
        const confirm=button('Подтвердить отмену',()=>mutate(
          ()=>request('/operations/'+row.id+'/void',{method:'POST'}),loadOperations,'Запись отменена.'));
        const cancel=button('Оставить запись',()=>{
          ask.hidden=false;confirm.hidden=true;cancel.hidden=true;ask.focus();
        });
        confirm.hidden=true;cancel.hidden=true;
        const actions=e('div',undefined,'actions');actions.append(ask,confirm,cancel);li.append(actions);box.append(li);
      }
    }catch(err){if(latest())summary.textContent=err.message;}
  }
  const renderers={alerts:showAlerts,portfolio:showPortfolio};
  async function load(target=view,quiet=false){
    if(!accessToken)return;
    const id=++serial[target],g=generation;
    const latest=()=>id===serial[target]&&g===generation&&accessToken;
    if(!quiet&&view===target)notice('Загружаем…');
    try{
      if(target==='market'){
        const [market,watch,health]=await Promise.allSettled([request('/market'),request('/watchlist'),request('/status')]);
        if(!latest())return;
        const state=health.status==='fulfilled'?health.value:null;
        const states={not_started:'Сбор котировок ещё не запущен.',running:'Источник цен проверяется регулярно.',no_recent_completed_cycle:'Давно не было успешной проверки источника.'};
        $('market-health').textContent=state
          ? (states[state.worker_state]||'Состояние неизвестно.')+' Свежие котировки: '+state.fresh_assets+' из '+state.total_assets+'.'+(state.last_cycle_at?' Последняя проверка: '+date(state.last_cycle_at)+'.':'')
          : 'Состояние источника недоступно.';
        if(market.status==='fulfilled')showMarket(market.value);else placeholder($('market-items'),'Цены недоступны.');
        if(watch.status==='fulfilled')showWatch(watch.value);else placeholder($('watch-items'),'Избранное недоступно.');
        const err=market.status==='rejected'?market.reason:watch.status==='rejected'?watch.reason:null;
        if(err)throw err;
      }else{
        const data=await request('/'+target);
        if(!latest())return;
        renderers[target](data);
      }
      if(!quiet&&latest()&&view===target)notice();
    }catch(err){
      if(latest()&&view===target){
        if(target==='portfolio'&&$('portfolio-loaded').textContent)
          $('portfolio-note').textContent='Не удалось обновить. Показана предыдущая оценка, она может быть неактуальной.';
        notice(err.message,true);
      }
      if(quiet)throw err;
    }
  }
  function changeView(name){
    if(locked||!views.includes(name))return;
    view=name;
    for(const x of views)$(x+'-view').hidden=x!==name;
    for(const tab of tabs){
      if(tab.dataset.view===name)tab.setAttribute('aria-current','page');else tab.removeAttribute('aria-current');
    }
    if(name==='market')back?.hide?.();else back?.show?.();
    void load(name);
  }
  back?.onClick?.(()=>{if(accessToken)changeView('market');});
  function openEntry(){
    if(entry==='journal'){
      changeView('portfolio');
      const panel=$('operations-panel');panel.open=true;
      panel.querySelector('summary').focus();
    }else{
      changeView(views.includes(entry)?entry:'market');
    }
  }
  function decimal(value,{zero=false}={}){
    const s=String(value||'').trim().replace(',','.');
    if(!/^[0-9]+(?:\.[0-9]+)?$/.test(s)||(!zero&&!/[1-9]/.test(s)))throw new Error(zero?'Введите число не меньше нуля.':'Введите число больше нуля.');
    return s;
  }
  async function open(){
    if(opening||accessToken)return;
    if(typeof tg?.initData!=='string'||!tg.initData){
      gate('Публичное демо','Личный обзор открывается в Telegram.');
      return;
    }
    opening=true;gate('Проверяем доступ','Подтверждаем вход через Telegram.');
    try{
      const data=await request('/session',{method:'POST',session:true,body:{init_data:tg.initData}});
      if(typeof data.access_token!=='string'||!data.access_token||!Number.isInteger(data.expires_in)||data.expires_in<=0){
        throw new RequestError(0,'Не удалось подтвердить сессию.');
      }
      const ttl=data.expires_in*1000;
      accessToken=data.access_token;expiry=Date.now()+ttl;expiryTimer=setTimeout(()=>endSession(401),Math.min(ttl,2147483647));
      $('gate').hidden=true;$('pilot').hidden=false;restoreOperationAttempt();
      if(Number.isSafeInteger(data.start_alert_id)&&data.start_alert_id>0){startAlert=data.start_alert_id;changeView('alerts');}
      else openEntry();
    }catch(err){
      gate(err.status===403?'Доступ ограничен':'Не удалось открыть пилот',
        err.status===401?'Срок данных Telegram истёк. Закройте Mini App и откройте его снова.':err.message,err.status!==401&&err.status!==403);
    }finally{opening=false;}
  }
  for(const t of tabs)t.addEventListener('click',()=>changeView(t.dataset.view));
  function resetImport(clearInput=true){
    importContent=null;$('import-items').replaceChildren();$('import-apply').hidden=true;
    if(clearInput)$('import-file').value='';
  }
  $('import-file').addEventListener('change',event=>{
    resetImport(false);
    const file=event.currentTarget.files[0];
    if(!file)return;
    if(file.size>4096){notice('CSV должен весить не больше 4 КБ.',true);return;}
    let content;
    void mutate(async()=>{
      content=await file.text();
      return request('/portfolio/import',{method:'POST',body:{content}});
    },data=>{
      for(const row of items(data))$('import-items').append(e('li',row.symbol+' · '+number(row.quantity)+' по '+dollars(row.average_cost)));
      importContent=content;$('import-apply').hidden=false;
    },'Проверьте позиции перед импортом.','Читаем CSV…');
  });
  $('import-apply').addEventListener('click',()=>{
    if(importContent===null)return;
    const content=importContent;
    void mutate(()=>request('/portfolio/import?preview=false',{method:'POST',body:{content}}),
      data=>{resetImport();showPortfolio(data);},'Позиции обновлены.','Сохраняем…','portfolio');
  });
  function downloadCsv(path,filename){
    return mutate(()=>request(path,{csv:true}),blob=>{
      const url=URL.createObjectURL(blob), link=e('a');
      link.href=url;link.download=filename;document.body.append(link);
      link.click();link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    },'CSV подготовлен.','Готовим CSV…');
  }
  function resetShare(){
    shareReport=null;
    $('operation-share').hidden=true;
    $('operation-share').open=false;
    $('share-result').checked=false;
    const canvas=$('share-preview'),ctx=canvas.getContext('2d');
    if(ctx)ctx.clearRect(0,0,canvas.width,canvas.height);
    $('share-hint').textContent='';
  }
  function drawShare(){
    if(!shareReport)return;
    const report=shareReport,canvas=$('share-preview'),ctx=canvas.getContext('2d');
    if(!ctx)return;
    const amount=$('share-result').checked&&report.realized_usd!=null
      ? 'Результат: '+report.realized_usd+' USD' : null;
    ctx.fillStyle='#f5f1e6';ctx.fillRect(0,0,960,540);
    ctx.fillStyle='#10110d';ctx.fillRect(0,0,960,85);
    ctx.fillStyle='#caff00';ctx.font='bold 30px sans-serif';ctx.fillText('B2W / ЖУРНАЛ',52,54);
    ctx.fillStyle='#10110d';ctx.font='bold 49px Georgia';ctx.fillText('Журнал операций',52,178);
    ctx.font='26px sans-serif';ctx.fillText(report.start+' — '+report.end+' UTC',54,225);
    ctx.fillStyle='#77705b';ctx.fillRect(52,259,856,2);
    ctx.fillStyle='#10110d';ctx.font='bold 36px sans-serif';
    ctx.fillText('Покупок: '+report.buy_count+'   /   Продаж: '+report.sale_count,52,325,856);
    ctx.font='29px sans-serif';ctx.fillText(amount||'Финансовый результат скрыт',52,388,856);
    ctx.font='21px sans-serif';ctx.fillText('Ручной учёт B2W · не выписка и не инвестиционная рекомендация',52,487,856);
    $('share-hint').textContent='Покупок: '+report.buy_count+' · Продаж: '+report.sale_count+'. '
      +(amount||'Суммы скрыты')+'. Ничего не отправляется автоматически.';
  }
  $('share-result').addEventListener('change',drawShare);
  $('share-download').addEventListener('click',()=>{
    if(!shareReport||!accessToken||!$('operation-share').open)return;
    const snapshot=shareReport,token=accessToken,showAmount=$('share-result').checked;
    $('share-preview').toBlob(blob=>{
      if(!blob||snapshot!==shareReport||token!==accessToken
        ||!$('operation-share').open||showAmount!==$('share-result').checked)return;
      const url=URL.createObjectURL(blob),link=e('a');
      link.href=url;link.download='b2w-operations-'+snapshot.end+'.png';document.body.append(link);link.click();link.remove();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    },'image/png');
  });
  const operationForm=$('operation-form');
  function showOperationRecovery(text){
    $('operation-recovery').hidden=!operationAttempt;
    $('operation-recovery-note').textContent=operationAttempt?text:'';
  }
  function restoreOperationAttempt(){
    try{
      const id=sessionStorage.getItem(journalKey);
      if(id&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id)){
        operationAttempt={id,payload:null,checked:false};
        showOperationRecovery('Есть запись с неподтверждённым сохранением. Сначала проверь её статус.');
      }
    }catch{notice('Хранилище вкладки недоступно. Без него нельзя безопасно записывать операции.',true);}
  }
  function finishOperationAttempt(){
    // Only a confirmed commit or an explicit abandonment clears the identifier.
    sessionStorage.removeItem(journalKey);
    operationAttempt=null;showOperationRecovery('');
  }
  $('operation-check').addEventListener('click',()=>{
    if(!operationAttempt)return;
    const id=operationAttempt.id;
    void mutate(async()=>{
      try{return await request('/operations/attempt/'+id);}
      catch(err){if(err.status===404)return null;throw err;}
    },async data=>{
      if(data&&Number.isSafeInteger(data.id)){
        finishOperationAttempt();operationForm.reset();setOperationDate();await loadOperations();
        notice('Предыдущая запись уже сохранена.');
      }else{
        operationAttempt.checked=true;
        showOperationRecovery('Запись пока не найдена. Повтори именно ту же операцию: прежний ключ предотвратит дубль.');
      }
    },'Проверка сохранения завершена.','Проверяем запись…');
  });
  $('operation-abandon').addEventListener('click',()=>{
    if(locked||!operationAttempt)return;
    if(!window.confirm('Предыдущая запись могла сохраниться. Начать новую операцию? Сначала проверь журнал, чтобы не создать дубль.'))return;
    try{finishOperationAttempt();operationForm.reset();setOperationDate();}
    catch{notice('Не удалось очистить ключ попытки. Проверь хранилище вкладки.',true);}
  });
  function setOperationDate(){
    const utc=new Date().toISOString().slice(0,10);
    operationForm.elements.day.max=utc;
    if(!operationForm.elements.day.value)operationForm.elements.day.value=utc;
  }
  $('operations-panel').addEventListener('toggle',()=>{
    if($('operations-panel').open){setOperationDate();void loadOperations();}
  });
  $('operation-days').addEventListener('change',()=>void loadOperations());
  $('operation-export').addEventListener('click',()=>{
    const days=$('operation-days').value;
    void downloadCsv('/operations.csv?days='+days,'b2w-operations-'+days+'d.csv');
  });
  operationForm.addEventListener('submit',event=>{
    event.preventDefault();
    if(locked||!accessToken)return;
    try{
      const f=operationForm.elements;
      const fields={day:f.day.value,symbol:f.symbol.value,side:f.side.value,quantity:decimal(f.quantity.value),
        price:decimal(f.price.value),fee:decimal(f.fee.value||'0',{zero:true})};
      const payload=JSON.stringify(fields);
      if(operationAttempt){
        if((operationAttempt.payload===null&&!operationAttempt.checked)||
          (operationAttempt.payload!==null&&operationAttempt.payload!==payload))
          throw Error('Сначала проверь предыдущую попытку сохранения или явно начни новую запись.');
        operationAttempt.payload=payload;
      }else{
        const id=crypto.randomUUID();
        // No amounts, addresses, tokens or account identifiers in browser storage.
        sessionStorage.setItem(journalKey,id);
        operationAttempt={payload,id,checked:true};
      }
      const request_id=operationAttempt.id;
      showOperationRecovery('Сохранение ещё не подтверждено. При сбое проверь статус или повтори ту же запись.');
      void mutate(async()=>{
        const data=await request('/operations',{method:'POST',body:{...fields,request_id}});
        if(!Number.isSafeInteger(data?.id)||data.id<=0)throw Error('Сохранение не подтверждено. Проверь статус записи.');
        return data;
      },async()=>{
        finishOperationAttempt();operationForm.reset();setOperationDate();await loadOperations();
      },'Операция записана.');
    }catch(err){notice(err.message,true);}
  });
  $('portfolio-export').addEventListener('click',()=>void downloadCsv('/portfolio.csv','b2w-portfolio.csv'));
  $('portfolio-activity').addEventListener('toggle',()=>{
    if($('portfolio-activity').open)void loadPortfolioActivity();
  });
  $('activity-days').addEventListener('change',()=>void loadPortfolioActivity());
  $('activity-export').addEventListener('click',()=>{
    const days=$('activity-days').value;
    void downloadCsv('/portfolio/activity.csv?days='+days,'b2w-portfolio-activity-'+days+'d.csv');
  });
  $('history-export').addEventListener('click',()=>void downloadCsv('/portfolio/history.csv','b2w-portfolio-history.csv'));
  $('position-history').addEventListener('toggle',()=>{
    if($('position-history').open)void loadPositionHistory();
  });
  $('quick-alert').addEventListener('click',()=>{
    if(!accessToken)return;
    changeView('alerts');
    $('alert-form').elements.namedItem('threshold').focus();
  });
  $('refresh').addEventListener('click',()=>void load('market'));
  $('refresh-alerts').addEventListener('click',()=>void load('alerts'));
  $('refresh-portfolio').addEventListener('click',()=>void load('portfolio'));
  $('session-logout').addEventListener('click',async()=>{
    if(locked||!accessToken)return;
    locked=true;controls(true);const g=generation;
    try{
      await request('/session',{method:'DELETE'});
      if(g!==generation)return;
      endSession(401);
      gate('Сессия завершена','Доступ текущей сессии отозван. Другие сессии не затронуты.',true);
    }catch(err){
      if(g!==generation)return;
      endSession(401);
      gate('Локальная сессия закрыта','Серверный отзыв не подтверждён. Старый токен может действовать до истечения срока.',true);
    }
  });
  $('retry').addEventListener('click',()=>void open());
  $('alert-cancel').addEventListener('click',resetAlertForm);
  $('alert-form').addEventListener('submit',event=>{
    event.preventDefault();
    const f=new FormData(event.currentTarget);
    try{
      const symbol=f.get('symbol'),direction=f.get('direction'),threshold=decimal(f.get('threshold'));
      if(!hasSymbol(symbol)||!['above','below'].includes(direction))return;
      const id=editingAlert;
      void mutate(()=>request(id?'/alerts/'+id:'/alerts',{method:id?'PUT':'POST',body:{symbol,direction,threshold}}),
        async()=>{resetAlertForm();await load('alerts',true);},'Алерт сохранён.');
    }catch(err){notice(err.message,true);}
  });
  $('position-form').addEventListener('submit',event=>{
    event.preventDefault();
    const f=new FormData(event.currentTarget);
    try{
      const symbol=f.get('symbol'),quantity=decimal(f.get('quantity')),average_cost=decimal(f.get('average_cost'),{zero:true});
      if(!hasSymbol(symbol))return;
      void mutate(()=>request('/portfolio/'+symbol,{method:'PUT',body:{quantity,average_cost}}),data=>{
        showPortfolio(data);$('position-form').reset();
      },'Запись сохранена.','Сохраняем…','portfolio');
    }catch(err){notice(err.message,true);}
  });
  window.addEventListener('pagehide',()=>{active.abort();clearTimeout(expiryTimer);accessToken=null;});
  window.addEventListener('pageshow',event=>{if(event.persisted)window.location.reload();});
  try{tg?.ready?.();}catch{}
  void open();
});
