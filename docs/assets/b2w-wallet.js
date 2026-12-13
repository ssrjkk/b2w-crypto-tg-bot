/* B2W Web3 lab: read-only injected EIP-1193 wallet on Base Sepolia. */
(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  const chain='0x14a34';
  let provider=null,account=null,epoch=0,connected=false,requestingPermission=false;
  const address=v=>typeof v==='string'&&/^0x[0-9a-fA-F]{40}$/.test(v);
  const quantity=v=>typeof v==='string'&&/^0x(?:0|[1-9a-fA-F][0-9a-fA-F]{0,63})$/.test(v);
  function eth(v){
    const digits=BigInt(v).toString().padStart(19,'0');
    const decimals=digits.slice(-18).replace(/0+$/,'');
    return digits.slice(0,-18)+(decimals?'.'+decimals:'')+' ETH (testnet)';
  }
  async function rpc(p,method,params,timeout=15000){
    let timer;
    try{
      return await Promise.race([
        Promise.resolve().then(()=>p.request(params?{method,params}:{method})),
        new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('timeout')),timeout);})
      ]);
    }finally{clearTimeout(timer);}
  }
  function clear(message){
    ++epoch;connected=false;account=null;requestingPermission=false;unbind();
    $('wallet-address').textContent='—';$('wallet-balance').textContent='—';
    $('wallet-status').textContent=message;
    $('wallet-connect').disabled=false;$('wallet-refresh').disabled=true;$('wallet-disconnect').disabled=true;
  }
  let listeners=[];
  function unbind(){
    const old=provider;
    provider=null;
    for(const [event,handler] of listeners){
      try{old?.removeListener?.(event,handler);}catch{}
    }
    listeners=[];
  }
  function bind(next){
    if(provider===next)return;
    unbind();
    provider=next;
    if(typeof next.on==='function'){
      for(const event of ['accountsChanged','chainChanged','disconnect']){
        const handler=()=>{
          if(provider!==next)return;
          // Only accountsChanged can be a normal side effect of permission.
          if(event==='accountsChanged'&&requestingPermission)return;
          if(connected||$('wallet-connect').disabled)
            clear('Кошелёк или сеть изменились. Подключись заново для проверки.');
        };
        listeners.push([event,handler]);next.on(event,handler);
      }
    }
  }
  async function readBalance(requestAccounts){
    const ticket=++epoch;
    $('wallet-connect').disabled=true;$('wallet-refresh').disabled=true;
    $('wallet-disconnect').disabled=false;
    $('wallet-balance').textContent='—';$('wallet-status').textContent='Проверяем сеть и баланс…';
    try{
      const p=provider;
      if(!p||p!==window.ethereum||typeof p.request!=='function')throw Error('provider');
      const firstChain=await rpc(p,'eth_chainId');
      if(ticket!==epoch)return;
      if(firstChain!==chain){clear('Выбери Base Sepolia (84532) в кошельке вручную. Основная сеть не поддерживается.');return;}
      requestingPermission=requestAccounts;
      const list=await rpc(p,requestAccounts?'eth_requestAccounts':'eth_accounts',undefined,requestAccounts?120000:15000);
      if(ticket!==epoch)return;
      requestingPermission=false;
      if(!Array.isArray(list)||!address(list[0])){clear('Адрес недоступен. Подключи аккаунт в кошельке.');return;}
      const selected=list[0];
      if(!requestAccounts&&selected.toLowerCase()!==account?.toLowerCase()){clear('Аккаунт изменился. Подключись заново.');return;}
      const actualChain=await rpc(p,'eth_chainId');
      if(ticket!==epoch)return;
      if(actualChain!==chain){clear('Сеть изменилась. Выбери Base Sepolia.');return;}
      const balance=await rpc(p,'eth_getBalance',[selected,'latest']);
      if(ticket!==epoch)return;
      const [finalChain,finalAccounts]=await Promise.all([rpc(p,'eth_chainId'),rpc(p,'eth_accounts')]);
      if(ticket!==epoch)return;
      if(p!==window.ethereum||finalChain!==chain||!Array.isArray(finalAccounts)||!address(finalAccounts[0])||finalAccounts[0].toLowerCase()!==selected.toLowerCase()){
        clear('Сеть или аккаунт изменились во время запроса.');return;
      }
      if(!quantity(balance))throw Error('balance');
      account=selected;connected=true;
      $('wallet-address').textContent=account;$('wallet-balance').textContent=eth(balance);
      $('wallet-status').textContent='Base Sepolia · 84532 · прочитано в '+new Date().toLocaleTimeString('ru-RU')+'.';
      $('wallet-refresh').disabled=false;
    }catch(error){
      if(ticket!==epoch)return;
      clear(error?.code===4001?'Подключение отклонено пользователем.':error?.message==='timeout'?'Кошелёк не ответил вовремя. Проверь расширение перед повторным подключением.':'Не удалось прочитать кошелёк. Проверь расширение и сеть.');
    }
  }
  $('wallet-connect').disabled=false;
  $('wallet-connect').addEventListener('click',()=>{
    const next=window.ethereum;
    if(!next||typeof next.request!=='function'){clear('Совместимое браузерное расширение кошелька не найдено.');return;}
    try{bind(next);void readBalance(true);}catch{clear('Не удалось подключить провайдер кошелька.');}
  });
  $('wallet-refresh').addEventListener('click',()=>{if(connected)void readBalance(false);});
  $('wallet-disconnect').addEventListener('click',()=>clear('Локальное подключение сброшено. Разрешение можно отозвать в самом кошельке.'));
})();
