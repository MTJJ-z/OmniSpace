import {scaleLinear} from "d3-scale"
import {curveStepAfter,line} from "d3-shape"

const {scenes,rooms,tasks} = EXCERPTS
const get = id => document.getElementById(id)
const story = {
  two_doors:['两次开门','两次开门，只有一次有人回家','第一次，成员 1 回到家。第二次，成员 3 把灶调小，经过客厅到玄关取件。两次门磁信号看起来一样。'],
  absent:['缺少电表','门铃响了，灶火有没有变小？','这户没有安装灶具功率计。门铃与门磁都上报了，做饭中断的细节只在模拟记录里。'],
  unmatched:['旧读数','三种设备齐全，仍漏掉一次中断','门铃响起时，上一次大火读数已超过 25 分钟。后续降火、开门和恢复都有记录，原规则仍会放弃这次匹配。'],
  baton:['轮流洗澡','水停了，热水器还在工作','两位住户先后淋浴，中间水流停了 4 分钟。第二人洗完后，热水器仍在补热，湿度也没有立即回落。'],
  both_and_light:['一起晚餐','全家在客厅，空卧室还在制热','四人开始吃饭时，卧室空调仍处于制热模式。浴室已经没有人在淋浴，热水器还在运行，厨房灯也亮着。'],
  midnight:['跨过午夜','电视开着，运动传感器却很安静','成员 3 跨过午夜还在看电视。客厅运动传感器没有持续触发，其他成员已经休息。'],
  pause:['淋浴暂停','同样停水四分钟，这次还是同一个人','对比「轮流洗澡」。这次水流在四分钟后恢复，淋浴的人始终没换。只看两个用水起点，很容易多算一次洗澡。'],
  unplug:['拔掉插座','饭已煮好，网关还留着保温读数','住户在用完电饭锅时拔掉了计量插座，网关没有收到关机消息。表格里的读数已经过去多久了？'],
  wash:['洗衣中途','人离开阳台后，洗衣机继续运行','程序开始时有人装衣，随后洗衣机自行加热、漂洗和脱水。观察功率和进水的先后顺序，再看同一时刻人在哪里。'],
  handoff:['家人调温','一个人开机，另一个人调温','17:04 成员 1 开机制冷，设为 25°C。12 分钟后，成员 2 调到 26°C。网关收到调温消息还要等到下一分钟，消息里没有操作者。'],
  missed_stop:['漏报关机','设温从 24°C 变到 27°C，中间发生了什么？','空调停了 17 分钟，再由成员 2 开机。设温通道漏掉了关机，模式通道却有记录。向后走一分钟，看看两条消息如何对齐。'],
  late_rice:['提前用餐','已经开饭，米饭还在煮','成员 1 在 18:43 开始用餐，电饭锅要到 18:53 才进入保温。用餐可以先从其他菜开始。']
}
const names={
  'entry.bell.ring':['门铃','','响','静'], 'entry.contact.open':['大门','','开','关'],
  'kitchen.hob.watts':['灶具','W'],'kitchen.hood.watts':['油烟机','W'],
  'living.router.clients':['联网终端','台'],'home.meter.net':['总表净功率','W'],
  'bath.shower.flow':['淋浴流量','L/min'],'bath.water_heater.watts':['热水器','W'],
  'bath.air.rh':['浴室湿度','%'],'bath.light.on':['浴室灯','','开','关'],
  'bath.exhaust.watts':['排气扇','W'],'home.water.flow':['全屋水流','L/min'],
  'bedroom.ac.mode':['卧室空调','模式'],'bedroom.ac.watts':['空调功率','W'],
  'bedroom.air.temp':['卧室温度','°C'],'bedroom.ac.target':['设定温度','°C'],
  'bedroom.presence.motion':['卧室运动','','触发','静默'],'bedroom.bed.occupied':['床垫感应','','有压力','无压力'],
  'kitchen.light.on':['厨房灯','','开','关'],'living.tv.watts':['电视','W'],
  'living.presence.motion':['客厅运动','','触发','静默'],'living.light.on':['客厅灯','','开','关'],
  'study.computer.watts':['电脑','W'],'kitchen.rice.watts':['电饭锅','W'],
  'kitchen.fridge.open':['冰箱门','','开','关'],'balcony.washer.watts':['洗衣机','W'],
  'balcony.washer.flow':['进水量','L/min'],'balcony.light.on':['阳台灯','','开','关'],
  'balcony.presence.motion':['阳台运动','','触发','静默']
}
const zones=['客厅','主卧','浴室','厨房','书房','玄关','阳台','次卧','屋外']
const action=['外出','停留','睡觉','用电脑','看电视','玩游戏','备餐','烹饪','用餐','收拾','淋浴','更衣','洗衣','取件','走动','休息','洗漱']
if(rooms.length!==zones.length||action.length!==tasks.length)throw Error('activity codes')
const svgNS='http://www.w3.org/2000/svg'
const two=n=>String(n).padStart(2,'0')
const clock=s=>two(Math.floor(s/3600)%24)+':'+two(Math.floor(s/60)%60)
const time=(s,now)=>{
  const diff=Math.floor(s/86400)-Math.floor(now/1440)
  const day=diff< -1?(-diff)+' 天前 ':diff<0?'前日 ':diff>0?'次日 ':''
  return day+clock(s)+':'+two(s%60)
}
function format(c,x){
  const [,unit,on,off]=names[c.name]
  if(unit==='模式')return ['关闭','制冷','制热'][x]
  if(unit==='°C')return c.name==='bedroom.ac.target'&&!x?'关机':Number(x.toFixed(1))+'°C'
  if(!unit)return x?on:off
  const z=Number(x.toFixed(unit==='L/min'||unit==='%'?1:0))
  return z+(unit==='%'?'':' ')+unit
}
const model={index:0,minute:0,both:true}
const selected=()=>scenes[model.index]
const rows=c=>c.packets.filter(p=>p[0]<(model.minute+1)*60)
const label=c=>names[c.name][0]
const last=c=>rows(c).at(-1)
function node(tag,text,props={}){
  const el=document.createElement(tag)
  if(text!==null)el.textContent=text
  for(const [k,v] of Object.entries(props))el.setAttribute(k,v)
  return el
}
function row(parent,tag,cells){
  const line=node(tag,null)
  for(const c of cells)line.append(c)
  get(parent).append(line)
}
function svg(tag,props,text){
  const el=document.createElementNS(svgNS,tag)
  for(const [k,v] of Object.entries(props))el.setAttribute(k,v)
  if(text!==undefined)el.textContent=text
  get('plot').append(el)
}
function target(n){return Math.min(selected().last,Math.max(selected().first,Math.round(n)))}
let pick
function graph(){
  const s=selected()
  const root=get('plot')
  root.replaceChildren()
  const width=Math.floor(root.getBoundingClientRect().width)
  const narrow=width<520
  const side=narrow?66:79, edge=width-21, band=narrow?76:84, top=36
  const h=top+3*band+5
  root.setAttribute('viewBox',[0,0,width,h].join(' '))
  root.style.height=h+'px'
  const x=scaleLinear().domain([s.first,s.last+1]).range([side,edge])
  const cursor=x(model.minute+0.5)
  pick=pos=>target(Math.floor(x.invert(pos)))
  const steps=narrow?3:5
  for(let i=0;i<=steps;i++){
    const t=Math.round(s.first+(s.last-s.first)*i/steps)
    const p=x(t)
    svg('path',{class:'grid',d:'M'+p+',24V'+(h-9)})
    svg('text',{class:'tick',x:p,y:15,'text-anchor':'middle'},clock(60*t))
  }
  if(model.minute<s.last){
    svg('rect',{class:'future',x:x(model.minute+1),y:24,width:edge-x(model.minute+1),height:h-33})
  }
  s.channels.slice(0,3).forEach((c,index)=>{
    const y0=top+index*band, y1=y0+band-24
    const available=rows(c)
    const dots=available.filter(p=>p[0]>=s.first*60)
    const values=[...available.map(p=>p[2]),...(model.both?c.truth:[])]
    const unit=names[c.name][1]
    const cap=unit==='%'?100:unit==='模式'?2:!unit?1:Math.max(1,...values)
    const targetTemp=c.name==='bedroom.ac.target'
    const numeric=values.filter(v=>!targetTemp||v>0)
    const thermal=unit==='°C'&&numeric.length
    const bottom=thermal?Math.floor(Math.min(...numeric))-1:Math.min(0,...values)
    const upper=thermal?Math.ceil(Math.max(...numeric))+1:cap
    const scale=scaleLinear().domain([bottom,upper]).nice(4).range([y1-(targetTemp?10:0),y0])
    const y=v=>targetTemp&&v===0?y1:scale(v)
    const name=label(c)
    svg('text',{class:'axisname',x:0,y:y0+14},name)
    const cur=last(c)
    const status=(!c.installed?'未安装':cur?format(c,cur[2]):'无记录')
    svg('text',{class:'readout',x:0,y:y0+34},status)
    if(c.installed||model.both){
      svg('path',{class:'grid',d:'M'+side+','+y1+'H'+edge})
      svg('path',{class:'grid',d:'M'+side+','+y0+'H'+edge,'stroke-dasharray':'2 4'})
      if(unit&&unit!=='模式'&&values.length){
        const [low,high]=scale.domain()
        const scaleLabel=values.every(v=>v===0)?(model.both?'全为 0':'已收均为 0'):(low!==0?low+' 至 ':'')+high
        const bound=targetTemp&&!thermal?'已收均为关机':(targetTemp?'关机 / ':'')+scaleLabel+(['%','°C'].includes(unit)?'':' ')+unit
        svg('text',{class:'bound',x:side+4,y:y0-4},bound)
        if(low<0)svg('path',{class:'grid',d:'M'+side+','+y(0)+'H'+edge,'stroke-dasharray':'3 2'})
      }
    }
    if(model.both){
      const truth=[...c.truth,c.truth.at(-1)]
      const path=line().x((d,i)=>x(s.first+i)).y(d=>y(d)).curve(curveStepAfter)
      svg('path',{class:'truth',d:path(truth)})
    }
    if(!c.installed&&!model.both){
      svg('text',{class:'tick',x:side+8,y:y0+23},'本户没有此通道')
    }
    dots.forEach(([t,,v])=>svg('circle',{class:'packet',r:4,x:0,cx:x(t/60),cy:y(v)}))
  })
  svg('path',{class:'cursor',d:'M'+cursor+',24V'+(h-8)})
  svg('rect',{class:'cursor-flag',x:cursor-3,y:21,width:6,height:6,transform:'rotate(45 '+cursor+' 24)'})
}
function render(save=true){
  const s=selected(),i=model.minute-s.first
  const title=story[s.key]
  const both=model.both
  get('headline').textContent=both?title[1]:'只凭收到的消息，可以知道什么？'
  get('intro').textContent=both?title[2]:'这里隐藏了住户、动作和模拟状态。只展示选中分钟末之前已送达的消息。切换回对照可以核查原始情形。'
  get('case').textContent=s.home+'  /  片段 '+two(model.index+1)
  for(const id of ['house','series','truthcol'])get(id).hidden=!both
  get('only').setAttribute('aria-pressed',String(!both))
  get('both').setAttribute('aria-pressed',String(both))
  Array.from(get('scenes').children).forEach((button,j)=>{
    button.textContent=both?story[scenes[j].key][0]:'片段 '+two(j+1)
    button.setAttribute('aria-pressed',String(model.index===j))
  })
  const seek=get('seek')
  seek.min=s.first
  seek.max=s.last
  seek.value=model.minute
  const stamp=clock(model.minute*60)
  get('stamp').textContent=stamp
  get('day').textContent='第 '+(1+Math.floor(model.minute/1440))+' 天 · 分钟末'
  seek.setAttribute('aria-valuetext',get('day').textContent+' '+stamp)
  get('prev').disabled=model.minute===s.first
  get('next').disabled=model.minute===s.last
  for(const key of ['people','now','latest','log'])get(key).replaceChildren()
  if(both)s.person.forEach(p=>row('people','li',[
    node('span',p.index<s.members?'成员 '+(p.index+1):'访客 '+(p.index+1-s.members)),
    node('b',zones[p.rooms[i]]),node('span',action[p.tasks[i]])
  ]))
  const act=both?s.actions?.find(x=>x.at===model.minute):null
  get('command').hidden=!act
  get('command').textContent=act?'成员 '+act.member+(act.start?' 开机设为 ':' 调至 ')+act.value+'°C':''
  const log=[]
  for(const c of s.channels){
    const p=last(c)
    const cells=[node('th',label(c),{scope:'row'})]
    if(both)cells.push(node('td',format(c,c.truth[i]),{class:'real'}))
    cells.push(node('td',!c.installed?'未安装':!p?'无记录':format(c,p[2]),{class:p?'value':''}),
        node('td',p?time(p[0],model.minute):'—'),
        node('td',p?time(p[1],model.minute):'—',{class:'device'}))
    if(p) {
      const age = model.minute - Math.floor(p[0]/60)
      if(age>0)cells.at(-2).append(node('small',age+' 分钟前',{class:'age'}))
    }
    row('latest','tr',cells)
    for(const [receipt,device,v] of rows(c)){
      if(receipt>=s.first*60)log.push({receipt,device,c,v})
    }
  }
  log.sort((a,b)=>b.receipt-a.receipt)
  for(const {receipt,device,c,v} of log){
    const t=time(receipt,model.minute)
    if(receipt>=60*model.minute)row('now','li',[node('span',t),node('span',label(c)),node('b',format(c,v))])
    row('log','tr',[node('td',t),node('td',time(device,model.minute)),node('td',label(c)),node('td',format(c,v))])
  }
  if(!get('now').children.length)get('now').append(node('li','所列通道本分钟没有新消息',{class:'none'}))
  if(!log.length)row('log','tr',[node('td','片段开始后还没有新消息',{colspan:4})])
  get('description').textContent='到 '+stamp+'，'+s.channels.slice(0,3).map(c=>{
    const p=last(c)
    return label(c)+(both?'模拟值为'+format(c,c.truth[i])+'，':'')+
      (p?'最近收到'+format(c,p[2]):c.installed?'尚未收到消息':'未安装')
  }).join('。')
  graph()
  if(save){
    const hash='#'+s.key+'/'+i+'/'+(both?'compare':'inbox')
    if(location.hash!==hash)history.replaceState(null,'',hash)
  }
  document.documentElement.dataset.ready='true'
}
function move(minute){
  model.minute=target(minute)
  render()
}
function restore(){
  const [key,i,mode]=location.hash.slice(1).split('/')
  const at=scenes.findIndex(s=>s.key===key)
  model.index=Math.max(0,at)
  model.both=mode!=='inbox'
  const s=selected()
  model.minute=(at>=0&&/^\d+$/.test(i)&&+i<=s.last-s.first)?s.first+(+i):s.initial
  render(false)
}
scenes.forEach((s,index)=>{
  const button=node('button',story[s.key][0])
  button.onclick=()=>{
    model.index=index
    model.minute=s.initial
    get('log').closest('details').open=false
    render()
  }
  get('scenes').append(button)
})
get('prev').onclick=()=>move(model.minute-1)
get('next').onclick=()=>move(model.minute+1)
get('reset').onclick=()=>move(selected().initial)
get('seek').oninput=e=>move(+e.target.value)
get('both').onclick=()=>{model.both=true;render()}
get('only').onclick=()=>{model.both=false;render()}
get('plot').onclick=e=>move(pick(e.clientX-get('plot').getBoundingClientRect().left))
window.addEventListener('hashchange',restore)
restore()
new ResizeObserver(graph).observe(get('plot').parentElement)
