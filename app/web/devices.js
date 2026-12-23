import { $, api, modal, on, opt, t, toast } from './ui.js'

export const delivery = {
  browser: t('网页阅读', 'Web reader'),
  pull: t('设备取图', 'Device pull'),
  file: t('图片导入', 'Image files'),
  tool: t('专用写入工具', 'Vendor tool'),
  none: t('只有供电接口', 'Power only'),
}
const modes = {
  touch: t('触摸 · 可响应画面按钮', 'Touch · interactive controls'),
  short_long: t('单键 · 能识别长短按', 'One key · short and long press'),
  short: t('单键 · 仅短按', 'One key · short press only'),
  none: t('无按键 · 设备可自行取图', 'No key · device fetches on wake'),
}
const guidance = {
  touch: t(
    '轻触刷新。未缓存整组时，翻页需要保持配置服务运行。',
    'Tap to refresh. Page turns require the service unless the entire set is cached.',
  ),
  short_long: t(
    '短按刷新。缓存整组后，长按按保存顺序循环翻页。',
    'Short press to refresh. Hold to cycle through a fully cached set.',
  ),
  short: t('手机选好一页，设备短按刷新。', 'Choose one page on your phone, then press to refresh.'),
  none: t(
    '手机选好一页，在设备下次启动或唤醒取图后核对画面。',
    'Choose one page. Check it when the device next fetches on startup or wake.',
  ),
}
export function capabilityFields(p) {
  const selected = p.transport === 'pull' ? (p.input === 'pointer' ? 'touch' : p.input) : 'short'
  return `<div class="full stack tight" id="pullOptions">
  <label>${t('屏幕操作', 'Device controls')}<select name="controls">${Object.entries(modes)
    .map(([k, v]) => opt(k, v, selected))
    .join('')}</select></label>
  <small id="guide"></small>
  <label class="row" id="cacheOption"><input name="atomic" type="checkbox" ${p.atomic_batch ? 'checked' : ''}>${t('支持整组校验、保存和切换', 'Supports verified, atomic batch storage')}</label>
  <label id="storageCount">${t('整组最多可存页数', 'Maximum stored pages')}<input name="pageLimit" type="number" min="2" max="100" value="${p.local_pages > 1 ? Math.min(100, p.local_pages) : 5}" required></label>
  <p class="hint">${t('仅适用于支持 RecipeInk 取图协议的设备。可先用浏览器模拟器验证操作。', 'Requires a RecipeInk client. Try the browser simulator to check the controls.')}</p>
  </div><p class="full warn" id="unsupported"></p>`
}
export function toggleCapabilities(kind) {
  const input = $('[name=controls]').value
  const pull = kind === 'pull'
  const canStore = pull && ['touch', 'short_long'].includes(input)
  $('#pullOptions').hidden = !pull
  $('#guide').textContent = guidance[input]
  $('#cacheOption').hidden = !canStore
  $('#storageCount').hidden = !canStore || !$('[name=atomic]').checked
  $('[name=pageLimit]').disabled = $('#storageCount').hidden
  const blocked = kind === 'none' || kind === 'tool'
  $('#unsupported').textContent =
    kind === 'none'
      ? t(
          '只有供电接口，无法传入图片。请用手机阅读，或选用其他屏幕。',
          'Power alone cannot transfer images. Read on your phone or choose another screen.',
        )
      : kind === 'tool'
        ? t(
            '暂未验证专用写入协议。若厂商工具能导入 PNG，请选择「图片导入」。',
            'No verified device writer. Choose Image files if your vendor tool accepts PNG.',
          )
        : ''
  $('#modal [type=submit]').disabled = blocked
}
export function pullSettings(f) {
  const input = f.controls
  const atomic = !!f.atomic && !!f.pageLimit
  return {
    input,
    interactive_controls: input === 'touch',
    wake: input === 'none' ? 'autonomous' : 'manual',
    atomic_batch: atomic,
    local_pages: atomic ? +f.pageLimit : 1,
  }
}
export const feedback = {
  browser: t('已保存，阅读页将在连接后同步。', 'Saved. The reader syncs when connected.'),
  download: t(
    '已保存。请下载图片并按设备说明导入。',
    'Saved. Download and import using the device instructions.',
  ),
  touch_refresh: t(
    '已保存。请在配置服务运行时点屏幕上的「刷新」，确认画面更新。',
    'Saved. Tap Refresh on the device while the service is running and check its screen.',
  ),
  press_refresh: t(
    '已保存。请在设备上短按刷新，确认画面更新后即可关闭配置服务。',
    'Saved. Short press to refresh. Keep the service running until the new image appears.',
  ),
  wake: t(
    '已保存。请保持配置服务运行到设备下次取图，确认画面后即可关闭服务。',
    'Saved. Keep the service running until the device next fetches its image.',
  ),
}
export function pairActions(tid) {
  const area = $('#pairing')
  area.innerHTML = `<div class="spread"><strong>${t('设备配对', 'Device pairing')}</strong><a class="crumb" id="simulator" href="/simulator" target="_blank" rel="noopener">${t('打开模拟器 ↗', 'Open simulator ↗')}</a></div>
   <small>${t('配对码 5 分钟内有效，仅可使用一次。重新配对成功后，原设备凭证失效。', 'Pairing codes expire in 5 minutes and work once. Pairing again replaces the previous credential.')}</small>
   <div class="actions"><button class="soft" id="pairCode">${t('生成配对码', 'Get pairing code')}</button><button class="quiet" id="revokeDevice">${t('撤销设备授权', 'Revoke access')}</button></div><div id="issued" hidden></div>`
  const issued = $('#issued')
  on('#pairCode', async () => {
    const code = await api('/devices/' + tid + '/pair-code', 'POST')
    issued.hidden = false
    issued.className = 'pair-ticket'
    issued.innerHTML = `<strong>${code.code}</strong><small>${t('有效至', 'Expires')} ${new Date(code.expires_at).toLocaleTimeString()}</small>`
    setTimeout(() => {
      if (issued.textContent.startsWith(code.code)) issued.hidden = true
    }, 300000)
  })
  on('#revokeDevice', () =>
    modal(
      t('撤销设备授权', 'Revoke device access'),
      `<p>${t('设备凭证和未使用的配对码都将失效。已保存在屏上的画面无法远程移除。', 'The token and unused code will expire. Cached images cannot be erased remotely.')}</p>`,
      t('确认撤销', 'Revoke'),
      async () => {
        await api('/devices/' + tid + '/revoke', 'POST', { scope: 'device' })
        issued.replaceChildren()
        issued.hidden = true
        toast(t('设备授权已撤销', 'Device access revoked'))
      },
      true,
    ),
  )
}
