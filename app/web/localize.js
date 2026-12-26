import { $, all, api, esc, lang, modal, opt, state, t, toast } from './ui.js'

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
export function localizeRecipe(item) {
  if (window.riDirty) return toast(t('请先保存个人记录。', 'Save your private notes first.'))
  return batchLocalize([item], true)
}

export async function batchLocalize(items, single = false) {
  const refs = items.map(({recipe_id, version}) => ({recipe_id, version}))
  let plan, request = 0, payload
  modal(single ? t('一键本地化', 'Localize recipe') : t('批量本地化', 'Localize this page'),
    `${controls()}
    <small>${single ? t('仅保存勾选的变化。', 'Save selected changes only.') :
      t('预览当前页。只为勾选了变化的配方生成新版。', 'Only recipes on this page with selected changes get a new version.')}</small>
    <div id="conversion" aria-live="polite"></div>
    <small>${notice}</small>
    <div class="warn" id="retention"></div>`,
    single ? t(`保存为 V${items[0].version + 1}`, `Save as V${items[0].version + 1}`) : t('保存选中项', 'Save selection'),
    async () => {
      if (!plan) throw Error(t('请重新预览', 'Preview again'))
      const selected = plan.rows.map((_,i) => all(`[data-choice="${i}"]:checked`, root).map(el => Number(el.value)))
      root.inert = true
      try {
        await api('/localize/apply', 'POST', {...payload, preview_id: plan.preview_id, selected})
        location.reload()
      } finally { root.inert = false }
    })
  const root = $('#modal form'), button = $('[type=submit]', root), out = $('#conversion', root)
  root.classList.add('local-preview')
  function count() {
    const boxes = all('[data-choice]:checked', out)
    button.disabled = !boxes.length
    if (!single) button.textContent = t('保存选中配方', 'Save recipes') + ' · ' + new Set(boxes.map(b => b.dataset.choice)).size
  }
  function row(r, i) {
    const check = r.changes.length ? `<input type="checkbox" data-group="${i}" checked>` : ''
    return `<section class="review-group">
    ${single ? '' : `<label class="row">${check}<strong>${esc(r.name)} · V${r.version}</strong></label>`}
    <div class="comparison">${r.changes.map((change,j) => `<div>
      <small><label class="row"><input type="checkbox" checked data-choice="${i}" value="${j}">${label(change.path)}</label></small>
      <span>${esc(change.before)}</span><span aria-hidden="true">→</span><strong>${esc(change.after)}</strong></div>`).join('')}</div>
    ${r.changes.length ? '' : `<p>${t('当前选项下没有需要修改的内容。', 'No changes with these options.')}</p>`}
    ${cautions(r.warnings)}</section>`
  }
  async function update() {
    const id = ++request
    button.disabled = true
    plan = null
    $('.error', root).textContent = ''
    out.textContent = t('正在核对…', 'Checking…')
    payload = {items: refs, options: options(root)}
    try {
      const result = await api('/localize/preview', 'POST', payload)
      if (id !== request) return
      plan = result
      const pending = [...new Set(result.rows.flatMap(r => r.untranslated))]
      const hasChanges = result.rows.some(r => r.changes.length)
      out.innerHTML = ((!single && hasChanges) ? `<label class="row"><input type="checkbox" id="chooseAll" checked>${t('全选本页变化', 'All changes on page')}</label>` : '') +
        (pending.length && payload.options.translate ? `<details class="originals"><summary>${t('仍含英文的原料', 'Ingredients in English')} · ${pending.length}</summary>
        <p>${esc(pending.join(' · '))}</p><a href="/settings#glossary" target="_blank" rel="noopener">${t('管理自定义词典', 'Manage dictionary')}</a></details>` : '') +
        result.rows.map(row).join('')
      $('#retention', root).textContent = (result.keep === 1
        ? t('当前只保留最新版，旧版将被清除。', 'Only the latest version is kept. Older versions will be removed.')
        : t(`历史保留最近 ${result.keep} 版。`, `History keeps the last ${result.keep} versions.`)) +
        t('更新屏幕请重新保存展示并刷新。', 'Save and refresh the display to update it.')
      count()
    } catch (err) {
      if (id === request) out.textContent = err.message
    }
  }
  function reflect(box, group) {
    if (!box) return
    box.checked = group.every(b => b.checked)
    box.indeterminate = !box.checked && group.some(b => b.checked)
  }
  root.onchange = ({target}) => {
    if (!out.contains(target)) return update()
    if (target.id === 'chooseAll' || target.hasAttribute('data-group')) {
      const area = target.closest('section') || out
      all('[data-choice]', area).forEach(b => b.checked = target.checked)
    }
    for (const group of all('[data-group]', out)) reflect(group, all('[data-choice]', group.closest('section')))
    reflect($('#chooseAll',out), all('[data-choice]', out))
    count()
  }
  await update()
}

export async function addIngredientTerm(doc, redraw) {
  const rows = [...doc.ingredients, ...doc.components]
  const names = [...new Set(rows.map(r => r.name).filter(s => s?.trim()))]
  if (!names.length) return toast(t('请先填写原料名', 'Enter an ingredient first'))
  const path = '/settings/dictionary'
  const {revision, glossary} = await api(path)
  modal(t('将原料加入词典','Add ingredient to dictionary'),
    `<label>${t('当前配方原料', 'Ingredient')}<select name="source">${names.map(s => opt(s,s)).join('')}</select></label>
    <label>${t('显示为', 'Display as')}<input name="target" required maxlength="200"></label>
    <small>${t('保存后替换当前草稿中的同名原料。词典立即生效，配方需另行保存。','Updates matching names in this draft. The dictionary is saved immediately. Save your recipe separately.')}</small>`,
    t('加入并应用','Add and apply'), async ({source, target}) => {
      const term = {scope:'ingredient', source, target:target.trim()}
      try {
        await api(path,'PUT',{revision,glossary:{...glossary,terms:[term,...glossary.terms]}})
      } catch (err) {
        if (err.code === 'invalid') throw Error(t('请检查同名词条或容量，在设置中编辑已有词条。','Check for duplicates or capacity. Edit existing entries in Settings.'))
        throw err
      }
      rows.filter(r => r.name === source).forEach(r => r.name = term.target)
      redraw()
      toast(t('词条已保存，配方仍为草稿。','Dictionary saved. Recipe still in draft.'))
    })
}
