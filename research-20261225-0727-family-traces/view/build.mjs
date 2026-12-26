import {existsSync,readFileSync,writeFileSync} from 'node:fs'
import {createRequire} from 'node:module'
import {fileURLToPath} from 'node:url'
import {join,resolve} from 'node:path'

const here = fileURLToPath(new URL('.',import.meta.url))
const base = resolve(here,'..')
const read = name => readFileSync(join(here,name),'utf8')
const lib = ['runs/chart','../research-20261225-0648-household-realism/runs/chart']
  .map(d=>resolve(base,d,'node_modules'))
  .find(d=>['esbuild','d3-scale','d3-shape'].every(k=>existsSync(join(d,k,'package.json'))))
if (!lib) throw Error('Install the optional offline figure dependencies in runs/chart')
const require = createRequire(import.meta.url)
const tools = require(join(lib,'esbuild'))
const data = JSON.parse(read('../runs/diagnostics/scenes.json'))
const additions=join(base,'runs/diagnostics/actions.json')
if(existsSync(additions)){
  if(data.scenes.length!==9)throw Error('Run familytrace.extended before combining control excerpts')
  data.scenes.push(...JSON.parse(readFileSync(additions,'utf8')))
}
const script = tools.buildSync({
  entryPoints:[join(here,'app.js')],nodePaths:[lib],bundle:true,write:false,
  minify:true,legalComments:'inline',define:{EXCERPTS: JSON.stringify(data)}
}).outputFiles[0].text.replaceAll('</script','<\\/script')
const html = read('template.html').replace('/*style*/',()=>read('style.css')).replace('/*script*/',()=>script)
writeFileSync(join(base,'runs/replay.html'),html)
console.log('Offline replay',data.scenes.length,'excerpts',Buffer.byteLength(html),'bytes')
