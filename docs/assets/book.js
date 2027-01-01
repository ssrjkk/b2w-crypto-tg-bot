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

  function render(bids,asks){
    const bid=bids[0].price, ask=asks[0].price;
    if(bid>=ask)throw Error('Crossed book');
    const mid=(bid+ask)/2;
    const radius=Math.max(mid-bids.at(-1).price,asks.at(-1).price-mid);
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
    data.hidden=false;
  }

  async function load(){
    if(request||!symbol||book.hidden)return;
    const controller=new AbortController();
    request=controller;
    const timeout=setTimeout(()=>controller.abort(),10000);
    refresh.disabled=true;
    data.hidden=true;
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
      state.textContent='Получено в '+when.format(Date.now())+' UTC';
    }catch{
      if(request===controller)state.textContent='Стакан недоступен. Попробуй обновить позже.';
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
    state.textContent='Запроси новый снимок для этой пары.';
    el('book-pair').textContent=symbol+' / USD · Kraken';
  }
  refresh.onclick=load;
  window.b2wBook={
    select(next){
      if(next===symbol)return;
      symbol=next;
      reset();
    },
    toggle(open){
      if(open===!book.hidden)return;
      book.hidden=!open;
      if(open)load();
      else reset();
    }
  };
})();
