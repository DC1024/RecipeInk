const $ = (s) => document.querySelector(s)
const endpoint = '/api' + location.pathname
const main = $('main'),
  actions = $('footer'),
  status = $('[role=status]')
let display,
  index = 0,
  stream,
  timer,
  wake,
  request = 0,
  closed = false
const t = (zh, en) => ((display?.language || 'zh-CN') === 'zh-CN' ? zh : en)
function element(tag, text, root) {
  const node = document.createElement(tag)
  node.textContent = text
  root.append(node)
  return node
}
function schedule() {
  clearInterval(timer)
  if (display?.auto_advance_seconds && display.pages.length > 1)
    timer = setInterval(() => jump(index + 1), display.auto_advance_seconds * 1000)
}
function jump(n) {
  index = (n + display.pages.length) % display.pages.length
  render()
  scrollTo(0, 0)
}
async function keepAwake() {
  try {
    if (wake) await wake.release()
    else {
      wake = await navigator.wakeLock.request('screen')
      wake.addEventListener('release', () => {
        wake = null
        updateWake()
      })
    }
    updateWake()
  } catch {
    status.textContent = t('请在系统设置中调整自动锁屏时间。', 'Adjust auto-lock in system settings.')
  }
}
function updateWake() {
  if ($('#wake')) $('#wake').textContent = wake ? t('允许锁屏', 'Allow sleep') : t('常亮', 'Stay awake')
}
// Fonts and controls differ by reader. Fit to the actual viewport, then allow
// scrolling rather than clipping text or shrinking below a legible size.
function fitText() {
  const body = document.body
  body.style.removeProperty('font-size')
  body.classList.remove('flat')
  if (!body.classList.contains('together')) return
  const max = Math.floor(parseFloat(getComputedStyle(body).fontSize))
  const fits = () => body.scrollHeight <= innerHeight + 1
  if (fits()) return
  let low = 17, high = max
  body.style.fontSize = low + 'px'
  if (!fits() && innerHeight >= innerWidth) body.classList.add('flat')
  while (low < high) {
    const px = Math.ceil((low + high) / 2)
    body.style.fontSize = px + 'px'
    if (fits()) low = px
    else high = px - 1
  }
  body.style.fontSize = low + 'px'
}
function fitOverview() {
  main.classList.remove('with-ink', 'small-ink')
  fitText()
  if (!main.querySelector('img')) return
  // Artwork cannot cost the reader any text size or extra scrolling.
  const budget = Math.max(innerHeight, document.body.scrollHeight) + 1
  main.classList.add('with-ink')
  if (document.body.scrollHeight > budget) main.classList.add('small-ink')
  if (document.body.scrollHeight > budget) main.classList.remove('with-ink')
}
let resizeFrame
window.addEventListener('resize', () => {
  cancelAnimationFrame(resizeFrame)
  resizeFrame = requestAnimationFrame(fitOverview)
})
function render() {
  const { pages, interactive } = display,
    page = pages[index]
  document.documentElement.lang = display.language
  $('#heading').textContent = page.title
  $('#index').textContent = `${index + 1} / ${pages.length}`
  main.className = page.sections.length === 4 ? 'four' : ''
  document.body.classList.toggle('together', Boolean(page.together))
  main.style.setProperty('--drinks', page.sections.length)
  main.replaceChildren()
  actions.replaceChildren()
  actions.hidden = !interactive
  page.sections.forEach(([title, ...lines], i) => {
    const section = element('section', '', main)
    const ink = page.illustrations?.[i]
    if (ink) {
      const image = element('img', '', section)
      image.alt = ''
      image.width = image.height = 256
      image.src = 'data:image/png;base64,' + ink
    }
    const heading = element('h1', '', section)
    const detail = pages.findIndex(
      (p) => p.kind === 'details' && p.positions.includes(page.positions[i]),
    )
    if (page.kind === 'overview' && interactive && detail >= 0) {
      element('button', title + ' ↗', heading).onclick = () => jump(detail)
    } else heading.textContent = title
    for (const line of lines) element('p', line, section)
  })
  if (interactive) {
    const button = (label, fn) => {
      const b = element('button', label, actions)
      b.onclick = fn
      return b
    }
    const overview = pages.findIndex((p) => p.kind === 'overview')
    if (pages.length > 1) {
      button(t('上一页', 'Prev'), () => jump(index - 1))
      if (overview >= 0 && overview !== index) button(t('总览', 'Overview'), () => jump(overview))
      button(t('下一页', 'Next'), () => jump(index + 1))
    }
    button(t('刷新', 'Refresh'), () => refresh(true))
    button('', keepAwake).id = 'wake'
    updateWake()
  }
  fitOverview()
  schedule()
}
function denied() {
  closed = true
  ++request
  stream?.close()
  clearInterval(timer)
  wake?.release()
  display = null
  document.body.classList.remove('together')
  fitOverview()
  main.replaceChildren()
  actions.hidden = true
  $('#heading').textContent = $('#index').textContent = ''
  status.textContent = '阅读地址已失效。 / Reading link revoked.'
}
async function refresh(manual = false) {
  if (closed) return
  const id = ++request
  try {
    const res = await fetch(endpoint, { cache: 'no-store' })
    if (id !== request) return
    if (res.status === 401 || res.status === 403) return denied()
    if (!res.ok) throw Error()
    if (res.status === 204) {
      status.textContent = '请在制作台保存展示。 / Save a display in RecipeInk.'
      return
    }
    const next = await res.json()
    if (id !== request) return
    status.textContent =
      'EventSource' in window ? '' : t('请手动刷新以查看更新。', 'Reload to see changes.')
    const changed = display?.batch !== next.batch
    display = next
    if (changed) jump(next.start_page - 1)
    else if (manual) render()
    else schedule()
  } catch {
    if (!display || manual)
      status.textContent = t('暂时无法读取，请稍后重试。', 'Unable to load. Retry later.')
  }
}
let reconnectDelay = 2000
function subscribe() {
  if (closed || stream || !('EventSource' in window)) return
  stream = new EventSource(endpoint + '/events')
  stream.onmessage = () => {
    reconnectDelay = 2000
    refresh()
  }
  stream.addEventListener('revoked', denied)
  stream.onerror = async () => {
    if (stream.readyState === EventSource.CLOSED && !closed) {
      stream = null
      await refresh()
      if (!closed) {
        setTimeout(subscribe, reconnectDelay)
        reconnectDelay = Math.min(60000, reconnectDelay * 2)
      }
    }
  }
}
subscribe()
refresh()
window.addEventListener('online', subscribe)
window.addEventListener('keydown', (e) => {
  if (!display?.interactive) return
  if (e.key === 'ArrowRight') jump(index + 1)
  if (e.key === 'ArrowLeft') jump(index - 1)
})
