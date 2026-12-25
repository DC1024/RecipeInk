import { feedback } from './devices.js'
import { $, all, api, esc, icon, main, modal, on, opt, t, toast } from './ui.js'
import { configure, download, orientation, savedArea, targetLabel } from './targets.js'

const sections = {
  overview: t('总览', 'Overview'),
  prep: t('备料', 'Prep'),
  details: t('详情', 'Details'),
}
const layouts = {
  together: t('多饮品同屏', 'Drinks together'),
  minimal: t('极简同屏', 'Minimal overview'),
  full: t('完整配方', 'Full recipes'),
  auto: t('自动排版', 'Auto'),
  single: t('单栏', 'Single'),
  double: t('双栏', 'Double'),
  primary: t('主杯优先', 'Primary'),
  grid: t('宫格', 'Grid'),
  timeline: t('时间轴', 'Timeline'),
}
const blank = () => ({
  pages: Object.keys(sections),
  layout: 'auto',
  primary_position: 1,
  quantity_view: 'per_serving',
  start_page: 1,
  selected_page: null,
  show_illustrations: true,
  expand_components: false,
  acknowledge_summary: false,
})
const named = (d) => t(d.name, d.name_en || d.name)
let recipes,
  groups,
  devices,
  items = [],
  options = blank(),
  layoutChosen = false,
  pagesChosen = false,
  group,
  device,
  preview,
  page = 1,
  plan,
  revision = 0
const recipe = (id) => recipes.find((x) => x.recipe_id === id)
const title = (i) => named(recipe(i.recipe_id))
const choice = (id, options, value) =>
  `<select id="${id}">${Object.entries(options)
    .map(([k, v]) => opt(k, v, value))
    .join('')}</select>`
const disabled = (when) => (when ? 'disabled' : '')
const together = (layout) => ['together', 'minimal'].includes(layout)
function singlePageTarget() {
  const p = device?.profile
  if (!p) return false
  if (p.transport === 'browser') return p.input === 'none'
  if (p.transport === 'pull')
    return !(p.interactive_controls && ['touch', 'pointer'].includes(p.input)) &&
      !(p.input === 'short_long' && p.atomic_batch && p.local_pages > 1)
  return p.local_pages === 1
}
function defaultsFor(count) {
  const layout = layoutChosen ? options.layout : count > 1 ? 'together' : 'auto'
  let pages = options.pages
  if (!pagesChosen) {
    if (together(layout) && singlePageTarget()) pages = ['overview']
    else if (layout === 'full') pages = ['details']
    else pages = Object.keys(sections)
  }
  // A compact overview can omit only steps and notes. Do not carry that
  // permission over to the different summary rules for a single recipe.
  const acknowledge_summary = layout === options.layout && options.acknowledge_summary
  return { layout, pages, acknowledge_summary }
}
const drinkCount = () => new Set(items.map((item) => item.recipe_id)).size
const button = (name, ico, label, off = false) =>
  `<button type="button" class="square quiet" title="${label}" aria-label="${label}" data-do="${name}" ${disabled(off)}>${icon(ico)}</button>`

async function list(path) {
  let result = []
  while (true) {
    const data = await api(path + '?limit=100&offset=' + result.length)
    result.push(...data.items)
    if (!data.items.length || result.length >= data.total) return result
  }
}
export async function display(query) {
  ;[recipes, groups, devices] = await Promise.all(['/recipes', '/collections', '/devices'].map(list))
  document.title = t('制作台', 'Display') + ' · RecipeInk'
  const start = recipe(+query.get('recipe'))
  if (start) items.push({ recipe_id: start.recipe_id, version: start.version, servings: 1 })
  device = devices[0]
  main.innerHTML = `<div class="spread titleline"><h1>${t('制作台', 'Display')}</h1>
 <div class="actions" id="groups"></div></div>
 <div class="workbench">
 <div class="stack">
 <section class="panel stack tight">
 <div class="spread"><h2>${t('本次制作', 'Drinks')} <span class="count" id="total"></span></h2>
 <button class="quiet" id="random">${t('随机选择', 'Random')}</button></div>
 ${recipes.length ? `<div class="row"><select class="grow" id="pick" aria-label="${t('选择饮品', 'Choose a recipe')}">${recipes.map((r) => opt(r.recipe_id, named(r) + ' · V' + r.version, start?.recipe_id)).join('')}</select><button class="soft" id="add">${icon('plus')}${t('添加', 'Add')}</button></div>` : `<a class="btn soft" href="/new">${icon('plus')}${t('先录入第一份配方', 'Create your first recipe')}</a>`}
 <div id="changes" class="warn"></div><div id="selection"></div>
 <div id="groupActions" class="actions"></div>
 </section>
 <section class="panel stack" id="options"></section>
 </div>
 <div class="stack">
 <section class="panel stack tight" id="stage">
 <div id="targets"></div>
 <div id="canvas" class="stack tight" aria-live="polite"></div>
 </section>
 <div id="saved"></div>
 </div></div>`
  on('#add', () => {
    if (items.length >= 100) throw Error(t('最多选择 100 项', 'Limit of 100 selections'))
    const r = recipe(+$('#pick').value)
    items.push({ recipe_id: r.recipe_id, version: r.version, servings: 1 })
    reset()
  })
  on('#random', randomize)
  groupPicker()
  selection()
  settings()
  await targetArea()
}
function groupPicker() {
  $('#groups').innerHTML =
    `<select id="group" aria-label="${t('常用组合', 'Collections')}">${opt('', t('常用组合', 'Collections'), '')}${groups.map((g) => opt(g.id, g.name, group?.id)).join('')}</select>
 ${group ? `<button class="quiet danger" id="deleteGroup">${t('删除组合', 'Delete group')}</button>` : ''}`
  $('#group').value = group?.id || ''
  on(
    '#group',
    async () => {
      const id = +$('#group').value
      if (
        window.riDirty &&
        !confirm(
          t(
            '切换组合会放弃当前未保存的制作清单。继续吗？',
            'Discard the current selection and switch collection?',
          ),
        )
      ) {
        $('#group').value = group?.id || ''
        return
      }
      if (id) {
        const [g, latest] = await Promise.all([api('/collections/' + id), list('/recipes')])
        group = g
        recipes = latest
        const changed = g.items.filter((x) => recipe(x.recipe_id).version !== x.seen_version)
        items = g.items.map((x) => ({
          recipe_id: x.recipe_id,
          servings: x.servings,
          version: recipe(x.recipe_id).version,
        }))
        options = structuredClone(g.options)
        layoutChosen = pagesChosen = true
        $('#changes').textContent = changed.length
          ? t('已使用新版 · ', 'Updated to latest · ') +
            changed
              .map((x) => title(x) + ` V${x.seen_version} → V${recipe(x.recipe_id).version}`)
              .join(' / ')
          : ''
      } else {
        group = null
        items = []
        options = blank()
        layoutChosen = pagesChosen = false
        $('#changes').textContent = ''
      }
      groupPicker()
      reset(false)
    },
    'change',
  )
  on('#deleteGroup', () =>
    modal(
      t('删除常用组合', 'Delete collection'),
      `<p>${esc(group.name)} · ${t('配方与已保存的展示不受影响。', 'Recipes and saved displays are preserved.')}</p>`,
      t('删除', 'Delete'),
      async () => {
        await api('/collections/' + group.id + '?expected_revision=' + group.revision, 'DELETE')
        groups = groups.filter((g) => g.id !== group.id)
        group = null
        groupPicker()
        selection()
      },
      true,
    ),
  )
}
function saveGroup(update) {
  modal(
    update ? t('更新组合', 'Update collection') : t('保存常用组合', 'Save collection'),
    `<label>${t('组合名', 'Name')}<input name="name" required maxlength="200" value="${update ? esc(group.name) : ''}"></label>
 <p>${t('保存顺序、杯数和页面偏好。下次打开会使用各配方的最新版。', 'Save order, servings and page preferences. Reopening uses the latest versions.')}</p>`,
    t('保存', 'Save'),
    async (f) => {
      const body = {
        name: f.name.trim(),
        items: items.map((x) => ({
          recipe_id: x.recipe_id,
          servings: x.servings,
          seen_version: recipe(x.recipe_id).version,
        })),
        options,
      }
      if (update) body.expected_revision = group.revision
      group = await api(
        update ? '/collections/' + group.id : '/collections',
        update ? 'PUT' : 'POST',
        body,
      )
      groups = [group, ...groups.filter((g) => g.id !== group.id)]
      $('#changes').textContent = ''
      groupPicker()
      selection()
      window.riDirty = false
      toast(t('常用组合已保存', 'Collection saved'))
    },
  )
}
function selection() {
  const total = items.reduce((a, i) => a + i.servings, 0)
  $('#total').textContent = total + t(' 杯', ' cups')
  $('#selection').innerHTML = items
    .map(
      (x, i) => `<article class="mix" data-index="${i}">
 <div class="spread"><a class="grow" target="_blank" rel="noreferrer" href="/recipe/${x.recipe_id}"><strong>${esc(title(x))}</strong></a>
 <button class="versionPicker" data-do="history">V${x.version} ▾</button>
 ${button('remove', 'x', t('移除', 'Remove'))}</div>
 <div class="spread"><div class="row">
 <div class="counter"><button aria-label="${t('减少一杯', 'Minus one')}" data-do="minus" ${disabled(x.servings <= 1)}>−</button>
 <input type="number" aria-label="${t('杯数', 'Cups')}" value="${x.servings}" min="1" max="9999" inputmode="numeric">
 <button aria-label="${t('增加一杯', 'Plus one')}" data-do="plus" ${disabled(x.servings >= 9999)}>+</button></div>
 <small>${t('杯', 'cups')}</small></div>
 <div class="row">${button('up', 'up', t('上移', 'Up'), i === 0)}${button('down', 'down', t('下移', 'Down'), i === items.length - 1)}</div></div></article>`,
    )
    .join('')
  $('#groupActions').innerHTML = items.length
    ? `<button class="quiet" id="saveGroup">${icon('book')}${group ? t('另存组合', 'Save as new') : t('保存常用组合', 'Save collection')}</button>${group ? `<button class="soft" id="updateGroup">${t('更新组合', 'Update collection')}</button>` : ''}`
    : ''
  on('#saveGroup', () => saveGroup(false))
  on('#updateGroup', () => saveGroup(true))
  for (const el of all('.mix')) {
    const i = +el.dataset.index,
      x = items[i]
    on(
      `[data-index="${i}"] input`,
      (e) => {
        const n = +e.target.value
        if (!Number.isInteger(n) || n < 1 || n > 9999) {
          e.target.value = x.servings
          return
        }
        x.servings = n
        reset()
      },
      'change',
    )
    on(`[data-index="${i}"]`, async (e) => {
      const action = e.target.closest('[data-do]')?.dataset.do
      if (!action) return
      if (action === 'history') {
        const versions = await list('/recipes/' + x.recipe_id + '/versions')
        return modal(
          t('选择保留版本', 'Choose version'),
          `<label>${esc(title(x))}<select name="version">${versions.map((v) => opt(v.version, 'V' + v.version + ' · ' + v.created_at.slice(0, 10), x.version)).join('')}</select></label>`,
          t('使用此版', 'Use version'),
          (f) => {
            x.version = +f.version
            reset()
          },
        )
      }
      const primary = items[options.primary_position - 1]
      if (action === 'remove') items.splice(i, 1)
      if (action === 'minus') x.servings--
      if (action === 'plus') x.servings++
      if (action === 'up' || action === 'down')
        items.splice(i + (action === 'up' ? -1 : 1), 0, ...items.splice(i, 1))
      options.primary_position = Math.max(1, items.indexOf(primary) + 1)
      reset()
    })
  }
}
function settings() {
  Object.assign(options, defaultsFor(drinkCount()))
  const order = [...options.pages, ...Object.keys(sections).filter((k) => !options.pages.includes(k))]
  const compact = together(options.layout)
  const minimal = options.layout === 'minimal'
  const hint = !options.pages.includes('overview') && compact
    ? t('勾选「总览」后可同屏显示多款饮品。', 'Enable Overview to show drinks together.')
    : minimal
      ? t('总览保留原料、用量和参数，标明省略的步骤和备注。详情页保留全文。', 'Keep ingredients, amounts and parameters. Label omitted steps and notes. Details remain complete.')
      : options.layout === 'together'
        ? t('总览优先同屏显示，最多 4 款。空间不足时分页。', 'Show up to four drinks together on the overview. Split only when needed.')
        : options.layout === 'full'
          ? t('每款饮品单独展示，保留全部步骤，长配方自动分页。', 'One recipe at a time, with all steps. Long recipes continue on the next page.')
          : ''
  $('#options').innerHTML = `<h2>${t('页面与排版', 'Page layout')}</h2>
 <div class="grid">
 <label>${t('用量', 'Amounts')}${choice('amount', { per_serving: t('每杯', 'Per cup'), total: t('合计', 'Total') }, options.quantity_view)}</label>
 <label>${t('版式', 'Layout')}${choice('layout', layouts, options.layout)}</label>
 ${items.length > 1 ? `<label class="full">${t('主杯', 'Primary drink')}<select id="primary">${items.map((x, i) => opt(i + 1, i + 1 + ' · ' + title(x), options.primary_position)).join('')}</select></label>` : ''}
 </div>
 <label class="row"><input id="artEnabled" type="checkbox" ${options.show_illustrations !== false ? 'checked' : ''}>${t('显示饮品插画', 'Show drink illustrations')}</label>
 <small>${t('文字优先。空间不足、备料页和极简总览不配图。', 'Text comes first. Images hide on tight pages, prep lists and minimal overviews.')}</small>
 ${hint ? `<small id="layoutHint">${hint}</small>` : ''}
 <div id="sections">${order
   .map(
     (
       key,
       i,
     ) => `<div class="spread"><label class="row"><input type="checkbox" value="${key}" ${options.pages.includes(key) ? 'checked' : ''} ${disabled(options.pages.length === 1 && i === 0)}>${sections[key]}</label>
 ${i < options.pages.length ? `<div class="row">${button(i + '-up', 'up', t('提前', 'Earlier'), !i)}${button(i + '-down', 'down', t('延后', 'Later'), i === options.pages.length - 1)}</div>` : ''}</div>`,
   )
   .join('')}</div>
 <details id="advanced"><summary>${t('备料与内容缩减', 'Prep and overflow')}</summary><div class="stack tight">
 <label class="row"><input id="expand" type="checkbox" ${options.expand_components ? 'checked' : ''}>${t('按份展开预制组件', 'Expand linked components by serving')}</label>
 ${minimal || options.layout === 'full' ? '' : `<label class="row"><input id="summary" type="checkbox" ${options.acknowledge_summary ? 'checked' : ''}>${compact ? t('同屏放不下时，允许总览省略步骤与备注并标记', 'Allow labeled step and note omissions if needed to fit') : t('允许摘要，标记省略内容', 'Allow labeled summaries')}</label>`}
 <button id="alias">${t('确认原料别名', 'Confirm an ingredient alias')}</button></div></details>`
  for (const [id, key] of Object.entries({
    amount: 'quantity_view',
    layout: 'layout',
    primary: 'primary_position',
    artEnabled: 'show_illustrations',
    expand: 'expand_components',
    summary: 'acknowledge_summary',
  })) {
    on(
      '#' + id,
      (e) => {
        if (id === 'layout') {
          const next = e.target.value
          if (next === 'minimal' && !confirm(t(
            '极简同屏会在总览中省略步骤和备注，并标出省略数量。配方原文不变。继续吗？',
            'Omit steps and notes from the overview and show their counts? Original recipes are unchanged.',
          ))) {
            e.target.value = options.layout
            return
          }
          layoutChosen = true
          options.acknowledge_summary = next === 'minimal'
          if (together(next) && !options.pages.includes('overview')) options.pages.unshift('overview')
        }
        options[key] =
          e.target.type === 'checkbox'
            ? e.target.checked
            : id === 'primary'
              ? +e.target.value
              : e.target.value
        window.riDirty = items.length > 0
        if (id === 'layout') settings()
        invalidate()
      },
      'change',
    )
  }
  on('#sections', (e) => {
    const move = e.target.closest('[data-do]')?.dataset.do
    if (move) {
      const [i, dir] = move.split('-')
      options.pages.splice(+i + (dir === 'up' ? -1 : 1), 0, ...options.pages.splice(+i, 1))
    } else if (e.target.type === 'checkbox')
      options.pages = all('#sections input:checked').map((el) => el.value)
    else return
    pagesChosen = true
    settings()
    window.riDirty = items.length > 0
    invalidate()
  })
  on('#alias', () =>
    modal(
      t('确认原料别名', 'Ingredient alias'),
      `
 <p>${t('相同名称和规格的旧匹配会被覆盖。已有明确标识的原料优先使用原标识。', 'Replace the match for this name and specification. An explicit ingredient key takes precedence.')}</p>
 <label>${t('原料名', 'Name')}<input name="alias" required></label><label>${t('规格', 'Specification')}<input name="spec"></label>
 <label>${t('统一标识，如 milk', 'Key, e.g. milk')}<input name="ingredient_key" pattern="[a-z][a-z0-9_]{0,63}" required></label>
 <label>${t('缺省单位（可选）', 'Default unit (optional)')}<input name="default_unit"></label>`,
      t('确认', 'Confirm'),
      async (f) => {
        await api('/ingredient-aliases', 'PUT', { ...f, default_unit: f.default_unit || null })
        invalidate()
        toast(t('已保存原料匹配', 'Alias saved'))
      },
    ),
  )
}

function reset(clear = true) {
  if (!items.length) {
    layoutChosen = pagesChosen = false
    options = blank()
  }
  window.riDirty = clear && items.length > 0
  selection()
  settings()
  invalidate(clear)
}
function invalidate(clear = true) {
  revision++
  preview = null
  if (clear) {
    options.start_page = 1
    options.selected_page = null
  }
  canvas()
}
async function refreshSaved() {
  const d = device
  const current = d ? await api('/display/saved/' + d.id) : null
  if (device !== d) return
  savedArea(d, current, refreshSaved)
  on('#removeTarget', () =>
    modal(
      t('移除目标', 'Remove target'),
      `<p>${esc(d.name)} · ${t('将删除该目标的展示副本，并使阅读链接失效。', 'Delete the saved display and revoke the link.')}</p>`,
      t('确认移除', 'Remove'),
      async () => {
        await api('/devices/' + d.id + '?expected_revision=' + d.revision, 'DELETE')
        devices = devices.filter((x) => x !== d)
        device = devices[0]
        await targetArea()
      },
      true,
    ),
  )
}
async function targetArea() {
  $('#targets').innerHTML = `<div class="spread">
 <h2>${t('屏幕预览', 'Screen preview')}</h2>
 <button id="newTarget" class="quiet">${icon('plus')}${t('添加目标', 'Add target')}</button></div>
 ${device ? `<div class="row target-pick"><select id="target" class="grow" aria-label="${t('展示目标', 'Display target')}">${devices.map((d) => opt(d.id, d.name, device.id)).join('')}</select><button id="configure" aria-label="${t('调整目标', 'Edit target')}">${icon('settings')}</button></div><div class="spread"><small>${targetLabel(device)}</small><button class="quiet" id="calibrate">${icon('export')}${t('方向测试卡', 'Test card')}</button></div>` : ''}`
  const done = async (d) => {
    devices = [d, ...devices.filter((x) => x.id !== d.id)]
    device = d
    await targetArea()
  }
  on('#calibrate', async () => {
    const response = await fetch('/api/devices/' + device.id + '/test-card')
    if (!response.ok)
      throw Error(t('无法生成测试卡，请检查目标尺寸和边距。', 'Check target dimensions and margins.'))
    const a = document.createElement('a')
    a.href = URL.createObjectURL(await response.blob())
    a.download = 'recipeink-test.png'
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 30000)
  })
  on('#newTarget', () => configure(null, done))
  on('#configure', () => configure(device, done))
  on(
    '#target',
    async (e) => {
      device = devices.find((x) => x.id === e.target.value)
      await targetArea()
    },
    'change',
  )
  $('#saved').replaceChildren()
  settings()
  invalidate()
  await refreshSaved()
}
function randomize() {
  if (!device) return $('#newTarget').click()
  const cats = [...new Set(recipes.map((x) => x.category).filter(Boolean))]
  modal(
    t('随机选择', 'Random selection'),
    `<label>${t('饮品数', 'Drinks')}<input type="number" name="count" min="1" max="100" value="1" required></label>
 <label>${t('范围', 'Category')}<select name="category">${opt('', t('全部', 'All'))}${cats.map((k) => opt(k, { coffee: t('咖啡', 'Coffee'), tea: t('茶', 'Tea'), cocktail: t('鸡尾酒', 'Cocktail') }[k] || k)).join('')}</select></label>
 <small>${t('替换草稿并预览，已保存的展示不变。', 'Replace the draft and preview. The saved display stays unchanged.')}</small>`,
    t('随机预览', 'Preview selection'),
    async (f) => {
      const result = await api('/display/random', 'POST', {
        target_id: device.id,
        count: +f.count,
        category: f.category || null,
        options: { ...options, ...defaultsFor(+f.count), primary_position: 1, selected_page: null, start_page: 1 },
        language: t('zh-CN', 'en-US'),
      })
      recipes = await list('/recipes')
      group = null
      $('#changes').textContent = ''
      groupPicker()
      items = result.plan.items
      options.primary_position = 1
      reset()
      plan = result.plan
      preview = result.preview
      page = 1
      canvas()
    },
  )
}
async function generate(overrides = {}) {
  const id = ++revision
  if (Object.keys(overrides).length) window.riDirty = true
  const updated = { ...options, ...overrides }
  const next = {
    ...updated,
    items: items.map((x) => ({ ...x })),
    target_id: device.id,
    language: t('zh-CN', 'en-US'),
  }
  $('#canvas').innerHTML = `<div class="emptyFrame">${t('正在排版…', 'Rendering…')}</div>`
  try {
    const data = await api('/display/preview', 'POST', next)
    if (id !== revision) return
    options = updated
    plan = next
    preview = data
    page = options.start_page <= data.pages.length ? options.start_page : 1
  } finally {
    if (id === revision) canvas()
  }
}
function canvas() {
  const root = $('#canvas')
  const current = preview?.pages[page - 1],
    count = preview?.pages.length || 0
  const full = preview?.pages.find((x) => x.kind === 'overview')
  const empty = !items.length
    ? t('添加配方后，在这里查看制作卡。', 'Add a recipe to preview its card.')
    : !device
      ? t('添加网页、设备取图或图片导入目标。', 'Add a reader, device or image target.')
      : t('按所选尺寸生成黑白制作卡。', 'Render a black-and-white card at the selected size.')
  const revert = options.selected_page || options.start_page !== 1
  const warnings = preview?.notices || []
  const overview = current?.kind === 'overview' && together(options.layout)
  const overviewNames = (p) => p.item_positions.map((n) => title(items[n - 1])).join('、')
  root.innerHTML = `${
    current
      ? `<div class="frame"><a target="_blank" rel="noreferrer" href="/api/display/preview/${preview.preview_id}/frame?page=${page}" title="${t('查看原图', 'Open full size')}"><img id="ink" alt="${sections[current.kind]} · ${page}" src="/api/display/preview/${preview.preview_id}/frame?page=${page}"></a></div>
 <div class="spread"><div class="row">
 <button class="square" id="prevFrame" aria-label="${t('上一页', 'Previous')}" ${disabled(page === 1)}>${icon('back')}</button>
 <select id="page" aria-label="${t('选择页面', 'Select page')}">${preview.pages.map((p) => opt(p.page, `${p.page} / ${count} · ${sections[p.kind]}${options.start_page === p.page ? ' ✦' : ''}`, page)).join('')}</select>
 <button class="square" id="nextFrame" aria-label="${t('下一页', 'Next')}" ${disabled(page === count)}>${icon('next')}</button>
 </div><small>${current.width} × ${current.height} · ${layouts[current.layout]}</small></div>
 ${overview ? `<small id="overviewInfo">${t('本页', 'On this page')} · ${esc(overviewNames(current))}</small>` : ''}
 ${
   count > 1
     ? `<div class="actions">
 ${full && page !== full.page ? `<button class="quiet" id="overview">${t('总览', 'Overview')}</button>` : ''}
 ${preview.can_save || preview.issues.some((i) => i.code === 'invalid_page') ? `<button class="quiet" id="start" ${disabled(options.start_page === page)}>${options.start_page === page ? t('✦ 当前首屏', '✦ Start page') : t('设为首屏', 'Start here')}</button>` : ''}
 <button class="soft" id="only">${t('仅用此页', 'Only this page')}</button></div>`
     : ''
 }`
      : `<div class="emptyFrame"><img src="/assets/drinks.svg" alt=""><p>${empty}</p></div>`
  }
 ${warnings.length ? `<div class="warn">${warnings.map((w) => `<p>${esc(w)}</p>`).join('')}</div>` : ''}
 ${current?.omitted.length ? `<details><summary>${t('查看本页省略项', 'Omissions on this page')}</summary>${current.omitted.map((x) => `<p>${esc(omission(x))}</p>`).join('')}</details>` : ''}
 <div class="actions">
 ${revert ? `<button id="allPages">${t('重置选页', 'Reset pages')}</button>` : ''}
 ${!device ? '' : `<button class="${preview ? '' : 'primary grow'}" id="preview" ${disabled(!items.length)}>${preview ? t('重新预览', 'Preview again') : t('生成预览', 'Preview')}</button>`}
 ${preview ? `<button class="primary grow" id="publish" ${disabled(!preview.can_save)}>${icon('check')}${t('保存展示', 'Save display')}</button>` : ''}
 </div>
 <div id="feedback" role="status"></div>
 ${current ? `<div class="actions outputs">${orientation('orientation')}<button id="png">${icon('export')}PNG</button>${count > 1 ? `<button id="zip">${icon('export')}ZIP · ${count}</button>` : ''}</div>` : ''}
 ${preview ? `<details class="prep"><summary>${t('本次备料合计', 'Prep totals')}</summary>${preview.prep.map((s) => `<p>${esc(s)}</p>`).join('')}</details>` : ''}`
  function flip(n) {
    const angle = $('#orientation').value
    page = n
    canvas()
    $('#orientation').value = angle
  }
  on('#preview', () => generate())
  on('#overview', () => flip(full.page))
  on('#page', (e) => flip(+e.target.value), 'change')
  on('#prevFrame', () => flip(page - 1))
  on('#nextFrame', () => flip(page + 1))
  on('#only', () => generate({ selected_page: page, start_page: 1 }))
  on('#start', () => generate({ start_page: page }))
  on('#allPages', () => generate({ selected_page: null, start_page: 1 }))
  on('#png', () => download({ preview_id: preview.preview_id }, 'png', page, $('#orientation').value))
  on('#zip', () => download({ preview_id: preview.preview_id }, 'zip', null, $('#orientation').value))
  on(
    '#ink',
    () => {
      $('#publish').disabled = true
      toast(t('预览图已过期，请重新预览。', 'Preview expired. Preview again.'))
    },
    'error',
  )
  on('#publish', async () => {
    const id = revision
    const btn = $('#publish')
    btn.disabled = true
    try {
      $('#saved').inert = true
      const result = await api('/display/current', 'POST', { ...plan, preview_id: preview.preview_id })
      if (id !== revision) return
      $('#feedback').className = 'hint'
      $('#feedback').textContent = feedback[result.next_action]
      window.riDirty = false
      preview = { ...preview, can_save: false }
      await refreshSaved()
    } catch (err) {
      btn.disabled = false
      throw err
    } finally {
      $('#saved').inert = false
    }
  })
}
function omission(issue) {
  const parts = issue.path.split('/')
  const name = title(items[+parts[2]])
  const field =
    {
      ingredients: t('原料', 'Ingredient'),
      components: t('组件', 'Component'),
      steps: t('步骤', 'Step'),
      params: t('参数', 'Parameter'),
      custom_slots: t('自定义项', 'Custom'),
      notes: t('备注', 'Notes'),
      description: t('说明', 'Description'),
    }[parts[4]] || parts[4]
  return `${name} · ${field} ${parts[5] ? Number(parts[5]) + 1 : ''}`
}
