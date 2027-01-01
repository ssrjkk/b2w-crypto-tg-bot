// Public spot data only. Private workspace values never enter a subscription.
(() => {
  'use strict';
  function connect(subscriptions, receive, disconnected) {
    let socket, retry, watchdog, delay=1500, stopped=false;
    function open(){
      if(stopped)return;
      const ws=new WebSocket('wss://ws.kraken.com/v2');
      socket=ws;
      const last=Date.now();
      const arm=()=>{
        clearTimeout(watchdog);
        watchdog=setTimeout(fail,14000);
      };
      function fail(){
        if(stopped||socket!==ws)return;
        socket=null;
        clearTimeout(watchdog);
        ws.close();
        disconnected();
        if(Date.now()-last>30000)delay=1500;
        retry=setTimeout(open,delay+Math.random()*800);
        delay=Math.min(30000,delay*2);
      }
      arm();
      ws.onopen=()=>{
        for(const params of subscriptions)ws.send(JSON.stringify({method:'subscribe',params}));
      };
      ws.onclose=ws.onerror=fail;
      ws.onmessage=e=>{
        if(stopped||socket!==ws)return;
        arm();
        try{
          const data=JSON.parse(e.data);
          if(data.success===false)throw Error('Rejected');
          if(data.type==='snapshot'||data.type==='update')receive(data,e.data);
        }catch{fail();}
      };
    }
    open();
    return ()=>{
      stopped=true;
      clearTimeout(retry);
      clearTimeout(watchdog);
      socket?.close();
    };
  }

  function market(symbols,minutes,render,report){
    const step=minutes*60000, count=minutes===5?288:672;
    const series=new Map(symbols.map(s=>[s,new Map()]));
    const received=new Set();
    const pairs=symbols.map(s=>s+'/USD');
    let stopped=false, ready=false, dirty=false, retry, controller, loading=false, lastEnd=0;
    function publish(){
      if(!dirty||!ready||stopped)return;
      const last=Math.floor(Date.now()/step)*step;
      const result={};
      for(const [s,bars] of series){
        const rows=[];
        for(let i=count-1;i>=0;i--){
          const at=last-step*i;
          let bar=bars.get(at);
          if(!bar){
            // Kraken emits a candle on trade events only. Carry the last close
            // across a new interval without trades, never across missing history.
            if(i!==0||!lastEnd||lastEnd!==last||received.size!==symbols.length)return;
            const prev=rows.at(-1)[3];
            bar=[prev,prev,prev,prev,0];
            bars.set(at,bar);
          }
          rows.push(bar);
        }
        result[s]=rows;
        for(const t of bars.keys())if(t<last-step*count)bars.delete(t);
      }
      lastEnd=last+step;
      dirty=false;
      render({end:lastEnd,result,seen:Date.now(),streaming:received.size===symbols.length});
    }
    async function history(){
      if(stopped||loading)return;
      loading=true;
      controller=new AbortController();
      const timeout=setTimeout(()=>controller.abort(),19000);
      try{
        const packets=await Promise.all(symbols.map(async(s,i)=>{
          await new Promise(resolve=>setTimeout(resolve,i*420));
          if(stopped)throw Error('Stopped');
          return window.readCandles(s,minutes,true,controller.signal);
        }));
        if(stopped)return;
        const latest=Math.floor(Date.now()/step)*step;
        for(const [i,bars] of packets.entries()){
          const dest=series.get(symbols[i]);
          for(const [at,row] of bars){
            if(!dest.has(at)||dest.get(at)[4]<=row[4])dest.set(at,row);
          }
        }
        for(const bars of series.values()){
          for(let i=0;i<count;i++)if(!bars.has(latest-step*i))throw Error('Gap');
        }
        ready=dirty=true;
        publish();
      }catch{
        controller.abort();
        if(!stopped)report('Нет истории');
      }finally{
        clearTimeout(timeout);
        loading=false;
        if(!stopped&&(!ready||received.size<symbols.length))retry=setTimeout(history,15000);
      }
    }
    const close=connect([
      {channel:'ohlc',interval:minutes,symbol:pairs,snapshot:true}
    ],msg=>{
      if(msg.channel!=='ohlc')return;
      for(const row of msg.data){
        const s=row.symbol.split('/')[0],at=Date.parse(row.interval_begin);
        const {open:o,high:h,low:l,close:c,volume:v}=row;
        if(!series.has(s)||row.interval!==minutes||!Number.isFinite(at)||at%step||at>Date.now()+30000||
          ![o,h,l,c,v].every(Number.isFinite)||l<=0||Math.min(o,c)<l||Math.max(o,c)>h||v<0)throw Error('Invalid OHLC');
        const bars=series.get(s);
        if(!bars.has(at)||bars.get(at)[4]<=v)bars.set(at,[o,h,l,c,v]);
        received.add(s);
        dirty=true;
      }
    },()=>{
      const hadStream=received.size>0;
      received.clear();
      if(!hadStream&&ready)return;
      ready=false;
      report('Переподключение');
      clearTimeout(retry);
      retry=setTimeout(history,1800);
    });
    const timer=setInterval(()=>{
      if(!ready)return;
      const now=Date.now();
      if(lastEnd&&now>=lastEnd){
        if(now-lastEnd>=step||received.size!==symbols.length){
          ready=false;
          report('Синхронизация');
          clearTimeout(retry);
          history();
          return;
        }
        dirty=true;
      }
      publish();
    },450);
    history();
    return ()=>{
      stopped=true;
      controller?.abort();
      close();
      clearTimeout(retry);
      clearInterval(timer);
    };
  }
  // The trade subscription survives chart changes and replay. Snapshots provide
  // a baseline only. Deliver every new print, including equal-millisecond trades.
  function trades(symbols,onBatch,onReset){
    const pairs=symbols.map(s=>s+'/USD');
    const seen=new Map();
    return connect([{channel:'trade',symbol:pairs,snapshot:true}],msg=>{
      if(msg.channel!=='trade')return;
      const snapshot=msg.type==='snapshot';
      const batch=[];
      for(const row of msg.data){
        const {symbol,price,qty,trade_id:id,timestamp,side}=row;
        const at=Date.parse(timestamp);
        if(!pairs.includes(symbol)||!Number.isSafeInteger(id)||id<0||
          !Number.isFinite(price)||price<=0||price>1e12||!Number.isFinite(qty)||qty<=0||
          !Number.isFinite(at)||!['buy','sell'].includes(side))throw Error('Invalid trade');
        batch.push({symbol:symbol.split('/')[0],price,qty,trade_id:id,timestamp,at,side});
      }
      batch.sort((a,b)=>a.trade_id-b.trade_id);
      const accepted=batch.filter(t=>{
        if((seen.get(t.symbol)??-1)>=t.trade_id)return false;
        seen.set(t.symbol,t.trade_id);
        return true;
      });
      if(accepted.length)onBatch(accepted,snapshot);
    },()=>{seen.clear();onReset();});
  }
  window.krakenStream={connect,market,trades};
})();
