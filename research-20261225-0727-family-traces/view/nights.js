'use strict';
const experiment = null /*evidence*/;
const $ = id => document.getElementById(id);
const one = n => Number(n).toFixed(1);
const pad = n => String(n).padStart(2,'0');
const time = t => pad(Math.floor(t/3600)) + ':' + pad(Math.floor(t/60)%60);
const scope = experiment.cohort.indoor_outdoor;
const panel = experiment.cohort.clock;
const homeLabels = experiment.samples.map(s=>s.home);
let pos = 0, show = false, span = 5;

function choose(id, i) {
  Array.from($(id).children).forEach((b,j)=>b.setAttribute('aria-pressed', String(j===i)));
}

function drawExample() {
  const sample = experiment.samples[pos];
  const rows = sample.nights;
  const vals = key => rows.map(r=>r[key]);
  const range = key => Math.max(...vals(key))-Math.min(...vals(key));
  const first = 900*Math.floor(Math.min(...vals('seconds'))/900);
  const last = 900*Math.ceil(Math.max(...vals('seconds'))/900);
  const duration = range('seconds');
  choose('homes',pos);
  choose('modes',Number(show));
  document.body.dataset.view = show ? 'truth' : 'gateway';
  $('from').textContent = time(first);
  $('to').textContent = time(last);
  document.querySelector('#trace tbody').innerHTML = rows.map(r=>{
    const left = 100*(r.seconds-first)/(last-first);
    const cls = show ? (r.actor===1 ? 'base' : 'alt') : '';
    const who = show ? '成员 '+r.actor : '';
    return `<tr class="${cls}"><td>${r.day}</td><td aria-hidden="true">
      <div class="track" style="--at:${left}%"></div></td><td>${r.clock}</td>
      <td>${r.target}°</td><td>${one(r.indoor)}°</td><td>${one(r.outdoor)}°</td>
      <td class="owner">${who}</td></tr>`;
  }).join('');
  $('caption').textContent = `五晚的开机消息最早和最晚相差 ${Math.floor(duration/60)} 分 ${duration%60} 秒，设温跨度 ${range('target')}°C。温度列均为摄氏度，环境读数取自开机消息之前。`;
  const reported = `室内跨度 ${one(range('indoor'))}°C，室外跨度 ${one(range('outdoor'))}°C`;
  const actual = `室内跨度 ${sample.inside.toFixed(2)}°C，室外跨度 ${sample.outside.toFixed(2)}°C`;
  document.querySelector('aside').dataset.valid = show && !sample.valid ? 'no' : 'yes';
  $('status').textContent = show ? '模拟记录 · 仅供核对' : '网关记录 · ' + sample.home;
  if (show) {
    $('verdict').textContent = sample.valid ? '温度相近，开机人换了' : '室外温差越过了 4°C';
    const who = vals('actor').map(n=>'成员 '+n);
    const split = who[0]===who[1] && who[1]!==who[2] && who[2]===who[3] && who[3]===who[4];
    const people = split ? `前两晚由${who[0]} 开机，后三晚由${who[2]} 开机。` : `五晚有 ${new Set(who).size} 位家人先后开机。`;
    $('explain').textContent = people + '按模拟开机时刻核对，' + actual + '。' +
      (sample.valid ? '两项都在范围内。' : `网关读数的室外跨度只有 ${one(range('outdoor'))}°C。`);
    $('context').textContent = `每户只看首次符合的五晚。${scope.first} 户里有 ${scope.first_confirmed} 户按开机时温度复核仍符合，其中 ${scope.first_confirmed_mixed} 户换过人。`;
  } else {
    $('verdict').textContent = '五晚相似，开机人未知';
    $('explain').textContent = `网关读数的${reported}。开机模式、时刻和温度均符合筛选条件。设备没有上报谁按了遥控器。`;
    $('context').textContent = `有 ${scope.installed} 户装齐空调和室内外温度通道，${scope.first} 户出现过这样的五晚。切到“核对模拟真值”可查看这户的开机人。`;
  }
}

const controls = [
  ['annual_weekday','全年同星期几'],
  ['local_weekday','四周内同星期几'],
  ['fixed_dates','再固定日期和模式']
];

function drawOrder(){
  const rows = experiment.calendar.filter(r=>Number(r.days)===span);
  const stat=(name, key)=>rows.find(r=> r.control===name && r.metric===key);
  const real=Number(stat('fixed_dates','homes').observed);
  const all=Number(stat('fixed_dates','windows').observed);
  choose('span',[3,5,7].indexOf(span));
  $('scope').textContent = `这里看装有空调状态通道的 ${panel.installed} 户，不限制环境温度。按连续 ${span} 晚的同一模式、相近时刻和设温筛选，原顺序共 ${all} 段。各组重排 ${experiment.draws.toLocaleString('zh-CN')} 次，条形长度为平均户数。`;
  function bar(name,kept,added,total){
    const title = `${name}，原有 ${one(kept)} 户，新出现 ${one(added)} 户`;
    return `<div class="bar" title="${title}"><span>${name}</span>
      <div class="rail" role="img" aria-label="${title}">
        <span style="width:${100*kept/real}%"></span><span style="width:${100*added/real}%"></span>
      </div><strong>${total} 户</strong></div>`;
  }
  $('bars').innerHTML = bar('原顺序',real,0,real) + controls.map(([key,name])=>bar(name,
    +stat(key,'same_homes').mean,+stat(key,'new_homes').mean,one(stat(key,'homes').mean))).join('');
  const same = stat('fixed_dates','same_homes');
  const sameWindows = stat('fixed_dates','same_windows');
  const added = stat('fixed_dates','new_homes');
  $('insight').textContent = `保留开机日期和模式后，原来 ${real} 户中平均仍有 ${one(same.mean)} 户满足条件，另有 ${one(added.mean)} 户新满足。要求连家庭和起止日期都相同，原先 ${all} 段平均还剩 ${one(sameWindows.mean)} 段。`;
  document.querySelector('#intervals tbody').innerHTML = controls.map(([key,name])=>{
    const r=stat(key,'homes');
    return `<tr><td>${name}</td><td>${r.median}</td><td>${r.low}–${r.high}</td><td>${one(stat(key,'same_windows').mean)}</td></tr>`;
  }).join('');
}

homeLabels.forEach((name,i)=>{
  const button = document.createElement('button');
  button.textContent = name;
  button.addEventListener('click',()=>{pos=i;drawExample();});
  $('homes').append(button);
});
Array.from($('span').children).forEach((b,i)=>b.addEventListener('click',()=>{
  span=[3,5,7][i];drawOrder();
}));
$('only').onclick=()=>{show=false;drawExample();};
$('reveal').onclick=()=>{show=true;drawExample();};
drawExample();
drawOrder();
document.documentElement.dataset.ready='true';
