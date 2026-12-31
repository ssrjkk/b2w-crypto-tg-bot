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
  const usd=n=>n.toLocaleString('ru-RU',{minimumFractionDigits:2,maximumFractionDigits:n<1?6:n<10?4:2});
  const pct=n=>(n>=0?'+':'−')+Math.abs(n).toFixed(2).replace('.',',')+'%';
  const move=a=>100*(a.at(-1)[3]/a[0][0]-1);
  const extent=(a,i,fn)=>fn(...a.map(row=>row[i]));
  const series=s=>days===1?snapshot.day[s]:snapshot.series[s].slice(-24*days);
  const step=()=>days===1?300000:3600000;
  const plot=el('plot'), range=el('scrub'), tip=el('readout');
  let current='BTC',days=1,view='line',order=0,geometry;
  el('asof').textContent=stamp.format(snapshot.end)+' · '+clock.format(snapshot.end)+' UTC';
  el('asof').dateTime=new Date(snapshot.end).toISOString();
  document.querySelector('.terminal').hidden=false;

  function spark(a) {
    const values=a.filter((_,i)=>i%Math.ceil(a.length/50)===0||i===a.length-1).map(r=>r[3]);
    const lo=Math.min(...values),span=Math.max(...values)-lo||1;
    const points=values.map((v,i)=>[i*83/(values.length-1),25-22*(v-lo)/span].map(x=>x.toFixed(1)).join(',')).join(' ');
    return '<svg class="spark" aria-hidden="true" viewBox="0 0 83 28"><polyline points="'+points+'" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>';
  }
  function list(){
    const keys=Object.keys(coins);
    if(order)keys.sort((a,b)=>order*(move(series(b))-move(series(a))));
    el('sort-archive').textContent=(days===1?'24 ч':days+' д')+[' ↕',' ↓',' ↑'][order===0?0:order===1?1:2];
    el('coins').replaceChildren(...keys.map(s=>{
      const a=series(s), change=move(a);
      const b=document.createElement('button');
      b.type='button'; b.dataset.sym=s;
      b.className=change<0?'down':'up';
      b.setAttribute('aria-pressed',s===current);
      b.innerHTML='<span class="identity">'+icon(s)+'<span>'+s+'<small>'+coins[s][0]+'</small></span></span>'+
        spark(a)+'<span>'+usd(a.at(-1)[3])+'</span><span class="pct">'+pct(change)+'</span>';
      return b;
    }));
  }
  function select(s){
    current=s;
    for(const b of el('coins').children)b.setAttribute('aria-pressed',b.dataset.sym===s);
    const a=series(s),change=move(a);
    el('symbol-icon').innerHTML=icon(s);
    el('pair').textContent=coins[s][0];
    el('ticker').textContent=s+' / USD';
    el('close').textContent='$'+usd(a.at(-1)[3]);
    el('delta').className=change<0?'down':'up';
    el('delta').textContent=pct(change)+' · '+(days===1?'24 ч':days+' д');
    el('open').textContent=usd(a[0][0]);
    el('high').textContent=usd(extent(a,1,Math.max));
    el('low').textContent=usd(extent(a,2,Math.min));
    el('volume-label').textContent='Объём, '+s;
    el('volume').textContent=a.reduce((v,r)=>v+r[4],0).toLocaleString('ru-RU',{notation:'compact',maximumFractionDigits:2});
    plot.setAttribute('aria-label',s+' / USD · архив Kraken · '+pct(change));
    draw();
  }
  function draw(){
    const a=series(current), n=a.length, width=plot.clientWidth, height=plot.clientHeight;
    if(width<120)return;
    const w=width-(width<500?68:88), h=height-30, top=15, bottom=h-58;
    const hi=extent(a,1,Math.max),lo=extent(a,2,Math.min),maxVolume=extent(a,4,Math.max)||1;
    const x=i=>(i+.5)*w/n, y=v=>top+(hi-v)/(hi-lo||1)*(bottom-top);
    const stroke=move(a)<0?'var(--loss)':'var(--gain)';

    range.style.width=w+'px'; tip.hidden=true;
    range.setAttribute('aria-valuetext',usd(a.at(-1)[3])+' USD · '+clock.format(snapshot.end)+' UTC');
    const parts=['<defs><linearGradient id="wash" x2="0" y2="1"><stop stop-color="'+stroke+'" stop-opacity=".22"/><stop offset="1" stop-color="'+stroke+'" stop-opacity="0"/></linearGradient></defs>'];
    const ticks=width<500?3:6;
    for(let i=0;i<=ticks;i++){
      const left=w*i/ticks, at=snapshot.end-(1-i/ticks)*n*step();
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
    const count=view==='bars'?(days===1?3:days/7*2)*(width<500?2:1):1;
    const groups=[];
    for(let i=0;i<n;i+=count){
      const batch=a.slice(i,i+count);
      groups.push([x(i+(batch.length-1)/2),batch[0][0],extent(batch,1,Math.max),extent(batch,2,Math.min),batch.at(-1)[3],batch.reduce((sum,r)=>sum+r[4],0)]);
    }
    geometry={w,groups,y,count};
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
    parts.push('<path stroke="'+stroke+'" opacity=".6" stroke-dasharray="3 5" d="M0 '+lastY+'H'+w+'"/><rect x="'+w+'" y="'+(lastY-11)+'" width="'+(width-w)+'" height="22" fill="'+stroke+'" rx="3"/><text class="tag" x="'+((width+w)/2)+'" y="'+(lastY+4)+'" text-anchor="middle">'+usd(a.at(-1)[3])+'</text><g id="mark" visibility="hidden"><path stroke="#aaa" stroke-dasharray="3 3" d="M0 0V'+h+'"/><circle r="4" fill="white"/></g>');
    plot.innerHTML=parts.join('');
  }
  function inspect(i){
    const {groups,y,w,count}=geometry;
    i=Math.max(0,Math.min(i,groups.length-1));
    const [cx,o,hi,lo,close]=groups[i];
    const at=snapshot.end-(groups.length-1-i)*count*step();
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
  function clear(){ el('mark')?.setAttribute('visibility','hidden');tip.hidden=true; }
  range.oninput=()=>inspect(+range.value);
  range.onpointermove=e=>{
    if(e.pointerType==='mouse')inspect(Math.floor(e.offsetX/geometry.w*geometry.groups.length));
  };
  range.onpointerleave=clear;range.onblur=clear;
  el('coins').onclick=e=>{
    const b=e.target.closest('button');
    if(!b)return;
    select(b.dataset.sym);
    if(matchMedia('(max-width: 940px)').matches)el('overview').scrollIntoView();
  };
  el('sort-archive').onclick=()=>{order=order===1?-1:order===-1?0:1;list();};
  el('pair-portfolio').onclick=()=>{
    if (!el('local-quantity').value && !el('local-cost').value) el('local-asset').value=coins[current][1];
  };
  el('pair-alert').onclick=()=>{
    if (!el('local-alert-threshold').value) el('local-alert-asset').value=coins[current][1];
  };
  for(const group of ['ranges','modes'])el(group).onclick=e=>{
    const b=e.target.closest('button');
    if(!b)return;
    for(const item of el(group).children)item.setAttribute('aria-pressed',item===b);
    if(group==='ranges'){days=+b.dataset.days;list();select(current);}
    else {view=b.dataset.view;draw();}
  };
  list();select(current);
  new ResizeObserver(draw).observe(plot);
})();
