import React, {useState} from 'react'
import {createRoot} from 'react-dom/client'
import {ResponsiveContainer, CartesianGrid, BarChart, Bar, LineChart, Line, Tooltip, XAxis, YAxis} from 'recharts'

const inks = ['#293446', '#ba5a12', '#1367c6']
const series = ['benchmark', 'old', 'next']
const names = ['公开参照', '原版', '新版']
const pct = x => x.toFixed(1) + '%'
const clock = x => String(x).padStart(2,'0') + ':00'

function Switch({id, value, on, list}) {
  return <div className="tabs" role="group" aria-label={id}>
    {list.map(([key, text]) => <button key={key} data-key={key} aria-pressed={key===value}
       onClick={()=>on(key)}>{text}</button>)}
  </div>
}
function Legend({bars}) {
  return <div className="legend">{series.map((s,i) =>
    <span key={s}><i style={bars? {background:inks[i],height:10,width:10}
      : {borderTop:'3px ' + (i===1?'dashed':'solid') + ' ' + inks[i]}}/>{names[i]}</span>)}</div>
}
function Inspection({data, col}) {
  return <details><summary>查看逐项数值</summary>
    <table><thead><tr>{[col, ...names].map(n=><th key={n}>{n}</th>)}</tr></thead>
    <tbody>{data.map(r=><tr key={r.x}><th>{r.x}</th>{series.map(s=>
      <td key={s}>{r[s].toFixed(2)}%</td>)}</tr>)}</tbody></table>
  </details>
}
function Comparison({data, bars=false}) {
  const Chart = bars ? BarChart : LineChart
  const Mark = bars ? Bar : Line
  return <>
    <Legend bars={bars} />
    <div className="plot">
    <ResponsiveContainer width="100%" height="100%" initialDimension={{width:640,height:300}}>
      <Chart data={data} margin={{left:0,right:24,top:10,bottom:2}} barCategoryGap="20%">
        <CartesianGrid vertical={false} stroke="#e1e6ee" />
        <XAxis dataKey="x" interval="preserveStartEnd" minTickGap={22} tickLine={false}
          tickMargin={10} height={38} axisLine={{stroke:'#aebccc'}}/>
        <YAxis tickFormatter={x => x+'%'} domain={[0,bars?40:100]} tickCount={bars?5:6}
          tickLine={false} axisLine={{stroke:'#aebccc'}} width={52} />
        <Tooltip formatter={pct} cursor={{stroke:'#aebccc',fill:'#f1f5fa'}}
          wrapperStyle={{fontSize:14, zIndex:2}} />
        {series.map((s,i)=><Mark key={s} name={names[i]} dataKey={s} isAnimationActive={false}
          {...(bars ? {fill:inks[i], maxBarSize:48} : {stroke:inks[i],strokeWidth:2.6,
          strokeDasharray:i===1?'7 5':'',dot:{r:i===1?0:2.4,fill:inks[i]},type:'linear'})}/>)}
      </Chart>
    </ResponsiveContainer></div>
  </>
}

function Hourly() {
  const [mode,setMode] = useState('cool'), [base,setBase] = useState('days')
  const cooling = mode==='cool', all = base==='days'
  const field = all ? '_pct' : '_active_pct'
  const points = DATA.hourly.filter(r=>r.mode===mode).map(r=>({
    x:clock(r.hour), benchmark:r.reference_pct, old:r['original'+field], next:r['revised'+field]
  }))
  const e = DATA.benchmarks.find(r=>r.metric===mode+'_mae_'+base)
  return <section id="hourly">
    <div className="index">01　卧室空调　/　24 小时</div>
    <h2>{cooling?'夏季制冷':'冬季制热'}在各小时的运行比例</h2>
    <p>231 户合成家庭，{cooling?'7、8 月':'12、1 月'}。每小时按六个 10 分钟时段统计，公开参照来自同一栋楼的 88 台卧室空调。</p>
    <div className="controls">
      <Switch id="模式" value={mode} on={setMode} list={[[ 'cool','制冷'],['heat','制热']]}/>
      <Switch id="合成分母" value={base} on={setBase} list={[[ 'days','全部日期'],['active','该模式运行日']]}/>
    </div>
    <Comparison data={points} />
    <div className="result"><b>平均绝对偏差</b>　原版 {e.original.toFixed(1)}，新版 {e.revised.toFixed(1)} 个百分点。
    按户配对重采样的差值 95% 区间为 [{e.lo.toFixed(1)}, {e.hi.toFixed(1)}] 个百分点。</div>
    <p className="caption">参照取<a href="https://hdxbzkb.ijournals.cn/hndxzr/article/pdf/20260315#page=4">陈淑琴等，表 1</a>典型模式的加权平均。原文未充分说明零使用日的处理，切换分母只改变合成曲线。区间未计入参照的不确定性。</p>
    <Inspection data={points} col="小时"/>
  </section>
}

function Weather() {
  const [metric,choose] = useState('hot5_pct'), [period,set] = useState('2021-2024')
  const cities = [[57494,'武汉'],[58362,'上海'],[57516,'重庆']]
  const points=cities.map(([station, x]) => {
    const group = DATA.weather.filter(d=>d.period===period && d.station===station && d.metric===metric)
    return {x,benchmark:group[0].reference,old:group.find(d=>d.variant==='original').estimate,
            next:group.find(d=>d.variant==='revised').estimate}
  })
  return <section id="weather">
    <div className="index">02　气象站　/　连续天气</div>
    <h2>连续五天日均温{metric==='hot5_pct'?' ≥ 28°C':' ≤ 10°C'} 的占比</h2>
    <p>每个完整的五日窗口都计一次，缺测中断，允许重叠。两版合成数据用相同的分组。原版未指定城市，只按新版站号配对。</p>
    <div className="controls">
      <Switch id="温度范围" value={metric} on={choose} list={[[ 'hot5_pct','连续偏热'],['cold5_pct','连续偏冷']]}/>
      <Switch id="站点年份" value={period} on={set} list={[[ '2021-2024','2021–24'],['2015-2024','2015–24']]}/>
    </div>
    <Comparison data={points} bars/>
    <p className="caption">公开参照来自 <a href="https://www.ncei.noaa.gov/products/land-based-station/global-historical-climatology-network-daily">NOAA GHCN-Daily</a> 日均温。切换年份只改变参照，2015–2024 与气候常值的统计期部分重叠。温度门槛仅为本次研究定义。</p>
    <Inspection data={points} col="站点"/>
  </section>
}

function Figure() {
  return <main><header><div className="index">OMNISPACE　 /　合成家庭校验</div>
    <h1>哪些行为更接近实测</h1>
    <p>两组曲线分别检验运行时段和天气持续性。家庭全部合成，公开资料只提供统计参照。两者都无法直接验证入卧后 30 分钟内的自然开机率。</p>
  </header><Hourly/><Weather/></main>
}
createRoot(document.querySelector('#root')).render(<Figure/>)
