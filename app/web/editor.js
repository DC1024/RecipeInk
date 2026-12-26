import { addIngredientTerm, originals } from './localize.js'
import { artwork, bindInk, inkEditor } from './ink.js'
import {
  $,
  all,
  api,
  cats,
  esc,
  filled,
  icon,
  label,
  lang,
  main,
  modal,
  on,
  opt,
  slotLabel,
  state,
  t,
  toast,
  units,
} from './ui.js'
import { read, timeline, ratioNote } from './reader.js'

export const empty = () => ({
  schema_version: 1,
  name: '',
  name_en: null,
  category: null,
  description: '',
  tags: [],
  base_servings: null,
  params: [],
  ingredients: [],
  steps: [],
  components: [],
  custom_slots: [],
  notes: '',
})
const field = (k, name, type = 'text', extra = '') =>
  `<label>${name}<input data-field="${k}" type="${type}" ${extra}></label>`
const number = (k, name, min = 0) =>
  field(k, name, 'number', `min="${min}" max="9007199254740991" step="1"`)
const area = (k, name) =>
  `<label>${name}<textarea data-field="${k}" maxlength="4096"></textarea></label>`
const select = (k, name, options) =>
  `<label>${name}<select data-field="${k}">${options}</select></label>`
const textLink = (k, txt) =>
  `<button type="button" data-add="${k}" class="soft">${icon('plus')}${txt}</button>`
const scale = (k) =>
  select(
    k + '.scale_mode',
    t('份数规则', 'Scaling'),
    [
      ['linear', t('按份数换算', 'Scale by servings')],
      ['prep_only', t('只计备料', 'Preparation only')],
      ['fixed', t('保持不变', 'Fixed')],
      ['manual', t('手动核对', 'Manual')],
    ]
      .map(([k, v]) => opt(k, v))
      .join(''),
  )
function controls(k, i, n) {
  const btn = (a, title, ico, disabled) =>
    `<button type="button" data-move="${k}:${i}:${a}" aria-label="${title}" title="${title}" class="quiet square" ${disabled ? 'disabled' : ''}>${icon(ico)}</button>`
  return `<div class="spread"><span class="num">${i + 1}</span><div class="row">
 ${btn(-1, t('上移', 'Move up'), 'up', !i)}${btn(1, t('下移', 'Move down'), 'down', i === n - 1)}${btn(0, t('移除', 'Remove'), 'x', false)}</div></div>`
}
function collection(k, heading, add, rows, template) {
  return `<section class="panel stack"><div class="spread"><h2>${heading}</h2>${textLink(k, add)}</div>
 ${rows.map((r, i) => `<div class="sub stack tight" data-item="${k}.${i}">${controls(k, i, rows.length)}${template(r, k + '.' + i, i)}</div>`).join('')}</section>`
}
function ingredient(doc, r, k) {
  return `<div class="grid">
 ${field(k + '.name', t('名称', 'Name'), 'text', 'required maxlength="200"')}
 ${field(k + '.spec', t('规格 / 品牌', 'Specification / brand'))}
 ${
   r.param_key
     ? `<span class="hint full">${t('用量引用', 'Linked amount')} · ${slotLabel(r.param_key)}</span>`
     : field(k + '.amount', t('用量', 'Amount'), 'text', 'maxlength="128"') +
       field(k + '.unit', t('单位', 'Unit'))
 }
 </div>
 <details><summary>${t('预处理、用途与份数规则', 'Preparation, role and scaling')}</summary>
 <div class="grid">${field(k + '.prep', t('预处理', 'Preparation'))}${field(k + '.role', t('用途', 'Role'))}
 ${field(k + '.ingredient_key', t('原料标识', 'Ingredient key'), 'text', 'pattern="[a-z][a-z0-9_]{0,63}" placeholder="milk"')}
 ${scale(k)}
 ${select(k + '.param_key', t('引用已有参数用量', 'Link to parameter'), opt('', t('独立填写', 'Own amount')) + doc.params.map((p) => opt(p.key, state.slots.get(p.key)?.[lang()] || p.key)).join(''))}
 ${field(k + '.note', t('说明', 'Note'))}
 ${k.startsWith('components') ? area(k + '.detail', t('组件制法', 'Component instructions')) : ''}
 </div></details>`
}
function paramRow(p, path, index) {
  const k = path + '.' + index,
    def = state.slots.get(p.key)
  const opts =
    def?.kind === 'bool'
      ? [
          ['true', t('是', 'Yes')],
          ['false', t('否', 'No')],
        ]
      : def?.options.map((o) => [o.key, o[lang()]]) || []
  if (opts.length && filled(p.value) && !opts.some(([key]) => key === String(p.value)))
    opts.push([String(p.value), p.value])
  const input = opts.length
    ? `<select data-field="${k}.value" data-kind="${def.kind}">${opt('', t('未填写', 'Empty'))}${opts.map((o) => opt(...o)).join('')}</select>`
    : `<div class="unitbox"><input data-field="${k}.value" maxlength="4096" placeholder="${t('可补充', 'Optional')}"><span>${units(p.unit)}</span></div>`
  return `<div class="row${def?.kind === 'text' ? ' param-text' : ''}"><label class="grow">${slotLabel(p.key)}${input}</label>
 <button class="square quiet" type="button" data-unset="${k}" aria-label="${t('移除', 'Remove')} ${slotLabel(p.key)}">${icon('x')}</button></div>`
}
function parameters(path, values, step = false) {
  const options = [...state.slots.values()].filter(
    (s) => !values.some((p) => p.key === s.key) && s.scope !== (step ? 'document' : 'step'),
  )
  return `<div class="grid">${values.map((p, i) => paramRow(p, path, i)).join('')}</div>
 <select aria-label="${step ? t('添加步骤参数', 'Add step parameter') : t('添加参数', 'Add parameter')}" data-pick="${path}">${opt('', t('＋ 添加参数', '＋ Add parameter'))}${options.map((o) => opt(o.key, o[lang()])).join('')}</select>`
}
function step(doc, r, k, i) {
  const timed =
    doc.tags.includes('pour_over') ||
    [r.start_s, r.pour_duration_s, r.drip_finish_s, r.water_add_g, r.water_total_g].some(filled)
  return `${field(k + '.title', t('阶段名称', 'Stage'))}${area(k + '.text', t('操作说明', 'Instructions'))}
 <details ${timed ? 'open' : ''} data-time="${i}"><summary>${t('分段时间与注水', 'Timing and water')}</summary>
 <div class="grid three">${number(k + '.start_s', t('起点（秒）', 'Start (s)'))}${number(k + '.pour_duration_s', t('注水时长（秒）', 'Pour (s)'))}
 ${number(k + '.drip_finish_s', t('滴滤结束（秒）', 'Drip end (s)'))}
 ${field(k + '.water_add_g', t('本段注水（g）', 'Add (g)'), 'text', 'maxlength="128"')}
 ${field(k + '.water_total_g', t('累计注水（g）', 'Total (g)'), 'text', 'maxlength="128"')}</div><div class="help" data-sum="${i}"></div></details>
 ${parameters(k + '.params', r.params, true)}`
}
export function editor(item, review = null) {
  const host = review?.host || main
  const doc = review?.doc || (item ? structuredClone(item.doc) : empty())
  const back = item ? '/recipe/' + item.recipe_id : '/'
  if (!review) document.title = t('编辑配方', 'Recipe editor') + ' · RecipeInk'
  const get = (key) => key.split('.').reduce((o, k) => o[k], doc)
  const set = (key, value) => {
    const keys = key.split('.'),
      last = keys.pop()
    keys.reduce((o, k) => o[k], doc)[last] = value
  }
  const suggestions = () => {
    const tags = new Set([doc.category, ...doc.tags])
    const existing = new Set(
      doc.steps.flatMap((s) => s.params.filter((p) => filled(p.value)).map((p) => p.key)),
    )
    return [
      ...new Set(
        state.rules.filter((r) => r.all_of.every((k) => tags.has(k))).flatMap((r) => r.suggest),
      ),
    ].filter((k) => !existing.has(k))
  }
  const param = (k) => ({ key: k, value: null, unit: state.slots.get(k)?.unit || null })
  const recommended = review?.recommended || new WeakSet()
  function suggest() {
    const keys = suggestions()
    doc.params = doc.params.filter(
      (p) => !recommended.has(p) || filled(p.value) || keys.includes(p.key) || linked(p.key),
    )
    for (const k of keys)
      if (!doc.params.some((p) => p.key === k)) {
        const p = param(k)
        doc.params.push(p)
        recommended.add(p)
      }
  }
  function linked(key) {
    return [...doc.ingredients, ...doc.components].some((i) => i.param_key === key)
  }
  function clean() {
    const value = structuredClone(doc)
    value.params = value.params.filter((p) => filled(p.value) || linked(p.key))
    value.steps.forEach((s, i) => {
      s.seq = i + 1
      s.params = s.params.filter((p) => filled(p.value))
    })
    return value
  }
  function preview() {
    const missing = suggestions().filter((k) => !doc.params.some((p) => p.key === k && filled(p.value)))
    $('#missing').textContent = missing.length
      ? t(
          `可补充 ${missing.length} 项 · 未填项不会显示在制作卡上`,
          `${missing.length} optional fields · blanks are hidden on the card`,
        )
      : t(
          '按需添加，留空的参数不会出现在制作卡上。',
          'Add any parameter. Empty values stay off the card.',
        )
    $('#draft').innerHTML = read(clean())
    $('#inkSample').innerHTML = artwork(doc) || '<span>' + t('无配图', 'No image') + '</span>'
    $('#ratio-hint').textContent = ratioNote(doc)
    timeline(doc).forEach((r, i) => {
      const text = [
        filled(r.add) ? t('本段 ', 'Add ') + r.add + ' g' : '',
        filled(r.total) ? t('累计 ', 'Total ') + r.total + ' g' : '',
        ...r.problems,
      ].filter(Boolean)
      const el = $('[data-sum="' + i + '"]')
      el.textContent = text.join(' · ')
      el.classList.toggle('warn', !!r.problems.length)
    })
  }
  function changed() {
    if (review) review.changed()
    else window.riDirty = true
  }
  function update(el) {
    const key = el.dataset.field
    if (!key) return
    const prev = get(key)
    let v = el.value
    if (el.type === 'number') v = v === '' ? null : Number(v)
    else if (el.dataset.kind === 'bool') v = v === '' ? null : v === 'true'
    else if (
      v === '' &&
      !['name', 'description', 'text', 'notes', 'label'].includes(key.split('.').at(-1))
    )
      v = null
    else if (typeof prev === 'number' && String(prev) === v) v = prev
    if (key.endsWith('.param_key') && v) {
      const obj = get(key.slice(0, -10))
      if (filled(obj.amount) || filled(obj.unit)) {
        el.value = prev || ''
        toast(t('请先清空独立用量和单位', 'Clear the independent amount and unit first'))
        return
      }
    }
    set(key, v)
    changed()
    if (key === 'category' || key.endsWith('.param_key')) {
      suggest()
      draw()
    } else preview()
  }
  function draw() {
    const open = all('details[open]', host).map((el) => el.closest('[data-item]')?.dataset.item)
    const y = scrollY
    const parametersPanel = `<section class="panel stack"><h2>${t('制作参数', 'Parameters')}</h2><p class="hint" id="missing"></p>
   ${parameters('params', doc.params)}<div class="warn" id="ratio-hint"></div></section>`
    const heading = review
      ? `<div class="spread review-title"><h2>${review.manual ? t('手填配方', 'Manual entry') : t('核对配方', 'Review recipe')}</h2>
    <small>${review.source}</small></div>`
      : `<a class="crumb" href="${back}">${icon('back')}${t('返回', 'Back')}</a>
   <div class="titleline spread"><h1>${item ? t('编辑配方', 'Edit recipe') : t('新建配方', 'New recipe')}</h1>
   <small>${item ? 'V' + item.version : t('仅名称必填', 'Only a name is required')}</small></div>
   `
    host.innerHTML = `${heading}<form class="editor stack" id="editor">
   <div class="split"><div class="stack editfields">
   ${review && !review.manual ? parametersPanel : ''}
   <section class="panel stack"><h2>${t('基本信息', 'Basics')}</h2>
   <div class="grid">${field('name', t('配方名称 *', 'Name *'), 'text', 'required maxlength="200" placeholder="' + t('例如，冰手冲', 'Iced pour over') + '"')}
   ${field('name_en', t('英文名称', 'English name'))}
   ${select(
     'category',
     t('类别', 'Category'),
     opt('', t('未分类', 'Unsorted')) +
       [...new Set([...cats, doc.category])]
         .filter(Boolean)
         .map((k) => opt(k, state.tags.get(k)?.[lang()] || k))
         .join(''),
   )}
   ${number('base_servings', t('原方份数', 'Original servings'), 1)}</div>
   <div class="stack tight"><span class="label">${t('标签 · 选择后推荐相关参数', 'Tags · choose for suggested parameters')}</span>
   <div class="wrap">${[...new Set([...state.tags.keys(), ...doc.tags])]
     .filter((k) => !cats.includes(k))
     .map(
       (k) =>
         `<button type="button" data-tag="${esc(k)}" class="chip ${doc.tags.includes(k) ? 'active' : ''}" aria-pressed="${doc.tags.includes(k)}">${label(k)}</button>`,
     )
     .join('')}</div></div>
   ${area('description', t('描述', 'Description'))}
   ${inkEditor(doc)}${review ? '' : originals(doc.original_lines, true)}</section>
   ${collection('ingredients', t('原料', 'Ingredients'), t('添加原料', 'Add ingredient'), doc.ingredients, (r, k) => ingredient(doc, r, k))}
   <div><button class="quiet" type="button" id="ingredientTerm">${icon('globe')}${t('将原料加入词典', 'Add ingredient to dictionary')}</button></div>
   ${review && !review.manual ? '' : parametersPanel}
   ${collection('steps', t('制作步骤', 'Steps'), t('添加步骤', 'Add step'), doc.steps, (r, k, i) => step(doc, r, k, i))}
   ${collection('components', t('预制组件', 'Components'), t('添加组件', 'Add component'), doc.components, (r, k) => ingredient(doc, r, k))}
   ${collection(
     'custom_slots',
     t('自定义参数', 'Custom fields'),
     t('添加字段', 'Add field'),
     doc.custom_slots,
     (r, k) => `<div class="grid">
   ${field(k + '.label', t('标签', 'Label'), 'text', 'required maxlength="200"')}
   ${field(k + '.value', t('值', 'Value'))}${field(k + '.unit', t('单位', 'Unit'))}
   ${select(k + '.priority', t('显示优先级', 'Priority'), [1, 2, 3].map((v) => opt(v, v)).join(''))}${scale(k)}</div>`,
   )}
   <section class="panel">${area('notes', t('制作备注（公开）', 'Notes (public)'))}</section></div>
   <div class="aside sticky"><div class="panel stack"><div class="spread"><strong>${t('制作卡预览', 'Card preview')}</strong><span class="pill">${t('仅内容', 'Content')}</span></div><hr><div id="draft"></div></div></div></div>
   <div class="savedock stack tight"><div class="error" role="alert" id="save-error"></div><div class="actions">
   <button type="button" class="quiet mobile" id="toggle">${t('预览', 'Preview')}</button><div class="grow"></div>
   ${review ? `<a class="btn quiet" href="#lookup">${t('检索条件', 'Query')}</a>` : `<a class="btn quiet" href="${back}">${t('取消', 'Cancel')}</a>`}
   <button class="primary" type="submit">${icon('check')}${review && !review.manual ? t('收录配方', 'Add to library') : t('保存配方', 'Save recipe')}</button></div></div></form>`
    all('[data-field]', host).forEach((el) => {
      el.value = get(el.dataset.field) ?? ''
      el.addEventListener(el.tagName === 'SELECT' ? 'change' : 'input', () => {
        if (el.dataset.field.endsWith('.priority')) {
          set(el.dataset.field, Number(el.value))
          changed()
          preview()
        } else update(el)
      })
    })
    all('details', host).forEach((el) => {
      if (open.includes(el.closest('[data-item]')?.dataset.item)) el.open = true
    })
    all('[data-tag]').forEach(
      (btn) =>
        (btn.onclick = () => {
          changed()
          const k = btn.dataset.tag
          doc.tags = doc.tags.includes(k) ? doc.tags.filter((x) => x !== k) : [...doc.tags, k]
          suggest()
          draw()
        }),
    )
    all('[data-pick]').forEach(
      (el) =>
        (el.onchange = () => {
          if (!el.value) return
          const group = get(el.dataset.pick)
          group.push(param(el.value))
          changed()
          draw()
          $('[data-field="' + el.dataset.pick + '.' + (group.length - 1) + '.value"]').focus()
        }),
    )
    all('[data-unset]').forEach(
      (btn) =>
        (btn.onclick = () => {
          const key = btn.dataset.unset,
            p = get(key),
            path = key.slice(0, key.lastIndexOf('.'))
          if (path === 'params' && linked(p.key))
            return toast(t('请先解除原料用量引用', 'Unlink this ingredient first'))
          const list = get(path)
          list.splice(list.indexOf(p), 1)
          changed()
          draw()
        }),
    )
    all('[data-add]').forEach(
      (btn) =>
        (btn.onclick = () => {
          const k = btn.dataset.add
          const row =
            k === 'steps'
              ? { seq: doc.steps.length + 1, text: '', params: [] }
              : k === 'custom_slots'
                ? { label: '', priority: 3, scale_mode: 'manual' }
                : { name: '', scale_mode: 'linear' }
          doc[k].push(row)
          changed()
          draw()
          $('[data-item="' + k + '.' + (doc[k].length - 1) + '"] input').focus()
        }),
    )
    all('[data-move]').forEach(
      (btn) =>
        (btn.onclick = () => {
          const [k, idx, d] = btn.dataset.move.split(':'),
            i = Number(idx),
            delta = Number(d)
          const row = doc[k].splice(i, 1)[0]
          if (delta) doc[k].splice(i + delta, 0, row)
          changed()
          draw()
        }),
    )
    on('#toggle', (e) => {
      const isPreview = $('#editor').classList.toggle('previewing')
      e.currentTarget.textContent = isPreview ? t('继续编辑', 'Edit') : t('预览', 'Preview')
      if (review) host.scrollIntoView()
      else scrollTo(0, 0)
    })
    $('#editor').addEventListener(
      'invalid',
      (e) => {
        $('#editor').classList.remove('previewing')
        const details = e.target.closest('details')
        if (details) details.open = true
      },
      true,
    )
    bindInk(doc, () => {
      changed()
      draw()
      $('#artChoice').focus({ preventScroll: true })
    })
    on('#ingredientTerm', () => addIngredientTerm(doc, () => {
      changed()
      draw()
    }))
    on('#forgetOriginals', () => {
      doc.original_lines = []
      changed()
      draw()
    })
    on('#editor', save, 'submit')
    preview()
    scrollTo(0, y)
  }
  function leave(ref) {
    window.riDirty = false
    location.replace('/recipe/' + ref.recipe_id)
  }
  async function save(e) {
    e.preventDefault()
    const button = $('#editor [type=submit]')
    button.disabled = true
    const value = clean()
    try {
      if (!value.name.trim()) throw Error(t('请填写配方名称', 'Enter a recipe name'))
      if (review) {
        $('#editor').inert = true
        try {
          await review.save(value)
        } finally {
          if ($('#editor')) $('#editor').inert = false
        }
        return
      }
      leave(
        item
          ? await api('/recipes/' + item.recipe_id, 'PUT', {
              expected_version: item.version,
              doc: value,
            })
          : await api('/recipes', 'POST', value),
      )
    } catch (err) {
      if (!review && (err.code === 'version_conflict' || err.code === 'not_found')) {
        modal(
          t('保留你的编辑', 'Keep your changes'),
          `<p>${t('原配方已被修改或删除。可以把当前输入另存为独立配方，取消会保留编辑。', 'The original changed or was deleted. Save your draft as a separate recipe or cancel to continue editing.')}</p>
     <label>${t('新名称', 'New name')}<input name="name" maxlength="200" required value="${esc(value.name + t(' 副本', ' copy'))}"></label>
     <a class="btn" target="_blank" rel="noopener" href="${back}">${t('查看最新内容', 'View latest')}</a>`,
          t('另存为', 'Save as'),
          async (f) => leave(await api('/recipes', 'POST', { ...value, name: f.name })),
        )
      } else {
        $('#save-error').textContent = err.message
        if (err.status === 401)
          $('#save-error').insertAdjacentHTML(
            'beforeend',
            ` <a class="btn" href="/login" target="_blank" rel="noopener">${t('重新登录', 'Sign in')}</a>`,
          )
      }
      button.disabled = false
    }
  }
  suggest()
  draw()
}
window.addEventListener('beforeunload', (e) => {
  if (window.riDirty) {
    e.preventDefault()
    e.returnValue = ''
  }
})
