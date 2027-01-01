// An explicitly requested snapshot. Never use resting orders as executed prices.
(() => {
  'use strict';
  const el=id=>document.getElementById(id);
  const book=el('book'), data=el('book-data'), state=el('book-state'), refresh=el('book-refresh');
  const money=new Intl.NumberFormat('ru-RU',{minimumFractionDigits:2,maximumFractionDigits:8});
  const size=new Intl.NumberFormat('ru-RU',{maximumSignificantDigits:6});
  const total=new Intl.NumberFormat('ru-RU',{minimumFractionDigits:2,maximumFractionDigits:2});
  const when=new Intl.DateTimeFormat('ru-RU',{hour:'2-digit',minute:'2-digit',second:'2-digit',timeZone:'UTC'});
  let symbol, request;

  function parse(rows,sign){
    if(!Array.isArray(rows)||!rows.length||rows.length>25)throw Error('Invalid side');
    let previous, cumulative=0;
    return rows.map(row=>{
      const price=Number(row[0]),amount=Number(row[1]);
      if(!(price>0&&price<=1e12&&amount>0&&amount<=1e18)
        || (previous!==undefined&&(price-previous)*sign<=0))throw Error('Invalid level');
      previous=price;
      cumulative+=amount;
      return {price,amount,cumulative};
    });
  }

  let pointer=null, limitAt;
  const graph=el('depth'), tip=el('depth-tip');
  function probe(){
    if(pointer===null||!limitAt){tip.hidden=true;return;}
    const {value,sum}=limitAt(pointer);
    tip.hidden=false;
    tip.textContent='$'+money.format(Number(value.toPrecision(7)))+' · '+size.format(sum)+' '+symbol;
    tip.parentElement.style.setProperty('--cursor',pointer*100+'%');
  }
  graph.onpointermove=e=>{
    const rect=graph.getBoundingClientRect();
    pointer=Math.min(1,Math.max(0,(e.clientX-rect.left)/rect.width));
    probe();
  };
  graph.onpointerleave=graph.onpointercancel=()=>{pointer=null;probe();};
  function render(bids,asks){
    const bid=bids[0].price, ask=asks[0].price;
    if(bid>=ask)throw Error('Crossed book');
    const mid=(bid+ask)/2;
    const radius=Math.max(mid-bids.at(-1).price,asks.at(-1).price-mid);
    limitAt=fraction=>{
      const value=mid+(fraction*2-1)*radius;
      const levels=fraction<.5?bids:asks;
      const level=levels.findLast(item=>fraction<.5?item.price>=value:item.price<=value);
      return {value,sum:level?.cumulative??0};
    };
    probe();
    const max=Math.max(bids.at(-1).cumulative,asks.at(-1).cumulative);
    function stairs(rows,color,end){
      const line=rows.map(r=>{
        const x=180+180*(r.price-mid)/radius;
        return 'H'+x+'V'+(94-r.cumulative/max*90);
      }).join('');
      const path='M180 94'+line+'H'+end;
      return `<path d="${path}V94Z" fill="${color}" opacity=".15"/>
        <path d="${path}" stroke="${color}" stroke-width="1.6" fill="none"/>`;
    }
    el('depth').innerHTML=stairs(bids,'var(--gain)',0)+stairs(asks,'var(--loss)',360);
    el('depth-scale').replaceChildren(...[mid-radius,mid,mid+radius].map(value=>{
      const label=document.createElement('span');
      label.textContent=money.format(value);
      return label;
    }));
    el('book-unit').textContent='Объём, '+symbol;
    el('spread').textContent='Спред  $'+money.format(ask-bid)+'  ·  '+((ask-bid)/mid*100).toFixed(4).replace('.',',')+'%';
    const shown=[bids.slice(0,6),asks.slice(0,6)];
    const ceiling=Math.max(...shown.flat().map(level=>level.cumulative));
    function row(level){
      const item=document.createElement('div');
      item.className='book-row';
      item.style.setProperty('--amount',level.cumulative/ceiling*100+'%');
      item.title='Накоплено '+size.format(level.cumulative)+' '+symbol;
      for(const text of [money.format(level.price),size.format(level.amount),total.format(level.price*level.amount)]){
        const cell=document.createElement('span');
        cell.textContent=text;
        item.append(cell);
      }
      return item;
    }
    el('bids').replaceChildren(...shown[0].map(row));
    el('asks').replaceChildren(...shown[1].reverse().map(row));
    const share=Math.round(100*bids.at(-1).cumulative/(bids.at(-1).cumulative+asks.at(-1).cumulative));
    const pressure=el('pressure');
    pressure.firstElementChild.textContent='Покупки '+share+'%';
    pressure.lastElementChild.textContent=(100-share)+'% Продажи';
    pressure.style.setProperty('--share',share+'%');
    data.hidden=false;
  }

  async function load(){
    if(request||!symbol||book.hidden)return;
    const controller=new AbortController();
    request=controller;
    const timeout=setTimeout(()=>controller.abort(),10000);
    refresh.disabled=true;
    if(!live)data.hidden=true;
    state.textContent='Запрос к Kraken…';
    const pair=({BTC:'XBT',DOGE:'XDG'}[symbol]||symbol)+'USD';
    try{
      const response=await fetch('https://api.kraken.com/0/public/Depth?pair='+pair+'&count=25',{
        cache:'no-store',credentials:'omit',redirect:'error',referrerPolicy:'no-referrer',signal:controller.signal
      });
      if(!response.ok)throw Error('Kraken '+response.status);
      const json=await response.json();
      if(controller!==request)return;
      if(json.error?.length||!json.result)throw Error('Kraken error');
      const side=json.result[pair]??json.result[symbol+'USD']??json.result['X'+pair.slice(0,-3)+'ZUSD'];
      render(parse(side.bids,-1),parse(side.asks,1));
      state.textContent=(live?'Снимок · ':'Получено в ')+when.format(Date.now())+' UTC';
    }catch{
      if(request===controller){data.hidden=true;state.textContent='Стакан недоступен. Попробуй обновить позже.';}
    }finally{
      clearTimeout(timeout);
      if(request===controller){request=null;refresh.disabled=false;}
    }
  }
  function reset(){
    request?.abort();
    request=null;
    refresh.disabled=false;
    data.hidden=true;
    pointer=null;probe();
    state.textContent='Запроси новый снимок для этой пары.';
    el('book-pair').textContent=symbol+' / USD · Kraken';
  }
  let live=false,stopSocket,pending,poll,deadline;
  function stop(){
    stopSocket?.();
    stopSocket=null;
    clearTimeout(pending);pending=null;
    clearTimeout(deadline);
    clearInterval(poll);
    poll=null;
    reset();
  }
  // Kraken CRC32 uses all significant trailing decimal places, asks then bids.
  function checksum(rows){
    let crc=-1;
    for(const text of rows.flat()){
      for(const digit of text.replace('.','').replace(/^0+/,'')){
        crc^=digit.charCodeAt(0);
        for(let i=0;i<8;i++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);
      }
    }
    return (~crc)>>>0;
  }
  function start(){
    stop();
    if(book.hidden)return;
    if(!live){load();return;}
    state.textContent='Подключение к Kraken…';
    const bids=new Map(),asks=new Map();
    let synced=false;
    function fallback(){
      synced=false;
      clearTimeout(pending);pending=null;
      if(poll)return;
      state.textContent='Нет потока · запрашиваем снимок';
      data.hidden=true;
      load();
      poll=setInterval(load,5000);
    }
    function side(map,items,direction){
      for(const {price,qty} of items){
        if(!(+price>0&&+qty>=0))throw Error('Invalid level');
        if(+qty===0)map.delete(+price);
        else map.set(+price,[price,qty]);
      }
      const keys=[...map.keys()].sort((a,b)=>direction*(a-b));
      for(const key of keys.slice(25))map.delete(key);
      return keys.slice(0,25).map(k=>map.get(k));
    }
    deadline=setTimeout(fallback,9000);
    stopSocket=window.krakenStream.connect([{channel:'book',symbol:[symbol+'/USD'],depth:25,snapshot:true}],(msg,raw)=>{
      if(msg.channel!=='book')return;
      const packet=JSON.parse(raw.replace(/("(?:price|qty)"\s*:\s*)([0-9.]+)(?=\s*[,}])/g,'$1"$2"')).data[0];
      if(packet.symbol!==symbol+'/USD')return;
      if(msg.type==='snapshot'){bids.clear();asks.clear();}
      else if(!synced)throw Error('Missing snapshot');
      const buy=side(bids,packet.bids||[],-1), sell=side(asks,packet.asks||[],1);
      if(!buy.length||!sell.length||+buy[0][0]>=+sell[0][0]||
         checksum([...sell.slice(0,10),...buy.slice(0,10)])!==packet.checksum)throw Error('Book mismatch');
      if(!synced){
        clearInterval(poll);poll=null;
        clearTimeout(deadline);
        request?.abort();request=null;
        refresh.disabled=false;
        synced=true;
      }
      if(pending)return;
      pending=setTimeout(()=>{
        pending=null;
        const sorted=(map,sign)=>[...map.values()].sort((a,b)=>sign*(a[0]-b[0]));
        render(parse(sorted(bids,-1),-1),parse(sorted(asks,1),1));
        state.textContent='В эфире · '+when.format(Date.now())+' UTC';
      },140);
    },fallback);
  }
  refresh.onclick=start;
  window.b2wBook={
    offline(){
      stop();
      state.textContent='Нет сети';
    },
    stream(on){
      live=on;
      if(!book.hidden)start();
    },
    select(next){
      if(next===symbol)return;
      symbol=next;
      if(live)start();else reset();
    },
    toggle(open){
      if(open===!book.hidden)return;
      book.hidden=!open;
      if(open)start();else stop();
    }
  };
})();
