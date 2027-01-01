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
  const observed=at=>Math.min(at,updates.get(minutes())?.seen??Infinity);
  function series(s) {
    const bars = updates.get(minutes())?.result ?? (days===1 ? snapshot.day : snapshot.series);
    return days===1 ? bars[s] : bars[s].slice(-24*days);
  }
  const step=()=>days===1?300000:3600000;
  const plot=el('plot'), range=el('scrub'), tip=el('readout');
  let current='BTC',days=1,view='bars',order=0,geometry;
  const versus=el('versus'), reload=el('reload-board'), status=el('feed-status');
  const symbols=Object.keys(coins);
  for (const s of symbols) versus.add(new Option(s,s));
  function setStamp(){
    const seriesData=updates.get(minutes());
    const end=seriesData?.seen??closingTime();
    el('asof').textContent=stamp.format(end)+' · '+clock.format(end)+' UTC';
    el('asof').dateTime=new Date(end).toISOString();
    el('source-kind').textContent=seriesData?.seen?'Снимок Kraken':seriesData?'Kraken · закрытие':'Архив Kraken';
    if(live)streamStatus();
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
    stream.disabled=true;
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
      label.textContent='Обновить';
      reload.disabled=false;
      stream.disabled=false;
    }
  };
  document.querySelector('.terminal').hidden=false;

  function spark(a) {
    const values=a.filter((_,i)=>i%Math.ceil(a.length/50)===0||i===a.length-1).map(r=>r[3]);
    if(values.length===1)values.unshift(a[0][0]);
    const lo=Math.min(...values),span=Math.max(...values)-lo||1;
    const points=values.map((v,i)=>[i*83/(values.length-1),25-22*(v-lo)/span].map(x=>x.toFixed(1)).join(',')).join(' ');
    return '<svg class="spark" preserveAspectRatio="none" aria-hidden="true" viewBox="0 0 83 28"><polygon fill="currentColor" opacity=".13" points="0,29 '+points+' 83,29"/><polyline points="'+points+'" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>';
  }
  const timeline=el('timeline'), play=el('playback'), endTime=el('end-time');
  let timer=0, speed=1;
  el('speed').onclick=()=>{
    speed=speed===4 ? .5:speed*2;
    el('speed').textContent=String(speed).replace('.',',')+'×';
  };
  el('choose-pair').onclick=()=>el('finder-open').click();
  function pause(){
    clearInterval(timer);
    timer=0;
    play.querySelector('path').setAttribute('d','M5 3l12 7-12 7Z');
    play.title='Воспроизвести движение рынка';
    play.setAttribute('aria-label',play.title);
  }
  function setTime(){
    const at=observed(closingTime()-(+timeline.max-Number(timeline.value))*step());
    const when=date.format(at)+' '+clock.format(at);
    const active=timeline.value!==timeline.max;
    endTime.textContent=(active?'↦ ':'')+when;
    endTime.disabled=!active;
    timeline.setAttribute('aria-valuetext',when+' UTC');
    el('sort-archive').textContent=active?'Срез ↕':(days===1?'24 ч':days+' д')+[' ↕',' ↓',' ↑'][order===0?0:order===1?1:2];
    if(live)streamStatus();
    el('timeline').style.setProperty('--elapsed',100*timeline.value/timeline.max+'%');
    const line=el('slice-line');
    const elapsed=timeline.value/timeline.max;
    if(line) {
      el('shade').setAttribute('x',geometry.w*elapsed);
      el('shade').setAttribute('visibility',active?'visible':'hidden');
    }
    updateMetrics();
    if(gridOn)inspectTiles(+timeline.value-1);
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
  timeline.oninput=()=>{pause();stopPicking();frame();};
  endTime.onclick=()=>{rewind();list(false);play.focus();};
  play.onclick=()=>{
    stopPicking();
    if(timer){pause();return;}
    if(timeline.value===timeline.max)timeline.value=1;
    play.title='Пауза';
    play.setAttribute('aria-label',play.title);
    play.querySelector('path').setAttribute('d','M4 3h4v14H4zm8 0h4v14h-4z');
    frame();
    let cursor=Number(timeline.value);
    timer=setInterval(()=>{
      cursor+=speed*Math.ceil(Number(timeline.max)/180);
      timeline.value=Math.round(cursor);
      frame();
    },85);
  };
  document.addEventListener('visibilitychange',()=>{if(document.hidden)pause();});
  el('coins').addEventListener('pointerdown',pause);
  function list(reset=true){
    if(reset)rewind();
    const cut=s=>series(s).slice(0,+timeline.value);
    const focused=el('coins').contains(document.activeElement)?document.activeElement.dataset.sym:null;
    const stable=el('coins').matches(':hover')||focused;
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

    if(stable&&order)keys.splice(0,keys.length,...Array.from(el('coins').children,b=>b.dataset.sym));
    const buttons=keys.map((s,i)=>{
      const a=cut(s), change=move(a);
      const b=el('coins').children[i]??document.createElement('button');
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
    });
    if(!el('coins').childElementCount)el('coins').append(...buttons);
    if(focused)el('coins').querySelector('[data-sym="'+focused+'"]')?.focus({preventScroll:true});
  }
  function select(s){
    stopPicking();
    if(versus.value===s)versus.value=current;
    if(s!==current)strip.hidden=true;
    current=s;
    window.b2wBook.select(s);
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
    const priceText='$'+usd(a.at(-1)[3]);
    if(el('close').textContent!==priceText)el('close').textContent=priceText;
    el('delta').className=change<0?'down':'up';
    el('delta').textContent=pct(change)+' · '+(partial?'срез':days===1?'24 ч':days+' д');
    el('open').textContent=usd(a[0][0]);
    const low=extent(a,2,Math.min), high=extent(a,1,Math.max);
    el('high').textContent=usd(high);
    el('low').textContent=usd(low);
    const location=high===low ? .5 : (a.at(-1)[3]-low)/(high-low);
    el('corridor').style.setProperty('--position',100*location+'%');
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
    const at=index??(timeline.value===timeline.max?geometry.groups.length:Math.floor((+timeline.value+geometry.offset)/geometry.count))-1;
    for(const {button,values} of geometry.curves){
      button.querySelector('span').textContent=at in values?usd(values[at]):'—';
    }
  }
  const barSize=el('bar-size'), buckets=new Map();
  barSize.onchange=()=>{
    stopPicking();
    buckets.set(days,+barSize.value);
    draw();
  };
  function setIntervalOptions(count){
    const options=view==='line'?[1]:days===1?[1,3,6,12]:[1,2,4,8,12,24].filter(n=>24*days/n<=336);
    const label=n=>n*minutes()<60?n*minutes()+' мин':n*minutes()/60+' ч';
    if(barSize.matches(':focus')&&barSize.value===String(count)&&barSize.disabled===(view==='line'))return;
    barSize.replaceChildren(...options.map(n=>new Option(label(n),n)));
    barSize.value=String(count);
    barSize.disabled=view==='line';
    el('interval').textContent='Kraken · '+(view==='bars'?'свечи ':'шаг ')+label(count)+' · объём в '+current;
  }
  function draw(){
    const a=series(current), n=a.length, width=plot.clientWidth, height=plot.clientHeight;
    if(gridOn){drawTiles();return;}
    if(width<120)return;
    const axisWidth=width<500?66:86;
    const w=width-axisWidth-(versus.value?0:width<500?9:24), h=height-30, top=30, bottom=h-72;
    const compare=versus.value;
    el('legend').hidden=!compare;
    el('pick').disabled=!!compare;
    el('ruler').disabled=!!compare;
    el('overlays').hidden=!!compare;
    if(compare){el('markers').hidden=true;drawComparison(a,series(compare),width,height,w,h);return;}
    const hi=extent(a,1,Math.max),lo=extent(a,2,Math.min),maxVolume=extent(a,4,Math.max)||1;
    const x=i=>(i+.5)*w/n, y=v=>top+(hi-v)/(hi-lo||1)*(bottom-top);
    const axis=width-axisWidth;
    const stroke=move(a)<0?'var(--loss)':'var(--gain)';

    range.style.width=w+'px'; tip.hidden=true;
    range.setAttribute('aria-valuetext',usd(a.at(-1)[3])+' USD · '+clock.format(observed(closingTime()))+' UTC');
    const parts=['<defs><linearGradient id="wash" x2="0" y2="1"><stop stop-color="'+stroke+'" stop-opacity=".22"/><stop offset="1" stop-color="'+stroke+'" stop-opacity="0"/></linearGradient></defs>'];
    const ticks=width<500?3:6;
    for(let i=0;i<=ticks;i++){
      const left=w*i/ticks, at=closingTime()-(1-i/ticks)*n*step();
      parts.push('<path class="grid" d="M'+left+' 0V'+h+'"/><text x="'+left+'" y="'+(height-7)+'" text-anchor="'+(i===0?'start':i===ticks?'end':'middle')+'">'+(days===1?clock:date).format(observed(at))+'</text>');
    }
    const lastY=y(a.at(-1)[3]);
    // Round the scale to legible price intervals and keep the last-price badge clear.
    const ideal=(hi-lo)/Math.max(3,Math.floor((bottom-top)/58));
    const unit=10**Math.floor(Math.log10(ideal||1));
    const stride=unit*[1,2,2.5,5,10].find(n=>unit*n>=ideal);
    const base=Math.ceil(lo/stride)*stride;
    for(let i=0;i<20;i++){
      const v=base+i*stride,yy=y(v);
      if(v>hi)break;
      parts.push('<path class="grid" d="M0 '+yy+'H'+axis+'"/>');
      if(Math.abs(lastY-yy)>21)parts.push('<text x="'+(axis+9)+'" y="'+(yy+4)+'">'+usd(v)+'</text>');
    }
    const dx=w/n;
    // Use full intervals so the crosshair and the volume bars match the candles.
    const bin=buckets.get(days)??(days===1?3:days/7*2);
    const count=view==='bars'?bin:1;
    const groups=[];
    const offset=updates.get(minutes())?.seen?(closingTime()/step()-n)%count:0;
    for(let start=-offset;start<n;start+=count){
      const i=Math.max(start,0);
      const batch=a.slice(i,start+count);
      groups.push([x(i+(batch.length-1)/2),batch[0][0],extent(batch,1,Math.max),extent(batch,2,Math.min),batch.at(-1)[3],batch.reduce((sum,r)=>sum+r[4],0)]);
    }
    geometry={w,groups,y,count,hi,lo,top,bottom,offset};
    setIntervalOptions(count);
    range.max=groups.length-1;
    range.value=range.max;
    range.setAttribute('aria-label',view==='bars'?'Свеча в архиве':'Время и цена в архиве');
    const vmax=extent(groups,5,Math.max)||maxVolume;
    for(const [cx,o,high,low,c,v] of groups){
      const color=c>=o?'var(--gain)':'var(--loss)';
      const barWidth=Math.max(.65,dx*count*.74);
      parts.push('<path d="M'+cx+' '+h+'v-'+(v/vmax*46)+'" stroke="'+color+'" opacity=".36" stroke-width="'+barWidth+'"/>');
      if(view==='bars')parts.push('<path stroke="'+color+'" d="M'+cx+' '+y(high)+'V'+y(low)+'"/><rect fill="'+color+'" x="'+(cx-barWidth/2)+'" y="'+y(Math.max(o,c))+'" width="'+barWidth+'" height="'+Math.max(1,Math.abs(y(o)-y(c)))+'"/>');
    }
    if(view==='line'){
      const path='M'+a.map((r,i)=>x(i).toFixed(2)+' '+y(r[3]).toFixed(2)).join(' L');
      parts.push('<path fill="url(#wash)" d="'+path+' L'+w+' '+h+'H0Z"/><path d="'+path+'" fill="none" stroke="'+stroke+'" stroke-width="2" stroke-linejoin="round"/><circle cx="'+x(n-1)+'" cy="'+lastY+'" r="4" fill="'+stroke+'"/>');
    }
    drawAverages(parts);
    if(view==='bars'&&hi>lo){
      for(const [price,column,offset] of [[hi,2,-12],[lo,3,19]]){
        const cx=groups.find(bar=>bar[column]===price)[0];
        const direction=cx<w/2?1:-1;
        const edge=cx+direction*15, base=y(price)+offset;
        parts.push(`<path d="M${cx} ${y(price)}v${offset-4}H${edge}" stroke="#737d88" fill="none"/>
          <text class="extreme" x="${edge+direction*5}" y="${base}" text-anchor="${direction===1?'start':'end'}">${usd(price)}</text>`);
      }
    }
    parts.push('<path stroke="'+stroke+'" opacity=".6" stroke-dasharray="3 5" d="M0 '+lastY+'H'+axis+'"/><rect x="'+axis+'" y="'+(lastY-11)+'" width="'+axisWidth+'" height="22" fill="'+stroke+'" rx="3"/><text class="tag" x="'+((width+axis)/2)+'" y="'+(lastY+4)+'" text-anchor="middle">'+usd(a.at(-1)[3])+'</text><g id="mark" visibility="hidden"><path class="cross-price" stroke="#97a6b5" stroke-dasharray="3 4"/><path stroke="#aaa" stroke-dasharray="3 3" d="M0 0V'+h+'"/><circle r="4" fill="white"/></g>');
    plot.innerHTML=parts.join('')+'<rect id="shade" width="100%" height="'+h+'" fill="#0b0c0d" opacity=".72"/><path id="slice-line" d="M0 0V'+h+'" stroke="#fff" stroke-width="1.5" stroke-dasharray="4 3"/>';
    setTime();
    drawLevels();
    if(measuring)paintMeasure();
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
      parts.push(`<path class="grid" d="M${left} 0V${h}"/><text x="${left}" y="${height-7}" text-anchor="${anchor}">${(days===1?clock:date).format(observed(at))}</text>`);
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
      const at=observed(closingTime()-(n-i)*step());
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
    const [cx,o,hi,lo,close,volume]=groups[i];
    el('mark').querySelector('.cross-price').setAttribute('d',`M${-cx} ${y(close)}h${w}`);
    const at=observed(closingTime()-Math.max(0,series(current).length+geometry.offset-(i+1)*count)*step());
    const mark=el('mark');
    mark.setAttribute('visibility','visible');
    mark.setAttribute('transform','translate('+cx+' 0)');
    mark.querySelector('circle').setAttribute('cy',y(close));
    const label=date.format(at)+' '+clock.format(at)+' UTC · $'+usd(close)
      +(view==='bars'?'\nОткр. '+usd(o)+' · Макс. '+usd(hi)+'\nМин. '+usd(lo)+' · Закр. '+usd(close):'');
    range.value=i;range.setAttribute('aria-valuetext',label);
    if(picking){tip.hidden=true;return;}
    if(measuring){
      tip.hidden=true;
      if(startIndex!==null&&endIndex===null)paintMeasure(i);
      return;
    }
    tip.textContent=label+'\nОбъём '+volumes.format(volume)+' '+current;
    tip.hidden=false;
    tip.style.left=Math.max(0,Math.min(cx>w/2?cx-tip.offsetWidth-14:cx+14,plot.clientWidth-tip.offsetWidth))+'px';
  }
  function clear(){ updateAverages(); el('mark')?.setAttribute('visibility','hidden');tip.hidden=true; }
  range.oninput=()=>inspect(+range.value);
  range.onpointermove=e=>{
    if(picking){ previewLevel(e); return; }
    if(e.pointerType==='mouse' && geometry){
      const part=e.offsetX/geometry.w;
      inspect(geometry.primary?Math.round(part*geometry.n):Math.floor((part*series(current).length+geometry.offset)/geometry.count));
    }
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
    const book=b.dataset.layout==='book';
    const side=document.querySelector('.instruments');
    side.classList.toggle('heat',b.dataset.layout==='heat');
    side.classList.toggle('show-book',book);
    if(book)pause();
    window.b2wBook.toggle(book);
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
  // Indices refer to the rendered candles, including any aggregation on narrow screens.
  let measuring=false, startIndex=null, endIndex=null, measureCount;
  function paintMeasure(preview){
    el('distance-box')?.remove();
    if(measureCount!==geometry.count){stopMeasure();return;}
    if(startIndex===null)return;
    const {groups,y}=geometry;
    const finish=endIndex??preview??startIndex;
    const [x1,,,,p1]=groups[startIndex], [x2,,,,p2]=groups[finish];
    const y1=y(p1), y2=y(p2), color=p2<p1?'var(--loss)':'var(--gain)';
    const g=document.createElementNS('http://www.w3.org/2000/svg','g');
    g.id='distance-box';
    g.setAttribute('color',color);
    g.innerHTML=`<rect x="${Math.min(x1,x2)}" y="${Math.min(y1,y2)}" width="${Math.abs(x1-x2)}" height="${Math.abs(y1-y2)}" fill="currentColor" fill-opacity=".14" stroke="currentColor" stroke-dasharray="4 3"/>
      <path d="M${x1} ${y1}L${x2} ${y2}" stroke="currentColor" stroke-width="1.5"/>
      <circle cx="${x1}" cy="${y1}" r="4" fill="currentColor" stroke="white"/>
      <circle cx="${x2}" cy="${y2}" r="4" fill="currentColor" stroke="white"/>`;
    plot.append(g);
    if(endIndex===null&&finish===startIndex){
      el('distance').textContent='Выбери вторую точку';
      return;
    }
    const barTime=i=>observed(closingTime()-Math.max(0,series(current).length+geometry.offset-(i+1)*geometry.count)*step());
    const mins=Math.round(Math.abs(barTime(finish)-barTime(startIndex))/60000);
    const duration=[mins>=1440?Math.floor(mins/1440)+' д':'',mins%1440>=60?Math.floor(mins%1440/60)+' ч':'',mins%60||!mins?mins%60+' мин':''].filter(Boolean).join(' ');
    el('distance').textContent=pct(100*(p2/p1-1))+'   '+(p2>=p1?'+':'−')+'$'+usd(Math.abs(p2-p1))+'   ·   '+duration;
  }
  function stopMeasure(){
    measuring=false;
    startIndex=endIndex=null;
    el('distance-box')?.remove();
    el('measure-info').hidden=true;
    el('ruler').setAttribute('aria-pressed','false');
  }
  function placePoint(index){
    if(startIndex===null||endIndex!==null){
      startIndex=index;
      endIndex=null;
    }else endIndex=index;
    paintMeasure();
  }
  el('measure-stop').onclick=stopMeasure;
  el('ruler').onclick=()=>{
    if(measuring){stopMeasure();return;}
    pause();stopPicking();
    measuring=true;
    measureCount=geometry.count;
    el('distance').textContent='Выбери два закрытия на графике';
    el('measure-info').hidden=false;
    el('ruler').setAttribute('aria-pressed','true');
    range.focus({preventScroll:true});
  };
  function stopPicking(){
    stopMeasure();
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
    stopMeasure();
    picking=true;
    el('pick').setAttribute('aria-pressed','true');
    el('pick-hint').hidden=false;
    plotBox.classList.add('picking');
    range.focus({preventScroll:true});
  };
  range.addEventListener('click',e=>{
    if(measuring){
      const point=Math.floor(((e.clientX-range.getBoundingClientRect().left)/geometry.w*series(current).length+geometry.offset)/geometry.count);
      placePoint(Math.min(+range.max,Math.max(0,point)));
    }
    if(picking&&!geometry.primary)quick('alert',priceAt(e));
  });
  range.addEventListener('contextmenu',e=>{
    if(geometry.primary)return;
    e.preventDefault();quick('alert',priceAt(e));
  });
  range.addEventListener('keydown',e=>{
    if(measuring&&e.key==='Enter'){e.preventDefault();placePoint(+range.value);}
    if(picking&&e.key==='Enter'){
      e.preventDefault();quick('alert',geometry.groups[+range.value][4]);
    }
  });
  document.addEventListener('keydown',e=>{if(e.key==='Escape')stopPicking();});
  document.addEventListener('b2w:search',e=>{
    if(!symbols.includes(e.detail))return;
    if(gridOn)setGrid(false);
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
    if(group==='ranges'){status.textContent='';const before=minutes();days=+b.dataset.days;list();select(current);if(live&&minutes()!==before)startFeed();}
    else {versus.value='';view=b.dataset.view;select(current);}
  };
  const gridButton=el('grid-view'), tiles=el('tiles');
  let gridOn=false, panels=[];
  function inspectTiles(index){
    const time=observed(closingTime()-(+timeline.max-index-1)*step());
    el('matrix-time').textContent=date.format(time)+' '+clock.format(time)+' UTC';
    for(const panel of panels){
      const {bars,values,button,point,amount,change}=panel;
      amount.textContent='$'+usd(bars[index][3]);
      change.textContent=pct(values[index]);
      button.className=values[index]<0?'down':'up';
      point.setAttribute('transform','translate('+panel.x(index)+' 0)');
      point.lastElementChild.setAttribute('cy',panel.y(values[index]));
    }
  }
  function drawTiles(){
    const items=symbols.map(s=>{
      const bars=series(s);
      return {s,bars,values:bars.map(row=>100*(row[3]/bars[0][0]-1))};
    });
    const all=items.flatMap(item=>item.values);
    const high=Math.max(0,...all), low=Math.min(0,...all);
    const y=v=>6+(high-v)*118/(high-low||1);
    panels=items.map(({s,bars,values})=>{
      const x=i=>3+i*294/(values.length-1);
      const button=document.createElement('button');
      button.type='button';
      button.title='Открыть '+coins[s][0];
      const d='M'+values.map((v,i)=>x(i).toFixed(2)+' '+y(v).toFixed(2)).join('L');
      button.innerHTML=`<span class="tile-title">${icon(s)}${s}<small>${coins[s][0]===s?'':coins[s][0]}</small></span>
        <span class="tile-values"><strong></strong><b></b></span>
        <svg class="tile-chart" aria-hidden="true" viewBox="0 0 300 130" preserveAspectRatio="none">
          <path d="M0 ${y(0)}H300" stroke="#525d6b" stroke-dasharray="4 4"/>
          <path d="${d}V${y(0)}H3Z" fill="currentColor" opacity=".11"/>
          <path d="${d}" stroke="currentColor" stroke-width="1.6" vector-effect="non-scaling-stroke" fill="none" stroke-linejoin="round"/>
          <g><path d="M0 0V130" stroke="#aab4be" stroke-dasharray="3 3"/><circle r="3" fill="white"/></g>
        </svg>`;
      const svg=button.querySelector('.tile-chart');
      button.onpointermove=e=>{
        if(e.pointerType!=='mouse'||timer)return;
        const box=svg.getBoundingClientRect();
        const fraction=((e.clientX-box.left)/box.width*300-3)/294;
        inspectTiles(Math.round(Math.min(1,Math.max(0,fraction))*(bars.length-1)));
      };
      button.onpointerleave=()=>inspectTiles(+timeline.value-1);
      button.onclick=()=>{
        versus.value='';
        for(const b of el('modes').children)b.setAttribute('aria-pressed',view===b.dataset.view);
        setGrid(false);
        select(s);
        el('overview').scrollIntoView();
        el('choose-pair').focus({preventScroll:true});
      };
      return {x,y,bars,values,button,point:svg.querySelector('g'),amount:button.querySelector('strong'),change:button.querySelector('b')};
    });
    tiles.replaceChildren(...panels.map(panel=>panel.button));
    el('interval').textContent='Kraken · общая шкала в % · шаг '+(days===1?'5 мин':'1 ч');
    inspectTiles(+timeline.value-1);
  }
  function setGrid(on){
    pause();stopPicking();
    if(on&&document.body.classList.contains('wide'))el('focus-view').click();
    gridOn=on;
    document.querySelector('.terminal').classList.toggle('matrix-mode',on);
    el('matrix').hidden=!on;
    gridButton.setAttribute('aria-pressed',on);
    gridButton.title=on?'Вернуть график':'Восемь графиков';
    if(on)drawTiles();
    else draw();
    el('overview').scrollIntoView();
  }
  gridButton.hidden=false;
  gridButton.onclick=()=>setGrid(!gridOn);
  el('focus-view').addEventListener('click',()=>{if(gridOn)setGrid(false);});
  document.addEventListener('keydown',e=>{
    if(gridOn&&e.key==='Escape'&&!document.querySelector('dialog[open]'))setGrid(false);
  });
  const stream=el('stream'), strip=el('tape');
  const mobile=matchMedia('(max-width: 940px)');
  function placeTape(){
    if(mobile.matches)document.querySelector('.instrument').append(strip);
    else document.querySelector('.terminal').after(strip);
  }
  mobile.addEventListener('change',placeTape);
  placeTape();
  const seconds=dates({hour:'2-digit',minute:'2-digit',second:'2-digit'});
  let live=false,stopFeed,latest=null,problem='',lastTape='',hoverIndex=null;
  function streamStatus(){
    const frozen=timeline.value!==timeline.max||timer||measuring||picking;
    const source=el('source-kind');
    const active=!problem&&!frozen&&latest?.streaming;
    const remaining=el('remaining');
    remaining.hidden=!active||view!=='bars'||!!versus.value;
    if(!remaining.hidden){
      const size=step()*Number(barSize.value||1);
      const left=Math.ceil((size-Date.now()%size)/1000);
      remaining.textContent=[...(left>=3600?[Math.floor(left/3600)]:[]),Math.floor(left/60)%60,left%60].map(n=>String(n).padStart(2,'0')).join(':');
    }
    source.dataset.live=String(!!active);
    source.textContent=frozen?'Просмотр':problem||(!latest?'Подключение':active?'Kraken · LIVE':'Kraken · снимок');
    const shown=updates.get(minutes());
    const t=shown?.seen??closingTime();
    el('asof').textContent=(active?'':stamp.format(t)+' · ')+seconds.format(t)+' UTC';
    el('asof').dateTime=new Date(t).toISOString();
  }
  function applyLatest(){
    if(!live||!latest||problem||timer||timeline.value!==timeline.max||measuring||picking)return;
    const previous=updates.get(minutes());
    if(previous===latest)return;
    const oldPrice=series(current).at(-1)[3];
    updates.set(minutes(),latest);
    const price=series(current).at(-1)[3];
    if(previous?.seen&&price!==oldPrice&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
      el('close').animate([{color:price>oldPrice?'#36dba2':'#ff677f'},{color:'#f4f5f7'}],420);
    }
    list(false);
    updateMetrics();
    if(gridOn){
      if(!tiles.matches(':hover')&&!tiles.contains(document.activeElement))drawTiles();
      setTime();
    }else{
      const index=+range.value;
      draw();
      if(hoverIndex!==null||document.activeElement===range)inspect(index);
    }
    streamStatus();
  }
  function showTrades(trades){
    const rows=trades.get(current);
    strip.hidden=!rows?.length;
    if(strip.hidden)return;
    const key=current+rows[0].timestamp+rows[0].trade_id;
    if(lastTape===key)return;
    lastTape=key;
    strip.querySelector('small').textContent=current+' · UTC';
    strip.querySelector('div').replaceChildren(...rows.map(t=>{
      const item=document.createElement('span');
      item.className=t.side==='buy'?'up':'down';
      item.innerHTML='<time>'+seconds.format(Date.parse(t.timestamp))+'</time><b>'+(t.side==='buy'?'↗ ':'↘ ')+usd(+t.price)+'</b><small>'+Number(t.qty).toLocaleString('ru-RU',{maximumSignificantDigits:5})+'</small>';
      return item;
    }));
  }
  const tapeRows=new Map();
  document.addEventListener('b2w:prints',e=>{
    if(!e.detail){
      tapeRows.clear();strip.hidden=true;lastTape='';
      return;
    }
    for(const tick of e.detail){
      const rows=tapeRows.get(tick.symbol)??[];
      rows.unshift(tick);
      tapeRows.set(tick.symbol,rows.slice(0,5));
    }
  });
  setInterval(()=>{if(live)showTrades(tapeRows);},350);
  function startFeed(){
    stopFeed?.();
    latest=null;problem='';strip.hidden=true;lastTape='';
    streamStatus();
    stopFeed=window.krakenStream.market(symbols,minutes(),packet=>{
      problem='';latest=packet;
      document.dispatchEvent(new CustomEvent('b2w:history',{detail:{packet,step:step()}}));
      applyLatest();streamStatus();
    },message=>{problem=message;streamStatus();});
  }
  function toggleLive(on){
    live=on;
    document.dispatchEvent(new CustomEvent("b2w:stream",{detail:on}));
    pause();stopPicking();
    stream.setAttribute('aria-pressed',String(on));
    stream.title=on?'Остановить поток Kraken':'Подключить поток Kraken';
    stream.querySelector('span').textContent=on?'Пауза':'В эфир';
    stream.querySelector('path').setAttribute('d',on?'M4 2h3v12H4zm5 0h3v12H9z':'M4 2l10 6-10 6z');
    reload.hidden=on;
    el('remaining').hidden=true;
    status.textContent='';
    window.b2wBook.stream(on);
    if(on){rewind();startFeed();}
    else{
      stopFeed?.();strip.hidden=true;
      el('source-kind').dataset.live='false';
      setStamp();
    }
  }
  window.addEventListener('offline',()=>{
    if(!live)return;
    stopFeed?.();
    strip.hidden=true;
    problem='Нет сети';
    streamStatus();
    window.b2wBook.offline();
  });
  window.addEventListener('online',()=>{
    if(!live)return;
    window.b2wBook.stream(true);
    startFeed();
  });
  stream.hidden=false;
  stream.onclick=()=>toggleLive(!live);
  range.addEventListener('pointermove',()=>hoverIndex=+range.value);
  range.addEventListener('pointerleave',()=>hoverIndex=null);

  tiles.addEventListener('pointerleave',()=>{if(gridOn&&live)drawTiles();});
  setInterval(()=>{
    if(!live)return;
    applyLatest();streamStatus();
  },1000);
  list();select(current);
  const preference=new URLSearchParams(location.search).get('live');
  toggleLive(preference==='1'||(preference!=='0'&&location.protocol==='https:'));
  if(live)document.querySelector('[data-layout=book]').click();
  new ResizeObserver(draw).observe(plot);
})();
