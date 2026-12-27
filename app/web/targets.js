import { delivery, capabilityFields, toggleCapabilities, pullSettings, pairActions } from './devices.js'
import { $, api, esc, icon, modal, on, opt, t, toast } from './ui.js'

const sizes = [
  '800×480',
  '480×800',
  '400×300',
  '300×400',
  '296×128',
  '128×296',
  '390×844',
  '768×1024',
  '1280×720',
]
const custom = t('自定义像素', 'Custom size')
export function targetLabel(target) {
  const p = target.profile
  const [w, h] =
    p.mount_clockwise % 180 ? [p.native_height, p.native_width] : [p.native_width, p.native_height]
  return `${delivery[p.transport]} · ${w} × ${h} · ${p.mount_clockwise}°`
}
export function configure(target, done) {
  const p = target?.profile || {
    native_width: 800,
    native_height: 480,
    mount_clockwise: 0,
    transport: 'browser',
    safe_margin_px: [0, 0, 0, 0],
    local_pages: 1,
    input: 'touch',
  }
  const initial = `${p.native_width}×${p.native_height}`
  const marginLabels = t(['上', '右', '下', '左'], ['Top', 'Right', 'Bottom', 'Left'])
  modal(
    target ? t('调整展示目标', 'Edit target') : t('添加展示目标', 'Add target'),
    `
 <div class="grid">
 <label>${t('接收方式', 'Delivery')}<select name="kind" ${target ? 'disabled' : ''}>${Object.entries(
   delivery,
 )
   .map(([k, v]) => opt(k, v, p.transport))
   .join('')}</select></label>
 <label>${t('名称', 'Name')}<input required maxlength="200" name="name" value="${esc(target?.name || t('我的屏幕', 'My screen'))}"></label>
 <label>${t('原生尺寸', 'Native size')}<select name="size">${[...sizes, custom].map((x) => opt(x, x, sizes.includes(initial) ? initial : custom)).join('')}</select></label>
 <label>${t('顺时针摆放', 'Clockwise mount')}<select name="angle">${[0, 90, 180, 270].map((x) => opt(x, x + '°', p.mount_clockwise)).join('')}</select></label>
 <label class="custom-size">${t('宽度', 'Width')}<input type="number" name="w" min="1" max="8192" required value="${p.native_width}"></label>
 <label class="custom-size">${t('高度', 'Height')}<input type="number" name="h" min="1" max="8192" required value="${p.native_height}"></label>
 <label class="full" id="browserInput">${t('屏幕操作', 'Browser input')}<select name="input">${opt('touch', t('触摸 / 鼠标', 'Touch / pointer'), p.input)}${opt('none', t('无操作，只显示手机选定的一页', 'No input · one page selected on phone'), p.input)}</select></label>
 ${capabilityFields(p)}
 <label class="full" id="fileInput">${t('图片容量', 'Image capacity')}<select name="capacity">${opt(1, t('单张图片', 'One image'), p.local_pages)}${opt(100, t('有图库，可以翻页', 'Gallery with page navigation'), p.local_pages)}</select></label>
 </div>
 <details><summary>${t('字号、安全边距和输出', 'Font, margins & output')}</summary>
 <div class="grid">
 <label>${t('最小正文字号 px', 'Minimum font px')}<input name="font" type="number" min="1" max="128" value="${p.reading_font_px || ''}"></label>
 <label>PPI<input name="ppi" type="number" min="1" value="${p.ppi || ''}"></label>
 ${marginLabels.map((s, i) => `<label>${s} · px<input name="edge${i}" type="number" required min="0" max="8191" value="${p.safe_margin_px[i]}"></label>`).join('')}
 <label>${t('输出语言', 'Output language')}<select name="language">${opt('', t('跟随界面', 'Match UI'), p.output_lang || '')}${opt('zh-CN', '中文', p.output_lang)}${opt('en-US', 'English', p.output_lang)}</select></label>
 <label>${t('设备图旋转', 'Device rotation')}<select name="rotation">${opt('server', t('导出时处理', 'At export'), p.rotation_by)}${opt('device', t('设备自行旋转', 'On device'), p.rotation_by)}</select></label>
 </div></details>
 <small>${t('尺寸用于图片和分页。网页按视口排版。更改方向后需重新预览、保存或导入。', 'Size controls images and page breaks. HTML adapts to the viewport. Preview and save or import again after rotating.')}</small>`,
    t('保存目标', 'Save target'),
    async (f) => {
      const transport = f.kind || p.transport
      const isWeb = transport === 'browser'
      const [w, h] = f.size === custom ? [+f.w, +f.h] : f.size.split('×').map(Number)
      const profile = {
        ...p,
        native_width: w,
        native_height: h,
        mount_clockwise: +f.angle,
        safe_margin_px: marginLabels.map((_, i) => +f['edge' + i]),
        reading_font_px: +f.font || null,
        ppi: +f.ppi || null,
        output_lang: f.language || null,
        rotation_by: f.rotation,
        formats: isWeb ? ['html', 'png_bw'] : ['png_bw'],
        transport,
        input: isWeb ? f.input : 'none',
        local_pages: isWeb ? 1 : +f.capacity,
        wake: isWeb ? 'manual' : 'external_import',
        interactive_controls: isWeb && f.input !== 'none',
        ...(transport === 'pull' ? pullSettings(f) : {}),
      }
      if (w * h > 8000000) throw Error(t('画面不能超过 800 万像素。', 'Maximum 8 million pixels.'))
      const data = { name: f.name.trim(), profile }
      if (target) data.expected_revision = target.revision
      const device = await api(
        target ? '/devices/' + target.id : '/devices',
        target ? 'PUT' : 'POST',
        data,
      )
      await done(device)
    },
  )
  const toggle = () => {
    const browser = $('[name=kind]').value === 'browser'
    $('#browserInput').hidden = !browser
    const kind = $('[name=kind]').value
    $('#fileInput').hidden = kind !== 'file'
    toggleCapabilities(kind)
    for (const el of document.querySelectorAll('.custom-size'))
      el.hidden = $('[name=size]').value !== custom
  }
  on('[name=controls]', toggle, 'change')
  on('[name=atomic]', toggle, 'change')
  on('[name=kind]', toggle, 'change')
  on('[name=size]', toggle, 'change')
  toggle()
}

export async function download(ref, output, page, orientation) {
  const res = await fetch('/api/display/' + (ref.batch ? 'saved/' : '') + 'export', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-RecipeInk': '1' },
    body: JSON.stringify({ ...ref, output, page: output === 'png' ? page : null, orientation }),
  })
  if (!res.ok)
    throw Error(t('请重新预览或刷新已保存的展示。', 'Refresh the saved display or preview again.'))
  const a = document.createElement('a')
  a.href = URL.createObjectURL(await res.blob())
  a.download =
    output === 'png'
      ? `recipeink-${orientation}-${String(page).padStart(3, '0')}.png`
      : `recipeink-${orientation}.zip`
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(a.href), 30000)
}
export function orientation(id) {
  return `<select id="${id}" aria-label="${t('下载方向', 'Download orientation')}">${opt('reading', t('正读图', 'Reading'))}${opt('device', t('设备图', 'Device'))}</select>`
}
let grant
export function savedArea(device, saved, refresh) {
  const root = $('#saved')
  if (!device) {
    root.replaceChildren()
    return
  }
  const tid = device.id,
    web = device.profile.transport === 'browser'
  const several = saved?.page_count > 1
  const token = grant?.target_id === tid ? grant : null
  root.innerHTML = `<section class="panel stack tight"><div class="spread"><h2>${t('已保存的展示', 'Saved display')}</h2>
 <button id="removeTarget" class="quiet danger">${t('移除目标', 'Remove target')}</button></div>
 ${
   saved
     ? `<p class="muted">${esc(saved.created_at)} UTC · ${saved.page_count} ${t('页', 'pages')} · ${t('首屏', 'Starts at')} ${saved.start_page}</p>
 <div class="actions outputs">${orientation('savedOrientation')}
 <select id="savedPage" aria-label="${t('已保存的页码', 'Saved page')}">${Array.from({ length: saved.page_count }, (_, i) => opt(i + 1, i + 1 + ' / ' + saved.page_count, saved.start_page)).join('')}</select>
 <button id="again">${icon('export')}PNG</button>${several ? '<button id="againZip">ZIP</button>' : ''}</div>`
     : `<small>${t('此目标还没有保存过展示。', 'Nothing saved to this target yet.')}</small>`
 }
 ${
   web
     ? `<div class="actions"><button class="soft" id="grant">${t('生成阅读二维码', 'Create reading QR')}</button><button id="revoke" class="quiet">${t('撤销阅读地址', 'Revoke link')}</button></div>
 ${
   token
     ? `<div class="sub row qr"><img width="148" height="148" src="data:image/png;base64,${token.qr_png}" alt="${t('阅读二维码', 'Reading QR')}"><div class="stack tight">
 <a id="screenLink" class="btn" href="${esc(token.url)}" target="_blank" rel="noreferrer">${t('打开阅读页 ↗', 'Open reader ↗')}</a>
 <small>${t('链接仅限此目标。请妥善保管。', 'Keep this target-specific link private.')}</small></div></div>
 ${['localhost', '127.0.0.1', '[::1]'].includes(location.hostname) ? `<small>${t('当前是本机地址。跨设备扫码需从可访问的局域网地址打开制作台。', 'Local address. For another device, open this page using a reachable LAN address.')}</small>` : ''}`
     : ''
 }
 ${several ? `<div class="row"><label class="grow">${t('轮播间隔（秒，留空关闭）', 'Auto-advance seconds, blank to stop')}<input type="number" min="2" max="86400" id="seconds" value="${saved.auto_advance_seconds || ''}"></label><button id="mode">${t('应用', 'Apply')}</button></div>` : ''}`
     : ''
 }
 ${device.profile.transport === 'pull' ? '<div id="pairing" class="stack tight"></div>' : ''}
 </section>`
  if (device.profile.transport === 'pull') pairActions(tid)
  const ref = { target_id: tid, batch: saved?.batch }
  on('#again', () => download(ref, 'png', +$('#savedPage').value, $('#savedOrientation').value))
  on('#againZip', () => download(ref, 'zip', null, $('#savedOrientation').value))
  on('#mode', async () => {
    if (!$('#seconds').reportValidity()) return
    await api('/display/mode', 'POST', { ...ref, auto_advance_seconds: +$('#seconds').value || null })
    await refresh()
    toast(t('已更新轮播设置', 'Timer updated'))
  })
  on('#grant', () =>
    modal(
      t('生成阅读二维码', 'Create reading QR'),
      `<p>${t('此前生成的地址将失效。持有新链接的人可以阅读该目标当前和之后保存的内容。', 'Previous links expire. Anyone with this link can read current and future displays for this target.')}</p>
      <p class="warn">${t('能访问此服务的访客也能查看配方库中的公开正文。撤销链接只会关闭此目标的阅读入口。', 'Anyone who can reach this service can also read public recipes. Revoking the link only closes this reader.')}</p>`,
      t('生成', 'Generate'),
      async () => {
        grant = await api('/devices/' + tid + '/screen-token', 'POST')
        await refresh()
      },
    ),
  )
  on('#revoke', () =>
    modal(
      t('撤销阅读地址', 'Revoke link'),
      `<p>${t('已下载的图片会保留。', 'Downloaded files will remain.')}</p>`,
      t('撤销', 'Revoke'),
      async () => {
        await api('/devices/' + tid + '/revoke', 'POST', { scope: 'screen' })
        grant = null
        await refresh()
        toast(t('阅读地址已撤销', 'Reading link revoked'))
      },
      true,
    ),
  )
}
