// Run from apps/web. Only the local bundle substitutes the session transport.
const fs = require('node:fs')
const path = require('node:path')
const esbuild = require(fs.existsSync('node_modules/esbuild') ? 'esbuild' : '../../../../frontend/node_modules/esbuild')
async function build() {
  const source = path.resolve('src/app/globals.css')
  const css = await require('postcss')([require('@tailwindcss/postcss')({base:process.cwd()})])
    .process(fs.readFileSync(source,'utf8'), {from:source})
  await esbuild.build({
    entryPoints:['preview/main.jsx'], bundle:true, outfile:'node_modules/.preview-v9/app.js',
    jsx:'automatic', minify:true, define:{'process.env.NODE_ENV':'"production"'},
    alias:{'@/lib/api':path.resolve('preview/transport.js'), '@':path.resolve('src')}
  })
  fs.writeFileSync('node_modules/.preview-v9/style.css',css.css)
}
build().catch(error=>{console.error(error);process.exitCode=1})
