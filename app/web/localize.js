import { $, api, esc, lang, modal, opt, state, t, toast } from './ui.js'

const key = 'ri-localization'
const modes = [
  ['bar', t('调酒量杯 · 1 oz ≈ 30 ml', 'Bar measure · 1 oz ≈ 30 ml')],
  ['us', t('美制液盎司 · 约 29.57 ml', 'US fl oz · ≈ 29.57 ml')],
  ['imperial', t('英制液盎司 · 约 28.41 ml', 'Imperial fl oz · ≈ 28.41 ml')],
  ['keep', t('转公制，保留盎司', 'Metric except ounces')],
  ['original', t('保留原单位', 'Keep original units')],
]
function preferences() {
  try {
    return JSON.parse(localStorage.getItem(key)) || {}
  } catch {
    return {}
  }
}
export function controls() {
  const pref = preferences()
  const selected = pref.metric === false ? 'original' : pref.ounce || 'bar'
  return `<div class="local-options">
    <label>${t('单位换算', 'Unit conversion')}<select data-unit-mode>
      ${modes.map(([k, v]) => opt(k, v, selected)).join('')}</select></label>
    <label class="row"><input type="checkbox" data-translate ${(pref.translate ?? (lang() === 'zh')) ? 'checked' : ''}>${t('使用中文词典', 'Chinese dictionary')}</label>
  </div>`
}
export function options(root) {
  const mode = $('[data-unit-mode]', root).value
  return {
    translate: $('[data-translate]', root).checked,
    metric: mode !== 'original',
    ounce: mode === 'original' ? 'keep' : mode,
  }
}
export function saveDefaults(root) {
  localStorage.setItem(key, JSON.stringify(options(root)))
  toast(t('已保存到此浏览器', 'Saved in this browser'))
}
function label(path) {
  const [group, index, key] = path.split('/')
  if (group === 'params' && state.slots.has(key)) return esc(state.slots.get(key)[lang()])
  const names = {
    name: t('名称', 'Name'),
    ingredients: t('原料', 'Ingredient'),
    components: t('组件', 'Component'),
    steps: t('步骤', 'Step'),
    params: t('参数', 'Parameter'),
    custom_slots: t('自定义参数', 'Custom field'),
  }
  return esc((names[group] || '') + (index ? ' ' + (Number(index) + 1) : ''))
}
function table(lines) {
  return `<div class="comparison">${lines.map((r) =>
    `<div><small>${label(r.path)}</small><span>${esc(r.before)}</span><span aria-hidden="true">→</span><strong>${esc(r.after)}</strong></div>`
  ).join('')}</div>`
}
const notice = t('原文对照随配方公开和导出，墨水屏只显示采用的内容。', 'Comparisons are public and included in exports. Only adopted values appear on the display.')
export function originals(lines, removable = false) {
  if (!lines?.length) return ''
  return `<details class="originals"><summary>${t('本地化时的原文对照', 'At localization · original and adopted')} · ${lines.length}</summary>
    ${table(lines)}<small>${notice}</small>
    ${removable ? `<button type="button" class="quiet" id="forgetOriginals">${t('移除这份配方的对照', 'Remove these comparisons')}</button>` : ''}</details>`
}
export function cautions(warnings) {
  const text = {
    ambiguous_ounce: t('盎司可能指重量，已保留原文。', 'Ounces may be weight. Original kept.'),
    review_measure: t('用量或单位需核对，已保留原值。', 'Check the amount or unit. Original kept.'),
    range_measure: t('范围按原量显示，不计入备料合计。', 'Ranges stay unscaled and are excluded from totals.'),
  }
  return warnings.filter((w) => text[w.code]).map((w) =>
    `<div class="warn">${label(w.path)} · ${text[w.code]}</div>`
  ).join('')
}
export async function localizeRecipe(item, base) {
  if (window.riDirty) return toast(t('请先保存个人记录。', 'Save your private notes first.'))
  const { keep } = await api('/settings/history')
  let preview, request = 0
  modal(
    t('一键本地化', 'Localize recipe'),
    `${controls()}<div id="conversion" aria-live="polite"></div>
    <small>${t('仅匹配词典中的词句，其他内容留原文。', 'Only dictionary matches are translated.')} ${notice}</small>
    <div class="warn">${keep === 1
      ? t('当前只保留最新版，保存后无法从历史恢复旧版。', 'Only one version is kept. You cannot restore the old version after saving.')
      : t(`历史仅保留最近 ${keep} 版。`, `History keeps the last ${keep} versions.`)}
    ${t('要更新墨水屏，请重新保存展示并刷新屏幕。', 'To update the screen, save the display again and refresh.')}</div>`,
    t(`保存为 V${item.version + 1}`, `Save as V${item.version + 1}`),
    async () => {
      if (!preview?.changes.length) throw new Error(t('没有可保存的变化', 'No changes to save'))
      const form = $('#modal form')
      form.inert = true
      try {
        await api(base, 'PUT', { expected_version: item.version, doc: preview.doc })
        location.reload()
      } finally {
        form.inert = false
      }
    },
  )
  const root = $('#modal form'), button = $('[type=submit]', root), out = $('#conversion', root)
  root.classList.add('local-preview')
  async function update() {
    const id = ++request
    button.disabled = true
    preview = null
    $('.error', root).textContent = ''
    out.textContent = t('正在核对…', 'Checking…')
    try {
      const result = await api('/localize', 'POST', { doc: item.doc, options: options(root) })
      if (id !== request) return
      preview = result
      out.innerHTML = (result.changes.length
        ? table(result.changes)
        : `<p>${t('当前选项下没有需要修改的内容。', 'No changes with these options.')}</p>`) + cautions(result.warnings)
      button.disabled = !result.changes.length
    } catch (err) {
      if (id === request) out.textContent = err.message
    }
  }
  root.onchange = update
  await update()
}
