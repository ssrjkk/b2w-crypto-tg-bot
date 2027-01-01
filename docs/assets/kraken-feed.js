// Public OHLC. Never write these observations into the personal workspace.
(() => {
  'use strict';
  async function readCandles(symbol, minutes, includeOpen=false, signal) {
    const pair = (symbol === 'BTC' ? 'XBT' : symbol) + 'USD';
    const response = await fetch('https://api.kraken.com/0/public/OHLC?pair='+pair+'&interval='+minutes, {
      credentials:'omit', redirect:'error', referrerPolicy:'no-referrer', cache:'no-store',
      signal:signal??AbortSignal.timeout(10000)
    });
    if (!response.ok) throw new Error('Kraken HTTP '+response.status);
    const data = await response.json();
    if (data.error?.length || !data.result) throw new Error('No candles');
    const rows = data.result[symbol==='DOGE'?'XDGUSD':pair] ?? data.result[pair] ?? data.result['X'+pair.slice(0,-3)+'ZUSD'];
    if (!Array.isArray(rows) || rows.length < 2 || rows.length > 721) throw new Error('Invalid series');
    const bars = new Map();
    // The last Kraken interval is still open, even on an interval boundary.
    for (const row of includeOpen?rows:rows.slice(0,-1)) {
      const at = row[0]*1000;
      const [o,h,l,c,v] = [1,2,3,4,6].map(i=>Number(row[i]));
      if (!Number.isSafeInteger(at) || at%(minutes*60000) || bars.has(at)
          || !(l>=1e-12 && l<=Math.min(o,c) && Math.max(o,c)<=h && h<=1e12 && v>=0 && v<=1e18)) {
        throw new Error('Invalid candle');
      }
      bars.set(at,[o,h,l,c,v]);
    }
    return bars;
  }

  window.readCandles=readCandles;
  window.fetchBoard = async function(symbols, minutes, progress) {
    const interval = minutes*60000, count = minutes===5 ? 288 : 672;
    const series = {};
    let end = Infinity;
    for (const [i,s] of symbols.entries()) {
      if (i) await new Promise(resolve=>setTimeout(resolve,1050));
      progress(i+1);
      series[s] = await readCandles(s,minutes);
      end = Math.min(end, Math.max(...series[s].keys())+interval);
    }
    // All eight returns must refer to the same time window, including across the hour.
    if (end>Date.now()+30000 || Date.now()-end>interval+120000) throw new Error('Stale series');
    const result = {};
    for (const s of symbols) {
      result[s] = Array.from({length:count},(_,i)=>{
        const bar = series[s].get(end-(count-i)*interval);
        if (!bar) throw new Error('Incomplete series');
        return bar;
      });
    }
    return {end,result};
  };
})();
