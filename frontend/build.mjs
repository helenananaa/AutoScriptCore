import { build } from 'esbuild'
import { readFile, writeFile } from 'node:fs/promises'

const dir = '../autoscript_host/public/'
await build({
  entryPoints: ['bridge.tsx'],
  bundle: true,
  format: 'esm',
  platform: 'browser',
  target: 'es2022',
  minify: true,
  legalComments: 'inline',
  define: { 'process.env.NODE_ENV': '"production"' },
  banner: {
    js: '/* AzurPilot components, GPL-3.0-only. See frontend/UPSTREAM.md, react.LICENSE and lucide.LICENSE. */',
  },
  outfile: dir + 'ap.js',
})
const notices = await Promise.all(
  ['react', 'react-dom', 'scheduler'].map(
    async (name) => name + '\n' + (await readFile('node_modules/' + name + '/LICENSE', 'utf8')),
  ),
)
await writeFile(dir + 'react.LICENSE', notices.join('\n'))
