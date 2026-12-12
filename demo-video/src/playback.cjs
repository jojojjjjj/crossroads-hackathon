// End-to-end browser check of the actual MP4. Audio quality is verified separately.
const { chromium } = require('playwright')
const { pathToFileURL } = require('node:url')
;(async () => {
  const browser = await chromium.launch({ channel: 'chrome' })
  try {
    const page = await browser.newPage({
      viewport: { width: 1920, height: 1080 },
    })
    await page.goto(
      pathToFileURL(process.cwd() + '/dist/Crossroads-demo.mp4').href,
    )
    const stats = await page.evaluate(async () => {
      const video = document.querySelector('video')
      video.muted = true
      video.currentTime = 0
      video.playbackRate = 1
      await video.play()
      await new Promise((resolve, reject) => {
        video.onended = resolve
        video.onerror = () => reject(Error(video.error.message))
        setTimeout(() => reject(Error('Playback timeout')), 145000)
      })
      const { totalVideoFrames, droppedVideoFrames, corruptedVideoFrames } =
        video.getVideoPlaybackQuality()
      return {
        duration: video.duration,
        ended: video.ended,
        rate: video.playbackRate,
        totalVideoFrames,
        droppedVideoFrames,
        corruptedVideoFrames,
      }
    })
    console.log(JSON.stringify(stats, null, 2))
  } finally {
    await browser.close()
  }
})().catch((e) => {
  console.error(e)
  process.exit(1)
})
