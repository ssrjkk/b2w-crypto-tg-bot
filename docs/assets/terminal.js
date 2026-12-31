/* The archive is deliberately independent of quote, alert and portfolio state. */
(() => {
  'use strict';
  const el = id => document.getElementById(id);
  const more = el('more');
  document.addEventListener('click', e => {
    if (!more.contains(e.target) || e.target.closest('a')) more.open=false;
  });
  document.addEventListener('keydown', e => {
    if (e.key==='Escape' && more.open) {
      more.open=false;
      more.querySelector('summary').focus();
    }
  });
  const snapshot=window.b2wSnapshot;
  if (!snapshot) return;
  const coins = {
    BTC:['Bitcoin','bitcoin','#ff921a','<text x="16" y="24" transform="rotate(13 16 16)" font-size="23" font-family="Arial" font-weight="bold" text-anchor="middle">₿</text>'],
    ETH:['Ethereum','ethereum','#5369da','<path d="M16 3 8 16l8 4 8-4zM8 18l8 11 8-11-8 5z"/><path d="M16 3v17l8-4z" fill="#bdc9ff"/>'],
    SOL:['Solana','solana','#22252b','<path fill="#39edb1" d="M9 7h17l-3 4H6z"/><path fill="#6eb4eb" d="M6 14h17l3 4H9z"/><path fill="#b086fc" d="M9 21h17l-3 4H6z"/>'],
    LINK:['Chainlink','chainlink','#315bf3','<path fill-rule="evenodd" d="M16 4 6 10v12l10 6 10-6V10zM16 9l6 3.5v7L16 23l-6-3.5v-7z"/>'],
    AVAX:['Avalanche','avalanche','#ed4848','<path d="M16 5 5 24h9l6-11zM22 16l-5 8h10z"/>'],
    ADA:['Cardano','cardano','#2454cb',Array.from({length:12},(_,i)=>'<circle cx="16" cy="'+(i%2?6:10)+'" r="'+(i%2?1.4:2.1)+'" transform="rotate('+30*i+' 16 16)"/>').join('')],
    DOGE:['Dogecoin','dogecoin','#c2a044','<text x="16" y="24" font-size="22" font-weight="bold" text-anchor="middle">Ð</text>'],
    XRP:['XRP','ripple','#eaecf1','<path fill="none" stroke="#141517" stroke-width="2.5" d="M6 8l6 6q4 3 8 0l6-6M6 25l6-6q4-3 8 0l6 6"/>']
  };
  const icon=s=>'<svg aria-hidden="true" viewBox="0 0 32 32" fill="white"><circle cx="16" cy="16" r="16" fill="'+coins[s][2]+'"/>'+coins[s][3]+'</svg>';
  const dates = opts=>new Intl.DateTimeFormat('ru-RU',{timeZone:'UTC',...opts});
  const clock=dates({hour:'2-digit',minute:'2-digit'});
  const date=dates({day:'2-digit',month:'short'});
  const stamp=dates({day:'2-digit',month:'2-digit',year:'numeric'});
  const formats=[2,4,6].map(maximumFractionDigits=>new Intl.NumberFormat('ru-RU',{minimumFractionDigits:2,maximumFractionDigits}));
  const usd=n=>formats[n<1?2:n<10?1:0].format(n);
  const volumes=new Intl.NumberFormat('ru-RU',{notation:'compact',maximumFractionDigits:2});
  const pct=n=>(n>=0?'+':'−')+Math.abs(n).toFixed(2).replace('.',',')+'%';
  const move=a=>100*(a.at(-1)[3]/a[0][0]-1);
  const extent=(a,i,fn)=>fn(...a.map(row=>row[i]));
  const updates = new Map();
  const minutes = () => days===1 ? 5 : 60;
  const closingTime = () => updates.get(minutes())?.end ?? snapshot.end;
  function series(s) {
    const bars = updates.get(minutes())?.result ?? (days===1 ? snapshot.day : snapshot.series);
    return days===1 ? bars[s] : bars[s].slice(-24*days);
  }
  const step=()=>days===1?300000:3600000;
  const plot=el('plot'), range=el('scrub'), tip=el('readout');
  let current='BTC',days=1,view='line',order=0,geometry;
  const versus=el('versus'), reload=el('reload-board'), status=el('feed-status');
  const symbols=Object.keys(coins);
  for (const s of symbols) versus.add(new Option(s,s));
  function setStamp(){
    const end=closingTime();
    el('asof').textContent=stamp.format(end)+' · '+clock.format(end)+' UTC';
    el('asof').dateTime=new Date(end).toISOString();
    el('source-kind').textContent=updates.has(minutes())?'Kraken · закрытие':'Архив Kraken';
  }
  let retryAt=0;
  reload.disabled=false;
  reload.onclick=async()=>{
    if(performance.now()<retryAt) {
      status.textContent='Повторный запрос через '+Math.ceil((retryAt-performance.now())/1000)+' с.';
      return;
    }
    const interval=minutes();
    reload.disabled=true;
    const label=reload.querySelector('span');
    status.textContent='';
    try {
      const data=await window.fetchBoard(symbols,interval,i=>label.textContent='Kraken '+i+' / 8');
      if(data.end<(updates.get(interval)?.end??snapshot.end)) throw new Error('Older series');
      updates.set(interval,data);
      if(interval===minutes()){ list(); select(current); }
      status.textContent=interval===5?'Обновлены закрытые свечи за 24 часа.':'Обновлены часовые свечи за 7, 14 и 28 дней.';
    } catch {
      status.textContent='Не удалось получить полный ряд Kraken. На экране остались прежние данные.';
    } finally {
      retryAt=performance.now()+30000;
      label.textContent='Обновить обзор';
      reload.disabled=false;
    }
  };
  document.querySelector('.terminal').hidden=false;

  function spark(a) {
    const values=a.filter((_,i)=>i%Math.ceil(a.length/50)===0||i===a.length-1).map(r=>r[3]);
    if(values.length===1)values.unshift(a[0][0]);
    const lo=Math.min(...values),span=Math.max(...values)-lo||1;
    const points=values.map((v,i)=>[i*83/(values.length-1),25-22*(v-lo)/span].map(x=>x.toFixed(1)).join(',')).join(' ');
    return '<svg class="spark" preserveAspectRatio="none" aria-hidden="true" viewBox="0 0 83 28"><polyline points="'+points+'" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>';
  }
  const timeline=el('timeline'), play=el('playback'), endTime=el('end-time');
  let timer=0;
  function pause(){
    clearInterval(timer);
    timer=0;
    play.querySelector('path').setAttribute('d','M5 3l12 7-12 7Z');
    play.title='Воспроизвести движение рынка';
    play.setAttribute('aria-label',play.title);
  }
  function setTime(){
    const at=closingTime()-(+timeline.max-Number(timeline.value))*step();
    const when=date.format(at)+' '+clock.format(at);
    const active=timeline.value!==timeline.max;
    endTime.textContent=(active?'↦ ':'')+when;
    endTime.disabled=!active;
    timeline.setAttribute('aria-valuetext',when+' UTC');
    el('sort-archive').textContent=active?'Срез ↕':(days===1?'24 ч':days+' д')+[' ↕',' ↓',' ↑'][order===0?0:order===1?1:2];
    el('timeline').style.setProperty('--elapsed',100*timeline.value/timeline.max+'%');
    const line=el('slice-line');
    const elapsed=timeline.value/timeline.max;
    if(line) {
      el('shade').setAttribute('x',geometry.w*elapsed);
      el('shade').setAttribute('visibility',active?'visible':'hidden');
    }
    updateMetrics();
    updateAverages();
    if(line){
      line.setAttribute('visibility',active?'visible':'hidden');
      line.setAttribute('transform','translate('+geometry.w*timeline.value/timeline.max+' 0)');
    }
  }
  function rewind(){
    pause();
    timeline.max=series(current).length;
    timeline.value=timeline.max;
    setTime();
  }
  function frame(){
    clear();
    setTime();
    list(false);
    if(timeline.value===timeline.max)pause();
  }
  timeline.oninput=()=>{pause();frame();};
  endTime.onclick=()=>{rewind();list(false);play.focus();};
  play.onclick=()=>{
    if(timer){pause();return;}
    if(timeline.value===timeline.max)timeline.value=1;
    play.title='Пауза';
    play.setAttribute('aria-label',play.title);
    play.querySelector('path').setAttribute('d','M4 3h4v14H4zm8 0h4v14h-4z');
    frame();
    timer=setInterval(()=>{
      timeline.value=Number(timeline.value)+Math.ceil(Number(timeline.max)/180);
      frame();
    },85);
  };
  document.addEventListener('visibilitychange',()=>{if(document.hidden)pause();});
  el('coins').addEventListener('pointerdown',pause);
  function list(reset=true){
    if(reset)rewind();
    const cut=s=>series(s).slice(0,+timeline.value);
    const focused=el('coins').contains(document.activeElement)?document.activeElement.dataset.sym:null;
    if(reset)setStamp();
    const keys=[...symbols];
    const changes=keys.map(s=>move(cut(s)));
    const gainers=changes.filter(v=>v>0).length, losers=changes.filter(v=>v<0).length;
    el('gainers').textContent='Рост · '+gainers;
    el('losers').textContent='Снижение · '+losers;
    el('balance').style.setProperty('--up',gainers/keys.length*100+'%');
    el('balance').style.setProperty('--down',100-losers/keys.length*100+'%');
    const bound=Math.max(.1,...symbols.map(s=>Math.abs(move(series(s)))));
    if(order)keys.sort((a,b)=>order*(move(cut(b))-move(cut(a))));

    el('coins').replaceChildren(...keys.map(s=>{
      const a=cut(s), change=move(a);
      const b=document.createElement('button');
      b.type='button'; b.dataset.sym=s;
      b.className=change<0?'down':'up';
      const strength=Math.abs(change)/bound;
      const tone=strength<.06?0:strength<.25?1:strength<.55?2:strength<.85?3:4;
      b.dataset.tone=tone;
      b.title=coins[s][0]+' · $'+usd(a.at(-1)[3])+' · '+pct(change);
      b.setAttribute('aria-pressed',s===current);
      b.innerHTML='<span class="identity">'+icon(s)+'<span>'+s+'<small>'+coins[s][0]+'</small></span></span>'+
        spark(a)+'<span>'+usd(a.at(-1)[3])+'</span><span class="pct">'+pct(change)+'</span>';
      return b;
    }));
    if(focused)el('coins').querySelector('[data-sym="'+focused+'"]')?.focus({preventScroll:true});
  }
  function select(s){
    stopPicking();
    if(versus.value===s)versus.value=current;
    current=s;
    for(const option of versus.options)option.disabled=option.value===s;
    for(const b of el('coins').children)b.setAttribute('aria-pressed',b.dataset.sym===s);

    el('symbol-icon').innerHTML=icon(s);
    el('pair').textContent=coins[s][0];
    el('ticker').textContent=s+' / USD';
    draw();
  }
  function updateMetrics(){
    const s=current;
    const a=series(s).slice(0,+timeline.value);
    const change=move(a);
    const partial=timeline.value!==timeline.max;
    if(versus.value){
      const peer=series(versus.value).slice(0,+timeline.value);
      el('legend').innerHTML='<span>'+s+' '+pct(change)+'</span><span>'+versus.value+' '+pct(move(peer))+'</span>';
    }
    el('close').textContent='$'+usd(a.at(-1)[3]);
    el('delta').className=change<0?'down':'up';
    el('delta').textContent=pct(change)+' · '+(partial?'срез':days===1?'24 ч':days+' д');
    el('open').textContent=usd(a[0][0]);
    el('high').textContent=usd(extent(a,1,Math.max));
    el('low').textContent=usd(extent(a,2,Math.min));
    el('volume-label').textContent='Объём, '+s;
    el('volume').textContent=volumes.format(a.reduce((v,r)=>v+r[4],0));
    plot.setAttribute('aria-label',versus.value?el('legend').innerText:s+' / USD · Kraken · '+pct(change));
  }
  const averages=[...el('overlays').querySelectorAll('button')];
  for(const button of averages)button.onclick=()=>{
    button.setAttribute('aria-pressed',button.getAttribute('aria-pressed')!=='true');
    draw();
  };
  function drawAverages(parts){
    const {groups,y}=geometry;
    geometry.curves=[];
    for(const button of averages){
      const period=Number(button.dataset.ma);
      const active=button.getAttribute('aria-pressed')==='true';
      button.disabled=groups.length<period;
      button.querySelector('span').textContent='';
      if(button.disabled||!active)continue;
      const points=[],values=[];
      let sum=0;
      for(const [i,bar] of groups.entries()){
        sum+=bar[4];
        if(i>=period)sum-=groups[i-period][4];
        if(i<period-1)continue;
        values[i]=sum/period;
        points.push(bar[0].toFixed(2)+','+y(values[i]).toFixed(2));
      }
      geometry.curves.push({button,values});
      parts.push('<polyline class="average ma'+period+'" points="'+points.join(' ')+'" fill="none"/>');
    }
  }
  function updateAverages(index){
    if(!geometry?.curves)return;
    const at=index??Math.floor(+timeline.value/geometry.count)-1;
    for(const {button,values} of geometry.curves){
      button.querySelector('span').textContent=at in values?usd(values[at]):'—';
    }
  }
  function draw(){
    const a=series(current), n=a.length, width=plot.clientWidth, height=plot.clientHeight;
    if(width<120)return;
    const w=width-(width<500?68:88), h=height-30, top=15, bottom=h-58;
    const compare=versus.value;
    el('legend').hidden=!compare;
    el('pick').disabled=!!compare;
    el('overlays').hidden=!!compare;
    if(compare){el('markers').hidden=true;drawComparison(a,series(compare),width,height,w,h);return;}
    const hi=extent(a,1,Math.max),lo=extent(a,2,Math.min),maxVolume=extent(a,4,Math.max)||1;
    const x=i=>(i+.5)*w/n, y=v=>top+(hi-v)/(hi-lo||1)*(bottom-top);
    const stroke=move(a)<0?'var(--loss)':'var(--gain)';

    range.style.width=w+'px'; tip.hidden=true;
    range.setAttribute('aria-valuetext',usd(a.at(-1)[3])+' USD · '+clock.format(closingTime())+' UTC');
    const parts=['<defs><linearGradient id="wash" x2="0" y2="1"><stop stop-color="'+stroke+'" stop-opacity=".22"/><stop offset="1" stop-color="'+stroke+'" stop-opacity="0"/></linearGradient></defs>'];
    const ticks=width<500?3:6;
    for(let i=0;i<=ticks;i++){
      const left=w*i/ticks, at=closingTime()-(1-i/ticks)*n*step();
      parts.push('<path class="grid" d="M'+left+' 0V'+h+'"/><text x="'+left+'" y="'+(height-7)+'" text-anchor="'+(i===0?'start':i===ticks?'end':'middle')+'">'+(days===1?clock:date).format(at)+'</text>');
    }
    const lastY=y(a.at(-1)[3]);
    for(let i=0;i<=4;i++){
      const v=lo+(hi-lo)*i/4,yy=y(v);
      parts.push('<path class="grid" d="M0 '+yy+'H'+w+'"/>');
      if(Math.abs(lastY-yy)>21)parts.push('<text x="'+(w+9)+'" y="'+(yy+4)+'">'+usd(v)+'</text>');
    }
    const dx=w/n;
    // Use full intervals so the crosshair and the volume bars match the candles.
    const bin=days===1?(width<500?4:3):days/7*(width<500?3:2);
    const count=view==='bars'?bin:1;
    const groups=[];
    for(let i=0;i<n;i+=count){
      const batch=a.slice(i,i+count);
      groups.push([x(i+(batch.length-1)/2),batch[0][0],extent(batch,1,Math.max),extent(batch,2,Math.min),batch.at(-1)[3],batch.reduce((sum,r)=>sum+r[4],0)]);
    }
    geometry={w,groups,y,count,hi,lo,top,bottom};
    const size=count*minutes();
    el('bar-size').textContent=(size>=60?size/60+' ч':size+' мин');
    el('interval').textContent='Kraken · '+(view==='bars'?'свечи ':'шаг ')+(size>=60?size/60+' ч':size+' мин')+' · объём в '+current;
    range.max=groups.length-1;
    range.value=range.max;
    range.setAttribute('aria-label',view==='bars'?'Свеча в архиве':'Время и цена в архиве');
    const vmax=extent(groups,5,Math.max)||maxVolume;
    for(const [cx,o,high,low,c,v] of groups){
      const color=c>=o?'var(--gain)':'var(--loss)';
      const barWidth=Math.max(1,dx*count*.74);
      parts.push('<path d="M'+cx+' '+h+'v-'+(v/vmax*46)+'" stroke="'+color+'" opacity=".36" stroke-width="'+barWidth+'"/>');
      if(view==='bars')parts.push('<path stroke="'+color+'" d="M'+cx+' '+y(high)+'V'+y(low)+'"/><rect fill="'+color+'" x="'+(cx-barWidth/2)+'" y="'+y(Math.max(o,c))+'" width="'+barWidth+'" height="'+Math.max(1,Math.abs(y(o)-y(c)))+'"/>');
    }
    if(view==='line'){
      const path='M'+a.map((r,i)=>x(i).toFixed(2)+' '+y(r[3]).toFixed(2)).join(' L');
      parts.push('<path fill="url(#wash)" d="'+path+' L'+w+' '+h+'H0Z"/><path d="'+path+'" fill="none" stroke="'+stroke+'" stroke-width="2" stroke-linejoin="round"/><circle cx="'+x(n-1)+'" cy="'+lastY+'" r="4" fill="'+stroke+'"/>');
    }
    drawAverages(parts);
    parts.push('<path stroke="'+stroke+'" opacity=".6" stroke-dasharray="3 5" d="M0 '+lastY+'H'+w+'"/><rect x="'+w+'" y="'+(lastY-11)+'" width="'+(width-w)+'" height="22" fill="'+stroke+'" rx="3"/><text class="tag" x="'+((width+w)/2)+'" y="'+(lastY+4)+'" text-anchor="middle">'+usd(a.at(-1)[3])+'</text><g id="mark" visibility="hidden"><path stroke="#aaa" stroke-dasharray="3 3" d="M0 0V'+h+'"/><circle r="4" fill="white"/></g>');
    plot.innerHTML=parts.join('')+'<rect id="shade" width="100%" height="'+h+'" fill="#0b0c0d" opacity=".72"/><path id="slice-line" d="M0 0V'+h+'" stroke="#fff" stroke-width="1.5" stroke-dasharray="4 3"/>';
    setTime();
    drawLevels();
  }
  function drawComparison(a,b,width,height,w,h){
    const n=a.length;
    const returns=rows=>[0,...rows.map(r=>100*(r[3]/rows[0][0]-1))];
    const primary=returns(a), secondary=returns(b);
    const top=Math.max(...primary,...secondary), bottom=Math.min(...primary,...secondary);
    const x=i=>w*i/n, y=v=>12+(h-28)*(top-v)/(top-bottom||1);
    geometry={primary,secondary,x,y,w,n};
    const axis=width<500?3:6, parts=[];
    for(let i=0;i<=axis;i++){
      const left=w*i/axis, at=closingTime()-(1-i/axis)*n*step();
      const anchor=i===0?'start':i===axis?'end':'middle';
      parts.push(`<path class="grid" d="M${left} 0V${h}"/><text x="${left}" y="${height-7}" text-anchor="${anchor}">${(days===1?clock:date).format(at)}</text>`);
    }
    for(let i=0;i<=4;i++){
      const value=bottom+i*(top-bottom)/4;
      parts.push(`<path class="grid" d="M0 ${y(value)}H${w}"/><text x="${w+7}" y="${y(value)+4}">${pct(value)}</text>`);
    }
    parts.push(`<path stroke="#7e858e" stroke-dasharray="4 4" d="M0 ${y(0)}H${w}"/>`);
    for(const [values,color] of [[secondary,'var(--peer)'],[primary,'var(--lime)']]){
      const d='M'+values.map((v,i)=>x(i).toFixed(2)+' '+y(v).toFixed(2)).join(' L');
      parts.push(`<path d="${d}" stroke="${color}" stroke-width="2" fill="none" stroke-linejoin="round"/><circle cx="${w}" cy="${y(values[n])}" r="4" fill="${color}"/>`);
    }
    parts.push(`<g id="mark" visibility="hidden"><path d="M0 0V${h}" stroke="#bbb" stroke-dasharray="3 3"/><circle r="4" fill="var(--lime)"/><circle r="4" fill="var(--peer)"/></g>`);
    plot.innerHTML=parts.join('')+'<rect id="shade" width="100%" height="'+h+'" fill="#0b0c0d" opacity=".72"/><path id="slice-line" d="M0 0V'+h+'" stroke="#fff" stroke-width="1.5" stroke-dasharray="4 3"/>';
    setTime();

    el('interval').textContent='Kraken · изменение от открытия, %';
    plot.setAttribute('aria-label',el('legend').innerText);
    tip.hidden=true;
    range.style.width=w+'px';
    range.max=n; range.value=n;
    range.setAttribute('aria-label','Сравнение доходности');
    range.setAttribute('aria-valuetext',el('legend').innerText);
  }
  function inspect(i){
    if(geometry.primary){
      const {primary,secondary,x,y,n,w}=geometry;
      i=Math.max(0,Math.min(n,i));
      const at=closingTime()-(n-i)*step();
      const mark=el('mark');
      mark.setAttribute('visibility','visible');
      mark.setAttribute('transform','translate('+x(i)+' 0)');
      mark.querySelectorAll('circle').forEach((c,j)=>c.setAttribute('cy',y((j?secondary:primary)[i])));
      const label=date.format(at)+' '+clock.format(at)+' UTC\n'+current+' '+pct(primary[i])+' · '+versus.value+' '+pct(secondary[i]);
      range.value=i;
      range.setAttribute('aria-valuetext',label);
      tip.textContent=label;
      tip.hidden=false;
      tip.style.left=Math.max(0,Math.min(x(i)-tip.offsetWidth/2,w-tip.offsetWidth))+'px';
      return;
    }
    const {groups,y,w,count}=geometry;
    i=Math.max(0,Math.min(i,groups.length-1));
    updateAverages(i);
    const [cx,o,hi,lo,close]=groups[i];
    const at=closingTime()-(groups.length-1-i)*count*step();
    const mark=el('mark');
    mark.setAttribute('visibility','visible');
    mark.setAttribute('transform','translate('+cx+' 0)');
    mark.querySelector('circle').setAttribute('cy',y(close));
    const label=date.format(at)+' '+clock.format(at)+' UTC · $'+usd(close)
      +(view==='bars'?'\nОткр. '+usd(o)+' · Макс. '+usd(hi)+'\nМин. '+usd(lo)+' · Закр. '+usd(close):'');
    range.value=i;range.setAttribute('aria-valuetext',label);
    tip.textContent=label;tip.hidden=false;
    tip.style.left=Math.max(0,Math.min(cx-tip.offsetWidth/2,w-tip.offsetWidth))+'px';
  }
  function clear(){ updateAverages(); el('mark')?.setAttribute('visibility','hidden');tip.hidden=true; }
  range.oninput=()=>inspect(+range.value);
  range.onpointermove=e=>{
    if(picking){ previewLevel(e); return; }
    if(e.pointerType==='mouse' && geometry)inspect(Math.round(e.offsetX/geometry.w*Number(range.max)));
  };
  range.onpointerleave=()=>{el('target-line')?.remove();clear();};
  range.onblur=clear;
  el('coins').onclick=e=>{
    const b=e.target.closest('button');
    if(!b)return;
    pause();
    select(b.dataset.sym);
    if(matchMedia('(max-width: 940px)').matches)el('overview').scrollIntoView();
  };
  el('layouts').onclick=e=>{
    const b=e.target.closest('button');
    if(!b)return;
    for(const item of el('layouts').children)item.setAttribute('aria-pressed',item===b);
    document.querySelector('.instruments').classList.toggle('heat',b.dataset.layout==='heat');
  };
  versus.onchange=()=>{
    for(const b of el('modes').children)b.setAttribute('aria-pressed',!versus.value&&view===b.dataset.view);
    select(current);
  };
  el('sort-archive').onclick=()=>{pause();order=order===1?-1:order===-1?0:1;setTime();list(false);};
  let picking=false, levels={holdings:new Map(),alerts:[]};
  const plotBox=plot.parentElement;
  function drawLevels(){
    if(!geometry || geometry.primary)return;
    const {lo,hi,y,w}=geometry;
    const asset=coins[current][1];
    const levelsBox=el('markers');
    levelsBox.replaceChildren();
    plot.querySelectorAll('.saved-price').forEach(node=>node.remove());
    const rows=levels.alerts.filter(a=>a.asset===asset).map(a=>({
      price:Number(a.threshold),title:a.direction==='above'?'Алерт ↑':'Алерт ↓',href:'#local-alerts'
    }));
    const position=levels.holdings.get(asset);
    if(position)rows.unshift({price:Number(position.cost),title:'Вход',href:'#local-portfolio'});
    levelsBox.hidden=!rows.length;
    for(const row of rows){
      const chip=document.createElement('a');
      chip.href=row.href;
      chip.textContent=row.title+' $'+usd(row.price);
      chip.className=row.href==='#local-alerts'?'alarm':'entry';
      levelsBox.append(chip);
      if(row.price<lo||row.price>hi)continue;
      const path=document.createElementNS('http://www.w3.org/2000/svg','path');
      path.setAttribute('class','saved-price '+chip.className);
      path.setAttribute('d','M0 '+y(row.price)+'H'+w);
      plot.append(path);
    }
  }
  document.addEventListener('b2w:levels',e=>{levels=e.detail;drawLevels();});
  function stopPicking(){
    picking=false;
    el('pick').setAttribute('aria-pressed','false');
    el('pick-hint').hidden=true;
    plotBox.classList.remove('picking');
    el('target-line')?.remove();
    clear();
  }
  function priceAt(e){
    const {top,bottom,lo,hi}=geometry;
    const fraction=(e.clientY-plot.getBoundingClientRect().top-top)/(bottom-top);
    const precision=hi<1?7:hi<10?5:2;
    return Number((hi-(hi-lo)*Math.min(1,Math.max(0,fraction))).toFixed(precision));
  }
  function previewLevel(e){
    if(geometry.primary)return;
    const price=priceAt(e);
    const line=el('target-line')||document.createElement('div');
    line.id='target-line';
    line.textContent='$'+usd(price);
    line.style.top=geometry.y(price)+'px';
    plotBox.append(line);
  }
  function quick(type,level){
    pause();stopPicking();
    const price=series(current)[+timeline.value-1][3];
    document.dispatchEvent(new CustomEvent('b2w:quick',{detail:{
      type,id:coins[current][1],symbol:current,price,level,
      position:levels.holdings.get(coins[current][1]),date:el('end-time').textContent.replace('↦ ','')
    }}));
  }
  el('pair-portfolio').onclick=e=>{e.preventDefault();quick('portfolio');};
  el('pair-alert').onclick=e=>{e.preventDefault();quick('alert');};
  el('pick-stop').onclick=stopPicking;
  el('pick').onclick=()=>{
    if(picking){stopPicking();return;}
    pause();clear();
    picking=true;
    el('pick').setAttribute('aria-pressed','true');
    el('pick-hint').hidden=false;
    plotBox.classList.add('picking');
    range.focus({preventScroll:true});
  };
  range.addEventListener('click',e=>{
    if(picking&&!geometry.primary)quick('alert',priceAt(e));
  });
  range.addEventListener('contextmenu',e=>{
    if(geometry.primary)return;
    e.preventDefault();quick('alert',priceAt(e));
  });
  range.addEventListener('keydown',e=>{
    if(picking&&e.key==='Enter'){
      e.preventDefault();quick('alert',geometry.groups[+range.value][4]);
    }
  });
  document.addEventListener('keydown',e=>{if(e.key==='Escape')stopPicking();});
  document.addEventListener('b2w:search',e=>{
    if(!symbols.includes(e.detail))return;
    pause();select(e.detail);
    el('overview').scrollIntoView();
  });
  document.addEventListener('b2w:assets',e=>{
    e.detail.push(...symbols.map(s=>({symbol:s,name:coins[s][0],icon:icon(s),price:usd(series(s)[+timeline.value-1][3])})));
  });
  for(const group of ['ranges','modes'])el(group).onclick=e=>{
    const b=e.target.closest('button');
    if(!b)return;
    for(const item of el(group).children)item.setAttribute('aria-pressed',item===b);
    if(group==='ranges'){status.textContent='';days=+b.dataset.days;list();select(current);}
    else {versus.value='';view=b.dataset.view;select(current);}
  };
  list();select(current);
  new ResizeObserver(draw).observe(plot);
})();
