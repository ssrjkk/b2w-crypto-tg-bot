'use strict';
const threshold = document.getElementById('threshold');
const signal = document.getElementById('signal-result');
const price = [64500, 65030, 64800, 65350, 65100, 65550, 66000, 66600, 66350, 67150, 67400, 67520];
const fmt = new Intl.NumberFormat('ru-RU');
const x = i => 6 + i * 28;
const y = n => 108 - (n - 64000) / 5000 * 96;
const trace = document.getElementById('demo-trace');
const line = document.getElementById('threshold-line');
const dot = document.getElementById('crossing');
trace.setAttribute('points', price.map((n, i) => x(i) + ',' + y(n).toFixed(2)).join(' '));
function updateSignal() {
  const n = Number(threshold.value);
  document.getElementById('threshold-value').textContent = fmt.format(n);
  threshold.setAttribute('aria-valuetext', fmt.format(n) + ' долларов США');
  const hit = price.findIndex((p, i) => i > 0 && price[i - 1] < n && p >= n);
  const status = hit >= 0 ? 'Порог пересечён' : price[0] >= n ? 'Цена уже на пороге или выше в начале примера' : 'Порог не достигнут';
  if (signal.textContent !== status) signal.textContent = status;
  signal.dataset.crossed = String(hit >= 0);
  document.getElementById('graph-description').textContent = 'Учебная цена от ' + fmt.format(price[0]) + ' до ' + fmt.format(price.at(-1)) + ' USD. Порог ' + fmt.format(n) + ' USD. ' + status + '.';
  line.setAttribute('d', 'M5 ' + y(n) + 'H315');
  dot.setAttribute('visibility', hit >= 0 ? 'visible' : 'hidden');
  if (hit >= 0) {
    const fraction = (n - price[hit - 1]) / (price[hit] - price[hit - 1]);
    dot.setAttribute('cx', x(hit - 1) + 28 * fraction);
    dot.setAttribute('cy', y(n));
  }
}
document.getElementById('demo-help').textContent = 'Двигай ползунок. Ничего не отправляется в Telegram.';
threshold.disabled = false;
threshold.addEventListener('input', updateSignal);
updateSignal();
function updateMix() {
  const btc = Number(document.querySelector('[name="mix"]:checked').value);
  document.getElementById('mix-btc').style.width = btc + '%';
  document.getElementById('mix-result').textContent = 'BTC ' + btc + '% · ETH ' + (100 - btc) + '%';
}
for (const n of document.querySelectorAll('[name="mix"]')) {
  n.disabled = false;
  n.addEventListener('change', updateMix);
}
updateMix();
