import { $, esc, lang, opt, t } from './ui.js'

// The editor and the PNG renderer use the same ordered local catalog.
const catalog = await fetch('/assets/ink/catalog.json').then(r => r.json()).catch(() => [])
const side = 256
const canvas = () => {
  const c = document.createElement('canvas')
  c.width = c.height = side
  return c.getContext('2d')
}
let previous, preview
function photoURL(gray4) {
  if (previous === gray4) return preview
  const bytes = atob(gray4)
  const ctx = canvas()
  const pixels = ctx.createImageData(side, side)
  for (let i = 0; i < side * side; i++) {
    const pair = bytes.charCodeAt(i >> 1)
    const value = (i % 2 ? pair & 15 : pair >> 4) * 17
    pixels.data.fill(value, i * 4, i * 4 + 3)
    pixels.data[i * 4 + 3] = 255
  }
  ctx.putImageData(pixels, 0, 0)
  previous = gray4
  preview = ctx.canvas.toDataURL()
  return preview
}

export function artwork(doc) {
  const art = doc.illustration
  if (art === 'none') return ''
  if (art?.gray4) return `<img class="drink-ink" width="128" height="128" src="${photoURL(art.gray4)}" alt="${t('自定义插画', 'Custom image')}">`
  const names = (doc.name + ' ' + (doc.name_en || '')).toLowerCase()
  const icedLatte = doc.tags?.includes('iced') && /拿铁|latte/.test(names)
  const entry = art ? catalog.find(row => row.key === art) :
    (icedLatte && catalog.find(row => row.key === 'latte')) ||
    catalog.find(row => row.names.some(name => names.includes(name))) ||
    catalog.find(row => row.category && row.category === doc.category)
  return entry ? `<img class="drink-ink" width="128" height="128" src="/assets/ink/${esc(entry.file)}" alt="${esc(entry[lang()])}">` : ''
}

async function photo(file) {
  if (file.size > 10 * 1024 * 1024 || !['image/jpeg', 'image/png', 'image/webp'].includes(file.type))
    throw Error()
  const header = new Uint8Array(await file.slice(0, 12).arrayBuffer())
  const signature = String.fromCharCode(...header)
  if (!signature.startsWith('\xff\xd8\xff') && !signature.startsWith('\x89PNG\r\n\x1a\n') &&
      !(signature.startsWith('RIFF') && signature.slice(8) === 'WEBP')) throw Error()
  // The original file, orientation and EXIF stay on this device.
  const reader = new FileReader()
  const img = new Image()
  img.src = await new Promise((resolve, reject) => {
    reader.onload = () => resolve(reader.result)
    reader.onerror = reject
    reader.readAsDataURL(file)
  })
  await img.decode()
  const ctx = canvas()
  ctx.fillStyle = '#fff'
  ctx.fillRect(0, 0, side, side)
  const scale = side / Math.max(img.naturalWidth, img.naturalHeight)
  const w = Math.max(1, Math.round(img.naturalWidth * scale))
  const h = Math.max(1, Math.round(img.naturalHeight * scale))
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(img, Math.floor((side - w) / 2), Math.floor((side - h) / 2), w, h)
  const pixels = ctx.getImageData(0, 0, side, side).data
  const gray = i => Math.round((pixels[i] * 299 + pixels[i + 1] * 587 + pixels[i + 2] * 114) / 17000)
  let pairs = ''
  for (let i = 0; i < pixels.length; i += 8) pairs += String.fromCharCode(gray(i) * 16 + gray(i + 4))
  return { gray4: btoa(pairs) }
}

export function inkEditor(doc) {
  const key = doc.illustration?.gray4 ? 'photo' : doc.illustration || ''
  return `<div class="ink-choice"><div id="inkSample"></div><div class="stack tight">
    <label>${t('饮品插画', 'Drink illustration')}
    <select id="artChoice">
      ${opt('', t('按名称和类别自动匹配', 'Match name and category'), key)}
      ${catalog.map(row => opt(row.key, row[lang()], key)).join('')}
      ${key === 'photo' ? opt('photo', t('自定义图片', 'Custom photo'), key) : ''}
      ${opt('none', t('不显示', 'No illustration'), key)}
    </select></label>
    <input id="artFile" type="file" hidden accept="image/jpeg,image/png,image/webp">
    <button type="button" id="artUpload" class="soft">${key === 'photo' ? t('替换图片', 'Replace photo') : t('上传图片', 'Choose photo')}</button>
    </div></div>
    <small>${t('JPG、PNG 或 WebP，最大 10 MiB。仅保存灰度缩略图，随配方分享和备份。空间不足时自动隐藏。', 'JPG, PNG or WebP up to 10 MiB. A grayscale thumbnail is saved, shared and backed up with the recipe. Hidden when space is tight.')}</small>
    <div id="artError" class="error" role="alert"></div>`
}

export function bindInk(doc, changed) {
  const form = $('#editor')
  const picker = $('#artFile')
  $('#artChoice').onchange = e => {
    doc.illustration = e.target.value || null
    changed()
  }
  $('#artUpload').onclick = () => picker.click()
  picker.onchange = async () => {
    const file = picker.files[0]
    if (!file) return
    form.inert = true
    try {
      const result = await photo(file)
      if (!form.isConnected) return
      doc.illustration = result
      changed()
    } catch {
      $('#artError', form).textContent = t('无法读取图片，请选择 10 MiB 以内的 JPG、PNG 或 WebP。', 'Choose a readable JPG, PNG or WebP up to 10 MiB.')
    } finally {
      picker.value = ''
      form.inert = false
    }
  }
}
