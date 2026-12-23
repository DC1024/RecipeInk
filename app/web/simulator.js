// Standalone device client. Requests carry the device token only, never the admin session.
import { $, main, t, toast, lang } from './ui.js'
const title = t('墨水屏模拟器', 'E-ink simulator')
document.title = title + ' · RecipeInk'
document.documentElement.lang = lang()
$('#tagline').textContent = t('设备端 · 协议模拟', 'Device · Protocol simulator')
main.innerHTML = `<div class="spread"><h1>${title}</h1><button class="quiet" id="forget" hidden>${t('清除本机配对', 'Forget device')}</button></div>
<section id="enroll" class="panel stack">
  <h2>${t('输入一次性配对码', 'Enter a pairing code')}</h2>
  <p class="muted">${t('在制作台添加「设备取图」目标，保存展示，再生成配对码。模拟器会在此浏览器保留一台设备的凭证和已取图片。', 'Add a Device pull target in Display, save the display, then generate a pairing code. This browser stores one device credential and its downloaded frames.')}</p>
  <form class="actions" id="pairForm"><label class="grow">${t('6 位配对码', '6-digit code')}<input id="code" required inputmode="numeric" maxlength="6" pattern="[0-9]{6}" placeholder="000000" autocomplete="off"></label>
  <button class="primary">${t('配对并取图', 'Pair & fetch')}</button></form>
</section>
<section class="panel stack" id="console" hidden>
  <div class="spread"><strong id="mode"></strong><small id="progress"></small></div>
  <div class="sim-frame" hidden><canvas id="paper"></canvas></div>
  <div class="spread"><p class="muted grow" id="instructions"></p>
    <button class="primary" id="key"></button></div>
  <div class="actions" id="accessible"></div>
  <details><summary>${t('模拟器选项', 'Simulator options')}</summary><div class="stack tight">
    <label>${t('可用暂存空间（KiB，留空自动检测）', 'Available staging space in KiB (blank for automatic)')}<input id="space" type="number" min="0" step="1"></label>
    <button id="force">${t('重新下载当前批次', 'Download current batch again')}</button>
    <small>${t('这是独立的协议客户端。断网前请保持本页打开。清除配对只删除本机数据，撤销授权请到制作台操作。', 'Keep this simulator open for offline turns. Forget removes local data only. Revoke access from Display.')}</small>
  </div></details>
</section>
<div id="result" role="status" class="error"></div>`

let db,
  active,
  busy = false
const paper = $('#paper'),
  key = $('#key')
const invalid = t('图片或清单校验失败。', 'Image or manifest verification failed.')
function check(ok) {
  if (!ok) throw Error(invalid)
}
function database() {
  return new Promise((resolve, reject) => {
    const r = indexedDB.open('recipeink-device-v1', 1)
    r.onupgradeneeded = () => r.result.createObjectStore('device')
    r.onsuccess = () => resolve(r.result)
    r.onerror = () => reject(r.error)
  })
}
// Token, ETag, visible page and entire verified frame set share ONE IndexedDB commit.
function storage(replacement) {
  return new Promise((resolve, reject) => {
    const tx = db.transaction('device', replacement === undefined ? 'readonly' : 'readwrite')
    const store = tx.objectStore('device')
    const read = store.get('active')
    read.onsuccess = () => {
      if (replacement === undefined) return
      if ((read.result?.rev || 0) !== (active?.rev || 0)) return tx.abort()
      if (replacement === null) store.delete('active')
      else {
        replacement.rev = (active?.rev || 0) + 1
        store.put(replacement, 'active')
      }
    }
    tx.oncomplete = () => resolve(read.result)
    tx.onabort = () =>
      reject(
        Error(
          t(
            '本机存储不足或另一窗口已更新，请核对后重试。',
            'Insufficient storage or changed in another tab. Check and retry.',
          ),
        ),
      )
  })
}
async function request(path, headers = {}, code = null) {
  const init = {
    headers: { 'X-RecipeInk': '1', ...headers },
    credentials: 'omit',
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(12000),
  }
  if (code !== null) {
    init.method = 'POST'
    init.headers['Content-Type'] = 'application/json'
    init.body = JSON.stringify({ code })
  } else init.headers['X-Device-Token'] = active.token
  const res = await fetch('/api/device/' + path, init)
  if (res.status === 304) return res
  if (!res.ok)
    throw Error(
      res.status === 401
        ? code
          ? t('配对码无效或已过期。', 'Invalid or expired code.')
          : t('设备凭证已失效，请重新配对。', 'Device access revoked. Pair again.')
        : res.status === 410
          ? t('该批次已过期，请刷新。', 'Batch expired. Refresh.')
          : res.status === 429
            ? t('尝试次数过多，请稍后重试。', 'Too many attempts. Try again later.')
            : t('取图失败，请重试。', 'Download failed. Try again.'),
    )
  return res
}
function validate(ref, m) {
  const batch = ref.batch
  check(
    /^[A-Za-z0-9_-]{1,128}$/.test(batch) && ref.manifest_url === '/api/device/manifest?batch=' + batch,
  )
  check(['batch', 'start_page', 'page_count', 'image_url', 'manifest_url'].every((k) => ref[k] === m[k]))
  check(
    [0, 90, 180, 270].includes(m.reading_rotation) &&
      ['short_long', 'short', 'none', 'touch'].includes(m.interaction),
  )
  check(
    Array.isArray(m.frames) &&
      m.frames.length > 0 &&
      m.frames.length <= 100 &&
      m.frames.length === m.page_count,
  )
  check(
    Number.isInteger(m.start_page) &&
      m.start_page > 0 &&
      m.start_page <= m.page_count &&
      m.frames[m.start_page - 1].url === m.image_url,
  )
  check(
    m.page_count === 1 ||
      m.interaction === 'touch' ||
      (m.interaction === 'short_long' && m.offline_pages),
  )
  let total = 0
  for (const [i, f] of m.frames.entries()) {
    check(
      f.page === i + 1 &&
        f.url === `/api/device/frame?batch=${batch}&page=${i + 1}` &&
        f.format === 'png_bw',
    )
    check([f.width, f.height, f.size_bytes].every((v) => Number.isSafeInteger(v) && v > 0))
    check(
      f.width === m.frames[0].width &&
        f.height === m.frames[0].height &&
        f.width * f.height <= 8000000 &&
        f.size_bytes <= 2000000,
    )
    check(/^[0-9a-f]{64}$/.test(f.sha256) && Array.isArray(f.controls))
    check(
      m.interaction === 'touch' ? f.controls.some((b) => b.action === 'refresh') : !f.controls.length,
    )
    for (const b of f.controls) {
      check(
        [b.left, b.top, b.width, b.height].every(Number.isInteger) &&
          b.left >= 0 &&
          b.top >= 0 &&
          b.width > 0 &&
          b.height > 0,
      )
      check(
        b.left + b.width <= f.width &&
          b.top + b.height <= f.height &&
          ['next', 'prev', 'overview', 'refresh'].includes(b.action),
      )
    }
    total += f.size_bytes
  }
  check(total <= 20000000)
}
async function decode(frame, blob) {
  check(blob.size === frame.size_bytes)
  const data = await blob.arrayBuffer()
  const view = new DataView(data)
  check(
    view.byteLength >= 33 &&
      view.getUint32(0) === 0x89504e47 &&
      view.getUint32(16) === frame.width &&
      view.getUint32(20) === frame.height &&
      view.getUint8(24) === 1 &&
      view.getUint8(25) === 0,
  )
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', data))
  check(Array.from(hash, (v) => v.toString(16).padStart(2, '0')).join('') === frame.sha256)
  const bitmap = await createImageBitmap(blob)
  check(bitmap.width === frame.width && bitmap.height === frame.height)
  return bitmap
}
async function readFrame(m, n) {
  const r = await request('frame?batch=' + m.batch + '&page=' + n)
  check(
    r.headers.get('Content-Type') === 'image/png' &&
      Number(r.headers.get('Content-Length')) === m.frames[n - 1].size_bytes,
  )
  return r.blob()
}
async function reserve(m, frames) {
  const estimate = await navigator.storage?.estimate?.()
  const free = estimate?.quota !== undefined ? estimate.quota - estimate.usage : Infinity
  const available = $('#space').value === '' ? free : Math.min(free, Number($('#space').value) * 1024)
  const size =
    frames.reduce((s, f) => s + f.size_bytes, 0) +
    m.frames[0].width * m.frames[0].height * 4 +
    new Blob([JSON.stringify(m)]).size
  if (size > available)
    throw Error(
      t(
        '暂存空间不足，请减少页数或改为单页。',
        'Insufficient staging space. Reduce pages or use a single frame.',
      ),
    )
}
async function refresh(force = false) {
  const res = await request('next', active.etag && !force ? { 'If-None-Match': active.etag } : {})
  if (res.status === 204) return toast(t('还没有保存的展示。', 'No display saved yet.'))
  if (res.status === 304) return toast(t('已是当前批次', 'Already current'))
  const ref = await res.json(),
    etag = res.headers.get('etag')
  check(etag && /^[A-Za-z0-9_-]{1,128}$/.test(ref.batch))
  const m = await (await request('manifest?batch=' + ref.batch)).json()
  validate(ref, m)
  const wanted = m.offline_pages ? m.frames : [m.frames[m.start_page - 1]]
  await reserve(m, wanted)
  const staged = {}
  for (const f of wanted) {
    $('#result').textContent = t('正在校验第 ' + f.page + ' 页…', 'Checking page ' + f.page + '…')
    const blob = await readFrame(m, f.page)
    const bitmap = await decode(f, blob)
    bitmap.close()
    staged[f.page] = blob
  }
  if ((await request('next', { 'If-None-Match': etag })).status !== 304)
    throw Error(t('下载时批次发生变化，请刷新。', 'The batch changed during transfer. Refresh.'))
  await apply({ ...active, manifest: m, imgs: staged, etag, page: m.start_page })
}
async function apply(candidate, save = true) {
  const { page, imgs, manifest: m } = candidate
  const bitmap = await decode(m.frames[page - 1], imgs[page])
  try {
    const out = document.createElement('canvas'),
      turn = m.reading_rotation
    out.width = turn % 180 ? bitmap.height : bitmap.width
    out.height = turn % 180 ? bitmap.width : bitmap.height
    const ctx = out.getContext('2d')
    ctx.translate(out.width / 2, out.height / 2)
    ctx.rotate((turn * Math.PI) / 180)
    ctx.drawImage(bitmap, -bitmap.width / 2, -bitmap.height / 2)
    if (save) await storage(candidate)
    active = candidate
    paper.width = out.width
    paper.height = out.height
    paper.getContext('2d').drawImage(out, 0, 0)
    draw()
  } finally {
    bitmap.close()
  }
}
async function move(action) {
  if (action === 'refresh') return refresh()
  const m = active.manifest
  const dest =
    action === 'overview'
      ? m.frames.find((f) => f.kind === 'overview')?.page
      : ((active.page - 1 + (action === 'next' ? 1 : -1) + m.page_count) % m.page_count) + 1
  if (!dest || dest === active.page) return
  let imgs = active.imgs
  if (!m.offline_pages) {
    await reserve(m, [m.frames[dest - 1]])
    imgs = { [dest]: await readFrame(m, dest) }
  }
  await apply({ ...active, imgs, page: dest })
}
async function run(task) {
  if (busy) return
  busy = true
  const note = $('#result')
  note.textContent = ''
  note.className = 'muted'
  main.setAttribute('aria-busy', 'true')
  try {
    await task()
    note.textContent = ''
  } catch (e) {
    note.className = 'error'
    note.textContent =
      (e instanceof TypeError || e.name === 'TimeoutError'
        ? t('取图中断，请检查服务后重试。', 'Transfer interrupted. Check service and retry.')
        : e.message) + (active?.manifest ? t(' 已保留原画面。', ' Previous display kept.') : '')
  } finally {
    busy = false
    main.removeAttribute('aria-busy')
    draw()
  }
}

const names = {
  refresh: t('刷新', 'Refresh'),
  next: t('下一页', 'Next'),
  prev: t('上一页', 'Previous'),
  overview: t('总览', 'Overview'),
}
function draw() {
  $('#enroll').hidden = !!active
  $('#forget').hidden = $('#console').hidden = !active
  if (!active) return
  const m = active.manifest
  const touch = m?.interaction === 'touch',
    wake = m?.interaction === 'none',
    hold = m?.interaction === 'short_long' && m.offline_pages
  $('.sim-frame').hidden = !m
  paper.classList.toggle('has-touch', touch)
  $('#progress').textContent = m
    ? t('批次 ', 'Batch ') + m.batch.slice(0, 6) + ' · ' + active.page + ' / ' + m.page_count
    : ''
  $('#mode').textContent = !m
    ? t('已配对', 'Paired')
    : touch
      ? t('触摸屏', 'Touchscreen')
      : wake
        ? t('无键设备', 'No keys')
        : t('单键设备', 'One key')
  $('#instructions').textContent = !m
    ? t('保存展示后再取图。', 'Save a display, then fetch.')
    : wake
      ? t('模拟设备原有的启动或唤醒取图时机。', 'Simulate a fetch on startup or wake.')
      : touch
        ? m.offline_pages
          ? t(
              '轻触图中按钮操作。整组已缓存，可断网翻页。',
              'Use the controls on the image. All pages are stored locally.',
            )
          : m.page_count > 1
            ? t(
                '轻触图中按钮操作。翻页需要连接配置服务。',
                'Use the on-image controls. Page turns require a connection.',
              )
            : t('轻触图中的刷新按钮更新。', 'Tap Refresh on the image.')
        : hold
          ? t('短按刷新，长按 0.6 秒循环翻页。', 'Press to refresh. Hold for 0.6 s to cycle pages.')
          : t(
              '短按刷新。换页请在手机上保存新的一页。',
              'Press to refresh. Select another page on your phone.',
            )
  key.hidden = touch
  key.textContent = !m
    ? t('取图', 'Fetch')
    : wake
      ? t('模拟唤醒', 'Simulate wake')
      : t('设备按键', 'Device key')
  const shortcuts = $('#accessible')
  shortcuts.replaceChildren()
  shortcuts.hidden = !touch
  if (touch)
    for (const b of m.frames[active.page - 1].controls) {
      const btn = document.createElement('button')
      btn.textContent = names[b.action]
      btn.onclick = () => run(() => move(b.action))
      shortcuts.append(btn)
    }
}
paper.addEventListener('click', (e) => {
  const m = active?.manifest
  if (m?.interaction !== 'touch') return
  const rect = paper.getBoundingClientRect()
  const u = Math.floor(((e.clientX - rect.left) * paper.width) / rect.width)
  const v = Math.floor(((e.clientY - rect.top) * paper.height) / rect.height)
  const f = m.frames[active.page - 1]
  const [x, y] = {
    0: [u, v],
    90: [v, f.height - 1 - u],
    180: [f.width - 1 - u, f.height - 1 - v],
    270: [f.width - 1 - v, u],
  }[m.reading_rotation]
  const hit = f.controls.find(
    (b) => x >= b.left && y >= b.top && x < b.left + b.width && y < b.top + b.height,
  )
  if (hit) run(() => move(hit.action))
})
let down
key.onpointerdown = () => {
  down = performance.now()
}
key.onpointercancel = () => {
  down = undefined
}
key.oncontextmenu = (e) => e.preventDefault()
key.onkeydown = (e) => {
  if (!e.repeat && (e.key === ' ' || e.key === 'Enter')) down = performance.now()
}
key.onclick = () => {
  const long = down !== undefined && performance.now() - down >= 600
  down = undefined
  const m = active?.manifest
  run(() => (long && m?.interaction === 'short_long' && m.offline_pages ? move('next') : refresh()))
}
$('#force').onclick = () => run(() => refresh(true))
$('#forget').onclick = () =>
  run(async () => {
    if (
      !confirm(
        t('删除本浏览器的设备凭证和所有缓存图片？', 'Remove this browser’s device token and images?'),
      )
    )
      return
    await storage(null)
    active = null
    paper.width = 0
    $('#code').value = ''
  })
$('#pairForm').onsubmit = (e) => {
  e.preventDefault()
  run(async () => {
    if (!crypto.subtle || !db)
      throw Error(
        t(
          '请使用支持本地存储的 localhost 或 HTTPS 页面。',
          'Use localhost or HTTPS with storage enabled.',
        ),
      )
    const grant = await (await request('pair', {}, $('#code').value)).json()
    const next = { token: grant.token, target: grant.target_id }
    await storage(next)
    active = next
    $('#code').value = ''
    draw()
    await refresh()
  })
}
run(async () => {
  db = await database()
  active = await storage()
  if (active?.manifest) await apply(active, false)
})
