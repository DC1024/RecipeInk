import { $, all, api, esc, icon, modal, on, opt, t, toast } from './ui.js'

const scopes = {
  ingredient: t('原料与组件', 'Ingredient or component'),
  drink: t('饮品名', 'Drink name'),
  term: t('参数与预处理', 'Parameter or prep'),
  phrase: t('步骤整句', 'Whole step or title'),
}
const measures = {
  auto: t('沿用内置判断', 'Use built-in rules'),
  liquid: t('按液体换算', 'Treat as fluid'),
  keep: t('保留原值', 'Leave unchanged'),
}
const samples = {
  coffee: t('果香咖啡', 'Fruit coffees'),
  tea: t('花果茶饮', 'Fruit & floral teas'),
  cocktail: t('清爽调酒', 'Highballs'),
}
const dictionaryPath = '/settings/dictionary'
const choose = (id, label) => `<button id="${id}">${label}</button><input hidden type="file" id="${id}File" accept=".json,application/json">`

function download(name, value) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([JSON.stringify(value)], {type: 'application/json'}))
  a.download = name + '.json'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 30000)
}
function upload(id, limit, preview) {
  const input = $('#' + id + 'File')
  on('#' + id, () => input.click())
  on('#' + id + 'File', async () => {
    const [file] = input.files
    input.value = ''
    if (!file) return
    if (file.size > limit * 1024) throw Error(t('文件大小上限为 ', 'File size limit is ') + limit + ' KiB')
    let data
    try {
      data = JSON.parse(await file.text())
    } catch {
      throw Error(t('无法读取文件，请选择 UTF-8 JSON。', 'Choose a UTF-8 JSON file.'))
    }
    try {
      await preview(data)
    } catch (err) {
      if (err.code === 'invalid') {
        const hint = id === 'importTerms'
          ? t('请选择词典 JSON，检查词条是否重复或为空。', 'Choose a dictionary JSON file and check for duplicate or empty entries.')
          : t('请选择离线配方包 JSON。单份配方请在配方库导入。', 'Choose a pack JSON. Import single recipes in the library.')
        throw Error(hint + ' ' + err.message)
      }
      throw err
    }
  }, 'change')
}
function termLine(term) {
  return `<small>${term.enabled ? '' : t('已停用 · ', 'Disabled · ')}${scopes[term.scope]}${term.measure === 'auto' ? '' : ' · oz ' + measures[term.measure]}</small>
  <div><b>${esc(term.source)}</b> → ${esc(term.target)}</div>`
}

async function dictionary() {
  let state = await api(dictionaryPath)
  $('#glossary').innerHTML = `<div class="spread"><h2>${t('自定义词典', 'Custom dictionary')}</h2><small id="termCount"></small></div>
   <p class="muted">${t('优先匹配完整原文。新规则用于检索和本地化预览，不会自动改写配方。', 'Exact matches take priority during searches and previews. Saved recipes stay unchanged.')}</p>
   <div class="actions"><button class="primary" id="addTerm">${icon('plus')}${t('添加词条', 'Add entry')}</button>
   ${choose('importTerms', t('导入词典', 'Import'))}<button id="exportTerms">${t('导出', 'Export')}</button></div>
   <input type="search" id="filterTerms" aria-label="${t('查找词条', 'Find entries')}" placeholder="${t('查找原文或译名', 'Search terms or translations')}">
   <div class="offline-list" id="termRows"></div>`

  async function save(terms, revision = state.revision) {
    try {
      state = await api(dictionaryPath, 'PUT', {revision, glossary: {schema_version: 1, terms}})
    } catch (err) {
      if (err.code === 'invalid') throw Error(t('请检查词条是否重复、为空或超过 500 条。', 'Check for duplicate or blank entries and the 500 entry limit.'))
      throw err
    }
    $('#filterTerms').value = ''
    draw()
    toast(t('词典已保存', 'Dictionary saved'))
  }
  function edit(index) {
    const {terms} = state.glossary
    const term = terms[index] || {scope: 'ingredient', source: '', target: '', enabled: true}
    modal(index < 0 ? t('添加词条', 'Add entry') : t('编辑词条', 'Edit entry'),
      `<label>${t('匹配范围', 'Scope')}<select name="scope" id="termScope">${Object.entries(scopes).map(([k,v]) => opt(k,v,term.scope)).join('')}</select></label>
       <label>${t('原文', 'Original')}<input name="source" maxlength="200" required placeholder="Gin" value="${esc(term.source)}"></label>
       <label>${t('显示为', 'Display as')}<input name="target" maxlength="200" required placeholder="琴酒" value="${esc(term.target)}"></label>
       <label id="measureRow">${t('未注明类型的 oz', 'Unspecified oz')}<select name="measure">${Object.entries(measures).map(([k,v]) => opt(k,v,term.measure)).join('')}</select>
       <small>${t('只在确认原料是液体时选择换算。单位偏好仍然有效。', 'Only convert known liquids. Unit preferences still apply.')}</small></label>
       <label class="row"><input name="enabled" type="checkbox" ${term.enabled ? 'checked' : ''}>${t('启用', 'Enabled')}</label>`,
      t('保存', 'Save'), async (f) => {
        const next = {...f, enabled: Boolean(f.enabled), measure: f.scope === 'ingredient' ? f.measure : 'auto'}
        await save(index < 0 ? [next, ...terms] : terms.map((v,i) => i === index ? next : v))
      })
    const sync = () => $('#measureRow').hidden = $('#termScope').value !== 'ingredient'
    on('#termScope', sync, 'change')
    sync()
  }
  function draw() {
    const {terms} = state.glossary
    const q = $('#filterTerms').value.trim().toLowerCase()
    $('#termCount').textContent = terms.length + ' / 500'
    $('#filterTerms').hidden = $('#exportTerms').disabled = !terms.length
    $('#termRows').innerHTML = terms.map((term,i) => {
      if (![term.source, term.target].some(s => s.toLowerCase().includes(q))) return ''
      return `<div class="offline-item"><div class="${term.enabled ? '' : 'muted'}">${termLine(term)}</div>
        <div class="actions"><button class="quiet" data-edit="${i}">${t('编辑','Edit')}</button>
        <button class="quiet" data-enable="${i}">${term.enabled ? t('停用','Disable') : t('启用','Enable')}</button>
        <button class="quiet" data-remove="${i}">${t('删除','Delete')}</button></div></div>`
    }).join('') || `<small>${q ? t('没有匹配项', 'No matches') : t('例如，将 Gin 显示为「琴酒」。', 'Example: display Gin as 琴酒.')}</small>`
  }
  on('#termRows', async (e) => {
    const {terms} = state.glossary
    const {edit: idx, enable, remove} = e.target.dataset
    if (idx !== undefined) edit(+idx)
    if (enable !== undefined) await save(terms.map((v,i) => i === +enable ? {...v, enabled: !v.enabled} : v))
    if (remove !== undefined) modal(t('删除此词条？','Delete this entry?'), termLine(terms[remove]),
      t('删除','Delete'), () => save(terms.filter((_,i) => i !== +remove)), true)
  })
  on('#filterTerms', draw, 'input')
  on('#addTerm', () => edit(-1))
  on('#exportTerms', () => download('RecipeInk-dictionary', state.glossary))
  upload('importTerms', 1024, async (data) => {
    const plan = await api(dictionaryPath + '/preview', 'POST', data)
    modal(t('合并词典', 'Merge dictionary'),
      `<p>${t('文件词条', 'In file')} ${data.terms.length} · ${t('合并后', 'After merge')} ${plan.glossary.terms.length}</p>
      <strong>${t('将替换以下旧词条', 'Entries to replace')} · ${plan.replaced.length}</strong>
      <div class="offline-list">${plan.replaced.map(termLine).join('')}</div>
      <details><summary>${t('预览合并结果', 'Preview merged dictionary')}</summary>
      <div class="offline-list">${plan.glossary.terms.map(termLine).join('')}</div></details>`,
      t('确认合并', 'Merge'), () => save(plan.glossary.terms, plan.revision))
  })
  draw()
}

async function buildPack() {
  const selection = new Map()
  let offset = 0
  modal(t('制作离线配方包', 'Build an offline pack'),
    `<label>${t('包名', 'Pack name')}<input name="name" required maxlength="200"></label>
    <div class="pack-meta"><label>${t('固定标识', 'Stable ID')}<input name="pack_id" value="my_${Date.now()}" required pattern="[a-z][a-z0-9_]{0,63}"></label>
    <label>${t('版本', 'Version')}<input name="version" required type="number" min="1" max="2147483647" value="1"></label></div>
    <small>${t('升级请保持标识不变，并提高版本号。', 'For updates, keep the ID and increase the version.')}</small>
    <div class="spread"><input id="packQuery" type="search" maxlength="200" placeholder="${t('查找配方', 'Find recipes')}"><button type="button" id="packFind">${t('查找','Find')}</button></div>
    <div id="packRows" class="offline-list"></div>
    <div class="spread"><small id="selectedCount"></small><div class="actions"><button type="button" id="prevRecipes">←</button><button type="button" id="nextRecipes">→</button></div></div>
    <small>${t('包含当前公开配方和公开备注。排除个人记录、照片、来源、原文对照和关联配方链接。仅支持内置参数和配方内自定义字段。', 'Includes current public recipes and notes. Excludes private records, photos, sources, comparison history and recipe links. Use built-in or recipe-local fields.')}</small>`,
    t('导出 JSON', 'Export JSON'), async (f) => {
      if (!selection.size) throw Error(t('请先选择配方', 'Select recipes first'))
      const pack = await api('/packs/build','POST',{...f, version: Number(f.version), items: [...selection.values()]})
      download(pack.pack_id + '-v' + pack.version, pack)
    })
  $('#modal form').classList.add('pack-builder')
  const count = () => $('#selectedCount').textContent = t('已选 ', 'Selected ') + selection.size + ' / 100'
  async function list(at) {
    const query = encodeURIComponent($('#packQuery').value)
    const page = await api(`/recipes?limit=12&offset=${at}&q=${query}`)
    if (!$('#packRows')) return
    offset = at
    $('#prevRecipes').disabled = !at
    $('#nextRecipes').disabled = at + page.items.length >= page.total
    $('#packRows').innerHTML = page.items.map(({recipe_id, version, name}) =>
      `<label class="row"><input type="checkbox" data-id="${recipe_id}" data-version="${version}" ${selection.has(recipe_id) ? 'checked' : ''}>${esc(name)} · v${version}</label>`
    ).join('') || t('没有可选配方', 'No matching recipes')
    count()
  }
  on('#packRows', (e) => {
    const box = e.target
    const id = Number(box.dataset.id)
    if (box.checked && selection.size >= 100) box.checked = false
    if (box.checked) selection.set(id, {recipe_id: id, version: Number(box.dataset.version)})
    else selection.delete(id)
    count()
  }, 'change')
  on('#prevRecipes', () => list(offset - 12))
  on('#nextRecipes', () => list(offset + 12))
  on('#packFind', () => list(0))
  on('#packQuery', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); return list(0) }
  }, 'keydown')
  await list(0)
}
async function packs() {
  const {items} = await api('/packs')
  const enabled = items.filter(p => p.enabled)
  const total = enabled.reduce((sum,p) => sum + p.count, 0)
  $('#packs').innerHTML = `<div class="spread"><h2>${t('离线配方包', 'Offline packs')}</h2>
   <small>${t('已启用', 'Active')} ${enabled.length} · ${total} ${t('份配方','recipes')}</small></div>
   <p class="muted">${t('安装后即可离线检索。选中喜欢的配方再收录，升级或卸载不会改变配方库。', 'Search installed packs without internet. Save the recipes you want. Updates and removals leave your library intact.')}</p>
   <div class="actions">${choose('importPack', t('导入配方包', 'Import pack'))}
   <button id="buildPack">${icon('plus')}${t('制作配方包', 'Build pack')}</button></div>
   <div class="stack tight" id="packCards">${items.map(p => `<article class="offline-item stack tight">
     <div><b>${esc(p.name)}</b> · v${p.version} · ${p.count} ${t('份', 'recipes')}
     ${p.enabled ? '' : t(' · 已停用', ' · Disabled')}</div>
     <small>${esc(p.titles.slice(0,3).join(' · '))}</small>
     <div class="actions">
     ${p.enabled ? `<a class="btn soft" href="/search?pack=${p.pack_id}">${t('检索', 'Search')}</a>` : ''}
     <button class="quiet" data-toggle="${p.pack_id}">${p.enabled ? t('停用', 'Disable') : t('启用', 'Enable')}</button>
     <button class="quiet" data-export="${p.pack_id}">${t('导出', 'Export')}</button>
     <button class="quiet" data-uninstall="${p.pack_id}">${t('卸载', 'Remove')}</button></div></article>`).join('')}</div>
   <div class="stack tight"><strong>${t('试用示例包', 'Sample packs')}</strong>
   <div class="wrap">${Object.entries(samples).map(([id,label]) =>
    `<button class="chip" data-sample="${id}" ${items.some(p => p.pack_id === 'ri_' + id) ? 'disabled' : ''}>${label}</button>`).join('')}</div>
    <small>${t('每个示例含 4 份中文公制配方。每包最多 100 份、512 KiB，共 20 包、500 份。', 'Four metric recipes per sample. Up to 100 recipes and 512 KiB per pack, 20 packs and 500 recipes total.')}</small></div>`
  async function preview(pack) {
    const plan = await api('/packs/preview', 'POST', pack)
    const upgrade = Boolean(plan.previous_version)
    modal(upgrade ? t('升级配方包', 'Upgrade pack') : t('安装配方包', 'Install pack'),
      `<div><h3>${esc(plan.name)}</h3><small>${plan.pack_id} · ${upgrade ? 'v' + plan.previous_version + ' → ' : ''}v${plan.version}</small></div>
      <p>${esc(plan.description)}</p><strong>${plan.titles.length} ${t('份配方', 'recipes')}</strong>
      <ol class="offline-list">${plan.titles.map(name => `<li>${esc(name)}</li>`).join('')}</ol>
      <small>${upgrade ? t('同标识的旧包将被替换，启用状态保留，已收录的内容不变。', 'Replaces the pack with this ID and keeps its enabled status. Saved recipes stay unchanged.')
        : t('仅添加到本地检索来源。', 'Adds a local search source only.')}</small>`,
      upgrade ? t('确认升级', 'Upgrade') : t('安装并启用','Install & enable'), async () => {
        await api('/packs', 'POST', {pack, expected_revision: plan.expected_revision})
        await packs()
        toast(t('配方包已保存', 'Pack saved'))
      })
  }
  $('#importPack').classList.add('primary')
  upload('importPack', 512, preview)
  on('#buildPack', buildPack)
  for (const b of all('[data-sample]')) on(`[data-sample="${b.dataset.sample}"]`, async () => {
    const res = await fetch(`/assets/packs/${b.dataset.sample}.json`)
    if (!res.ok) throw Error(t('示例加载失败', 'Sample unavailable'))
    await preview(await res.json())
  })
  for (const p of items) {
    const path = '/packs/' + p.pack_id
    const revision = {expected_revision: p.revision}
    on(`[data-toggle="${p.pack_id}"]`, async () => {
      await api(path,'PUT',{...revision, enabled: !p.enabled})
      await packs()
    })
    on(`[data-export="${p.pack_id}"]`, async () => download(p.pack_id + '-v' + p.version, await api(path)))
    on(`[data-uninstall="${p.pack_id}"]`, () => modal(t('卸载配方包？', 'Remove pack?'),
      `<p>${esc(p.name)} · v${p.version}</p><p>${t('已收录的配方和历史版本会保留。需要留存原包时，请先导出。', 'Your recipes and history will remain. Export first if you need a copy.')}</p>`,
      t('卸载','Remove'), async () => {
        await api(path,'DELETE',revision)
        await packs()
      }, true))
  }
}

export async function offlineSettings() {
  await Promise.all([dictionary(), packs()])
  if (['#packs', '#glossary'].includes(location.hash)) $(location.hash).scrollIntoView()
}
