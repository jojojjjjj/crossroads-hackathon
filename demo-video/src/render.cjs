const { bundle } = require('@remotion/bundler')
const {
  selectComposition,
  renderMedia,
  renderStill,
} = require('@remotion/renderer')
const fs = require('fs'),
  path = require('path')
;(async () => {
  fs.mkdirSync('dist', { recursive: true })
  const serveUrl = await bundle({
    entryPoint: path.resolve('src/index.jsx'),
    publicDir: path.resolve('assets'),
  })
  const browserExecutable =
    process.env.CHROME ||
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
  const options = { serveUrl, browserExecutable }
  const composition = await selectComposition({ ...options, id: 'Crossroads' })
  const args = process.argv.slice(2)
  for (const pair of args.length ? args : ['0-115']) {
    const [s, end] = pair.split('-').map(Number),
      start = Date.now()
    if (!end) {
      await renderStill({
        ...options,
        composition,
        frame: Math.round(s * 30),
        output: 'dist/frame' + s + '.png',
      })
      continue
    }
    let last = 0
    await renderMedia({
      ...options,
      composition,
      frameRange: [Math.round(s * 30), Math.round(end * 30) - 1],
      outputLocation: 'dist/' + pair + '.mp4',
      codec: 'h264',
      muted: true,
      crf: 15,
      x264Preset: 'veryfast',
      jpegQuality: 96,
      concurrency: +process.env.JOBS || 4,
      onProgress: ({ renderedFrames: r, encodedFrames: e }) => {
        if (r >= last + 60) {
          console.log(pair, r, e, Math.round((Date.now() - start) / 1000))
          last = r
        }
      },
    })
    console.log('done', pair, (Date.now() - start) / 1000)
  }
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
