// Only the three aggregate CSVs travel into the standalone figure.
import {readFileSync, writeFileSync} from 'node:fs'
import {resolve} from 'node:path'
import {buildSync} from '../runs/chart/node_modules/esbuild/lib/main.js'

const read = (file) => readFileSync(new URL(file, import.meta.url), 'utf8')
const data = {}
for (const name of ['hourly', 'weather', 'benchmarks']) {
  const [header, ...rows] = read('../evidence/' + name + '.csv').trim().split(/\r?\n/)
  const fields = header.split(',')
  data[name] = rows.map(row => {
    if (row.includes('"')) throw new Error('Expected plain numeric CSV columns')
    const values = row.split(',')
    if (values.length !== fields.length) throw new Error('Unexpected column count')
    return Object.fromEntries(fields.map((f, i) => [f, isNaN(+values[i]) ? values[i] : +values[i]]))
  })
}
const script = buildSync({
  entryPoints: ['curves/figure.jsx'], bundle: true, minify: true, write: false, legalComments: 'inline',
  define: { DATA: JSON.stringify(data), 'process.env.NODE_ENV': JSON.stringify(process.env.NODE_ENV || 'production') },
  nodePaths: [resolve('runs/chart/node_modules')],
}).outputFiles[0].text.replaceAll('</script', '<\\/script')

const html = '<!doctype html><html lang="zh-CN"><meta charset="UTF-8">' +
  '<meta name="viewport" content="width=device-width,initial-scale=1">' +
  '<title>卧室空调与连续天气 · 合成数据对照</title><style>' + read('figure.css') + '</style>' +
  '<body><div id="root"></div><script>' + script + '</script></body></html>'
writeFileSync(new URL('../runs/curves.html', import.meta.url), html)
