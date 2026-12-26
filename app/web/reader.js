import { localizeRecipe, originals } from './localize.js'
import { artwork } from './ink.js'
import {
  $,
  all,
  api,
  category,
  cleanup,
  date,
  esc,
  filled,
  icon,
  label,
  lang,
  main,
  modal,
  on,
  pageButtons,
  slotLabel,
  sourceLabel,
  state,
  t,
  title,
  toast,
  units,
} from './ui.js'

const exportNotice = () =>
  t(
    '单份 JSON 包含制作备注、灰度照片和原文对照（如有），不含私人笔记或评分。分享前请核对内容。',
    'Recipe JSON includes any public notes, grayscale photo and comparisons. Private notes and ratings stay out. Review the file before sharing.',
  )

const clock = (s) => Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0')
const readable = (v) => (typeof v === 'boolean' ? (v ? t('是', 'Yes') : t('否', 'No')) : esc(v))
const numeric = (v) => /^\d{1,128}(\.\d{1,128})?$/.test(String(v).trim())
const fixed = (v) => {
  const [a, b = ''] = String(v).trim().split('.')
  return BigInt(a + b.padEnd(128, '0'))
}
const decimal = (n) => {
  const s = String(n).padStart(129, '0')
  return s.slice(0, -128) + ('.' + s.slice(-128)).replace(/0+$/, '').replace(/\.$/, '')
}
export function timeline(doc) {
  let last = 0n,
    end = 0,
    hasWater = false
  const rows = doc.steps.map((step) => {
    const problems = []
    let add = step.water_add_g,
      total = step.water_total_g
    const water = filled(add) || filled(total)
    if (water) hasWater = true
    if (last !== null && water && (!filled(add) || numeric(add)) && (!filled(total) || numeric(total))) {
      if (
        (filled(total) && fixed(total) < last) ||
        (filled(add) && filled(total) && fixed(total) !== last + fixed(add))
      ) {
        problems.push(t('本段与累计水量不一致', 'Water totals conflict'))
        last = null
      } else {
        if (!filled(add)) add = decimal(fixed(total) - last)
        if (!filled(total)) total = decimal(last + fixed(add))
        last = fixed(total)
      }
    } else if (!filled(step.drip_finish_s) || water) last = null
    if (filled(step.start_s)) {
      if (step.start_s < end) problems.push(t('起点与前段时间重叠', 'Overlapping start time'))
      end = step.start_s + (step.pour_duration_s || 0)
    }
    if (filled(step.drip_finish_s) && step.drip_finish_s < end)
      problems.push(t('滴滤结束早于注水结束', 'Drip ends before pour'))
    return { add, total, problems }
  })
  const hot = doc.params.find((p) => p.key === 'water_g')?.value
  if (hasWater && last !== null && numeric(hot) && last !== fixed(hot))
    rows.at(-1).problems.push(t('累计与热水总量不符', 'Hot water total differs'))
  return rows
}
function paramValue(p) {
  const def = state.slots.get(p.key)
  const value = def?.options.find((o) => o.key === p.value)?.[lang()]
  return (value ? esc(value) : readable(p.value)) + (p.unit ? ' ' + units(p.unit) : '')
}
function pairs(items) {
  return items.length
    ? `<div class="lines">${items.map(([k, v]) => `<div class="row"><span>${k}</span><span class="amount">${v}</span></div>`).join('')}</div>`
    : ''
}
function params(items) {
  return pairs(
    items
      .filter((p) => filled(p.value))
      .map((p) => [p.label ? esc(p.label) : slotLabel(p.key), paramValue(p)]),
  )
}
export function ratioNote(doc) {
  const value = (k) => doc.params.find((p) => p.key === k)?.value
  const powder = value('dose_g'),
    water = value('water_g'),
    ice = value('ice_g')
  const parts = /^\s*([0-9.]+)\s*[:：/]\s*([0-9.]+)\s*$/.exec(value('ratio'))
  if (!parts || ![powder, water, parts[1], parts[2]].every(numeric)) return ''
  const target = fixed(powder) * fixed(parts[2]),
    basis = fixed(parts[1])
  if (!basis || !fixed(powder)) return t('请核对粉量和粉水比。', 'Check the dose and ratio.')
  if (target === basis * fixed(water)) return ''
  if (numeric(ice) && target === basis * (fixed(water) + fixed(ice)))
    return t(
      '该比例与热水加冰的总量相符，请核对粉水比口径。',
      'This ratio matches hot water plus ice. Check the basis.',
    )
  return t('粉水比与粉量、热水量不一致，请核对。', 'Check the ratio against dose and hot water.')
}
export function read(doc, heading = true) {
  const rows = timeline(doc),
    links = new Set()
  function food(list) {
    return list
      .filter((i) => filled(i.name))
      .map((i) => {
        const ref = doc.params.find((p) => p.key === i.param_key)
        if (ref) links.add(i.param_key)
        const amount = ref
          ? filled(ref.value)
            ? paramValue(ref)
            : ''
          : filled(i.amount)
            ? esc(i.amount) + ' ' + units(i.unit)
            : ''
        const extra = [i.spec, i.prep, i.role, i.note, i.detail].filter(filled)
        return [
          esc(i.name) + (extra.length ? `<p class="muted">${esc(extra.join(' · '))}</p>` : ''),
          amount,
        ]
      })
  }
  const ingredients = pairs(food(doc.ingredients)),
    components = pairs(food(doc.components))
  const properties = params([...doc.params.filter((p) => !links.has(p.key)), ...doc.custom_slots])
  const steps = doc.steps
    .map((s, i) => {
      const r = rows[i]
      const data = [
        [t('起点', 'Start'), s.start_s, clock],
        [t('注水时长', 'Duration'), s.pour_duration_s, clock],
        [t('本段', 'Add'), r.add, (v) => esc(v) + ' g'],
        [t('累计', 'Total'), r.total, (v) => esc(v) + ' g'],
        [t('滴滤结束', 'Drip end'), s.drip_finish_s, clock],
      ].filter((x) => filled(x[1]))
      const tags = data.map(([k, v, format]) => `<span class="tag">${k} ${format(v)}</span>`).join('')
      const values = params(s.params)
      if (!filled(s.title) && !filled(s.text) && !tags && !values) return ''
      return `<div class="step"><span class="num">${i + 1}</span><div class="grow stack tight">
   ${filled(s.title) ? `<strong>${esc(s.title)}</strong>` : ''}${filled(s.text) ? `<p>${esc(s.text)}</p>` : ''}
   ${tags ? `<div class="wrap">${tags}</div>` : ''}${values}
   ${r.problems.length ? `<div class="warn">${r.problems.join(' · ')}</div>` : ''}</div></div>`
    })
    .join('')
  const section = (k, v) => (v ? `<div><h3>${k}</h3>${v}</div>` : '')
  return `<div class="read stack roomy">
 ${heading ? `<h2>${title(doc) || t('未命名配方', 'Untitled')}</h2>` : ''}
 <div class="spread read-ink"><div class="wrap">${category(doc.category)}${doc.tags.map((k) => `<span class="tag">${label(k)}</span>`).join('')}
 ${doc.base_servings ? `<span class="pill">${doc.base_servings} ${t('份', 'servings')}</span>` : ''}</div>${artwork(doc)}</div>
 ${filled(doc.description) ? `<p>${esc(doc.description)}</p>` : ''}
 ${section(t('原料', 'Ingredients'), ingredients)}${section(t('预制组件', 'Components'), components)}
 ${section(t('制作参数', 'Parameters'), properties)}${ratioNote(doc) ? `<div class="warn">${ratioNote(doc)}</div>` : ''}${section(t('制作步骤', 'Steps'), steps)}
 ${section(t('制作备注', 'Notes'), filled(doc.notes) ? `<p>${esc(doc.notes)}</p>` : '')}</div>`
}
function copy(item) {
  modal(
    t('另存为', 'Save as'),
    `<label>${t('新配方名称', 'New name')}<input required maxlength="200" name="name" value="${esc(item.doc.name + t(' 副本', ' copy'))}"></label>`,
    t('创建副本', 'Create copy'),
    async (f) => {
      const result = await api('/recipes/' + item.recipe_id + '/copy', 'POST', {
        name: f.name,
        version: item.version,
      })
      location.assign('/recipe/' + result.recipe_id)
    },
  )
}
export async function detail(item) {
  const id = item.recipe_id,
    base = '/recipes/' + id
  const pref = state.admin ? await api(base + '/preferences') : null
  document.title = item.doc.name + ' · RecipeInk'
  main.innerHTML = `<a class="crumb" href="/">${icon('back')}${t('配方库', 'Library')}</a>
 <div class="spread titleline"><div class="grow"><h1>${title(item.doc)}</h1>
 <small>V${item.version} &nbsp; · &nbsp; ${sourceLabel(item.doc.source)}</small></div>
 <div class="actions">${
   pref
     ? `<a class="btn soft" href="/display?recipe=${id}">${icon('cup')}${t('去制作', 'Make')}</a>
 <button id="localize">${icon('globe')}${t('一键本地化', 'Localize recipe')}</button>
 <a class="btn" href="/recipe/${id}/history">${icon('history')}${t('历史', 'History')}</a>
 <a class="btn primary" href="/recipe/${id}/edit">${icon('edit')}${t('编辑', 'Edit')}</a>`
     : ''
 }</div></div>
 <div class="split"><section class="panel">${read(item.doc, false)}${originals(item.doc.original_lines)}</section><aside class="stack">
 ${
   pref
     ? `<form id="personal" class="panel stack"><div class="spread"><h2>${t('个人记录', 'Private')}</h2><span class="pill">${t('仅自己可见', 'Only you')}</span></div>
 <label class="row"><input type="checkbox" name="favorite" ${pref.favorite ? 'checked' : ''}>${t('加入收藏', 'Add to favorites')}</label>
 <label>${t('评分', 'Rating')}<select name="stars"><option value="">${t('未评分', 'Not rated')}</option>
 ${[1, 2, 3, 4, 5].map((i) => `<option value="${i}" ${i === pref.stars ? 'selected' : ''}>${'★'.repeat(i)}</option>`).join('')}</select></label>
 <label>${t('私人笔记', 'Private notes')}<textarea name="private_notes" maxlength="4096" rows="4">${esc(pref.private_notes)}</textarea></label>
 <button class="soft">${t('保存个人记录', 'Save preferences')}</button></form>`
     : ''
 }
 <section class="panel stack tight"><small class="muted" id="exportNotice">${exportNotice()}</small><a class="btn" href="/api${base}/export" download>${icon('export')}${t('导出公开配方', 'Export public recipe')} · JSON</a>
 ${
   pref
     ? `<button id="copy">${icon('copy')}${t('另存为', 'Save as')}</button>
 <button class="danger quiet" id="delete">${t('删除配方', 'Delete recipe')}</button>`
     : ''
 }</section></aside></div>`
  on(
    '#personal',
    () => {
      window.riDirty = true
    },
    'input',
  )
  on(
    '#personal',
    async (e) => {
      e.preventDefault()
      const f = e.target.elements
      await api(base + '/preferences', 'PUT', {
        favorite: f.favorite.checked,
        stars: Number(f.stars.value) || null,
        private_notes: f.private_notes.value,
      })
      window.riDirty = false
      toast(t('已保存，不增加版本', 'Saved without a new version'))
    },
    'submit',
  )
  on('#localize', () => localizeRecipe(item))
  on('#copy', () => copy(item))
  on('#delete', async () => {
    const plan = await api(base + '/delete-impact')
    if (plan.collection_ids.length || plan.active_targets.length)
      return toast(t('请先移除组合或展示中的引用', 'Remove references first'))
    modal(
      t('删除配方', 'Delete recipe'),
      `<p>${title(item.doc)}</p><div class="warn">${t(`将删除全部 ${plan.version_count} 个版本和个人记录。无法撤销。`, `Permanently delete all ${plan.version_count} versions and private notes.`)}</div>`,
      t('确认删除', 'Delete'),
      async () => {
        await api(
          base + '?expected_version=' + item.version + '&preview_id=' + plan.preview_id,
          'DELETE',
        )
        window.riDirty = false
        location.replace('/')
      },
      true,
    )
  })
}
function differences(doc, now) {
  const labels = {
    name: t('名称', 'Name'),
    name_en: t('英文名', 'English name'),
    category: t('类别', 'Category'),
    illustration: t('饮品插画', 'Drink illustration'),
    base_servings: t('份数', 'Servings'),
    description: t('描述', 'Description'),
    tags: t('标签', 'Tags'),
    params: t('制作参数', 'Parameters'),
    ingredients: t('原料', 'Ingredients'),
    steps: t('步骤', 'Steps'),
    components: t('组件', 'Components'),
    notes: t('备注', 'Notes'),
    custom_slots: t('自定义参数', 'Custom fields'),
  }
  const changes = Object.keys(labels)
    .filter((k) => JSON.stringify(doc[k]) !== JSON.stringify(now[k]))
    .map((k) => labels[k])
  return changes.length ? `<p class="hint">${t('变化项', 'Changed')} · ${changes.join(' / ')}</p>` : ''
}
export async function historyPage(item, offset = 0) {
  const id = item.recipe_id,
    base = `/recipes/${id}/versions`
  const list = await api(base + '?limit=12&offset=' + offset)
  main.innerHTML = `<a class="crumb" href="/recipe/${id}">${icon('back')}${title(item.doc)}</a>
 <div class="titleline spread"><h1>${t('版本历史', 'Version history')}</h1><button id="prune" class="danger" ${list.total <= 1 ? 'disabled' : ''}>${t('仅保留最新版', 'Keep latest only')}</button></div>
 <div class="split"><section id="selected" class="stack"></section><section class="panel stack tight">
 <h2>${t('已保留', 'Saved versions')} · ${list.total}</h2>
 ${list.items
   .map(
     (
       v,
     ) => `<button class="version" data-version="${v.version}"><strong>V${v.version} ${v.version === item.version ? t('当前', 'Current') : ''}</strong>
 <small>${v.restored_from ? t('恢复自', 'From') + ' V' + v.restored_from + ' · ' : ''}${date(v.created_at)}</small></button>`,
   )
   .join('')}
 ${pageButtons(list, 12)}</section></div>`
  // The initial version can arrive after a later click, especially with photos.
  let request = 0
  async function choose(v) {
    const chosen = ++request
    const version = await api(base + '/' + v),
      current = v === item.version
    if (chosen !== request) return
    all('[data-version]').forEach((b) => b.classList.toggle('active', Number(b.dataset.version) === v))
    $('#selected').innerHTML = `<small class="muted">${exportNotice()}</small><div class="actions"><strong>V${v}</strong>
     ${current ? '' : `<button class="primary" id="restore">${t('恢复此版', 'Restore')}</button>`}
     <button id="copy">${t('另存为', 'Save as')}</button><a class="btn" href="/api${base}/${v}/export" download>${t('导出', 'Export')}</a></div>
     ${current ? '' : `${differences(version.doc, item.doc)}<details class="panel"><summary>${t('与当前版本对比', 'Compare with current')} · V${item.version}</summary>${read(item.doc)}</details>`}
     <section class="panel">${read(version.doc)}</section>`
    on('#copy', () => copy(version))
    on('#restore', () =>
      modal(
        t('恢复', 'Restore') + ' V' + v,
        `<p>${t('内容变化时生成新版本，并按保留上限裁剪旧版。', 'Changes create a new version and apply your retention limit.')}</p>`,
        t('确认恢复', 'Restore'),
        async () => {
          await api(base + '/' + v + '/restore', 'POST', { expected_version: item.version })
          location.replace('/recipe/' + id)
        },
      ),
    )
  }
  all('[data-version]').forEach(
    (b) => (b.onclick = () => choose(Number(b.dataset.version)).catch((err) => toast(err.message))),
  )
  on('#prev', () => historyPage(item, offset - 12))
  on('#next', () => historyPage(item, offset + 12))
  on('#prune', () => cleanup(id, 1, false, () => historyPage(item)))
  await choose(list.items[0].version)
}
