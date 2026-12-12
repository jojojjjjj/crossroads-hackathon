// Stream the React composition through Chromium. Reuse unchanging frames in long editorial holds.
const fs = require('fs'),
  { chromium } = require('playwright'),
  { spawn } = require('child_process'),
  { once } = require('events')
const bundle = require('esbuild').buildSync({
  stdin: {
    contents: `
import React from 'react'
import {createRoot} from 'react-dom/client'
import {flushSync} from 'react-dom'
import {Frame} from './src/index.jsx'
const root=createRoot(document.querySelector('#root'))
window.show=async t=>{flushSync(()=>root.render(<Frame t={t}/>));await Promise.all([...document.images].map(im=>im.decode()))}
`,
    resolveDir: process.cwd(),
    loader: 'jsx',
  },
  bundle: true,
  define: { 'process.env.NODE_ENV': '"production"', FAST: 'true' },
  write: false,
}).outputFiles[0].text
;(async () => {
  const browser = await chromium.launch({ channel: 'chrome' })
  const p = await browser.newPage({ viewport: { width: 1920, height: 1080 } })
  await p.goto('file://' + process.cwd() + '/src/stage.html')
  p.on('pageerror', (e) => console.error(e))
  await p.addScriptTag({ content: bundle })
  const cdp = await p.context().newCDPSession(p)
  for (const pair of process.argv.slice(2)) {
    const [s, e] = pair.split('-').map(Number)
    const enc = spawn(
      'ffmpeg',
      [
        '-y',
        '-loglevel',
        'error',
        '-f',
        'image2pipe',
        '-framerate',
        '30',
        '-c:v',
        'mjpeg',
        '-i',
        '-',
        '-vf',
        'scale=in_range=full:out_range=tv,format=yuv420p',
        '-c:v',
        'libx264',
        '-threads',
        '4',
        '-preset',
        'veryfast',
        '-crf',
        '14',
        'dist/' + pair + '.mp4',
      ],
      { stdio: ['pipe', 'inherit', 'inherit'] },
    )
    let buf
    for (let n = s * 30; n < e * 30; n++) {
      const t = n / 30
      const moving = [
        [40, 40.7],
        [42, 45.8],
        [48, 50.1],
        [53, 54.6],
        [57, 57.7],
        [61, 62.6],
        [65.5, 67],
        [68.4, 70.6],
        [75, 75.7],
        [80, 80.7],
        [100, 102.2],
        [105, 105.7],
        [20, 25.4],
        [30, 32.7],
        [35, 35.7],
        [86, 88],
        [110, 110.8],
      ].some(([a, b]) => t >= a && t < b)
      if (
        !buf ||
        moving ||
        [30, 35, 51.5, 59, 65, 91, 95.5, 100, 110].includes(t)
      ) {
        await p.evaluate((t) => window.show(t), t)
        buf = Buffer.from(
          (
            await cdp.send('Page.captureScreenshot', {
              format: 'jpeg',
              quality: 98,
            })
          ).data,
          'base64',
        )
        if (n % 30 === 0 || !moving)
          fs.writeFileSync('dist/view' + t + '.jpg', buf)
      }
      if (!enc.stdin.write(buf)) await once(enc.stdin, 'drain')
    }
    enc.stdin.end()
    const [status] = await once(enc, 'exit')
    if (status) throw Error(pair)
    console.log(pair, 'ok')
  }
  await browser.close()
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
