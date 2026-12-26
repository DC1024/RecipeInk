import { batchLocalize, controls, saveDefaults } from './localize.js'
import { illustration } from './art.js'
import {
  $,
  all,
  api,
  category,
  cats,
  cleanup,
  date,
  dictionary,
  esc,
  icon,
  label,
  lang,
  main,
  modal,
  on,
  opt,
  pageButtons,
  state,
  t,
  title,
  toast,
} from './ui.js'
import { detail, historyPage } from './reader.js'
import { editor } from './editor.js'

const path = location.pathname,
  query = new URLSearchParams(location.search)
const starred = query.get('favorite') === 'true'
function shell(me) {
  document.documentElement.lang = t('zh-CN', 'en')
  const nav = (href, ico, text, active) =>
    `<a href="${href}" class="${active ? 'current' : ''}">${icon(ico)}${text}</a>`
  $('#site').innerHTML =
    `<div class="bar"><a class="brand" href="/"><img src="/assets/mark.svg" alt="">RecipeInk</a>
 ${
   path != '/login' && me.initialized
     ? `<nav>
 ${nav('/', 'book', t('配方库', 'Library'), !['/settings', '/display'].includes(path) && !starred)}
 ${state.admin ? nav('/?favorite=true', 'heart', t('收藏', 'Favorites'), starred) + nav('/display', 'cup', t('制作台', 'Display'), path === '/display') + nav('/settings', 'settings', t('设置', 'Settings'), path === '/settings') : ''}</nav>`
     : ''
 }
 <div class="actions"><button class="quiet" id="language">${icon('globe')}${t('EN', '中文')}</button>
 ${path === '/login' || !me.initialized ? '' : state.admin ? `<button id="logout" class="quiet">${icon('user')}${t('退出', 'Sign out')}</button>` : `<a class="btn soft" href="/login">${t('登录', 'Sign in')}</a>`}</div></div>`
  on('#language', () => {
    if (
      window.riDirty &&
      !confirm(t('语言切换将重新加载页面，放弃未保存的内容？', 'Reload and discard unsaved changes?'))
    )
      return
    window.riDirty = false
    localStorage.setItem('ri-language', t('en', 'zh'))
    location.reload()
  })
  on('#logout', async () => {
    if (
      window.riDirty &&
      !confirm(t('确定放弃未保存的内容并退出？', 'Discard your draft and sign out?'))
    )
      return
    await api('/logout', 'POST')
    window.riDirty = false
    location.assign('/')
  })
}
function login(initialized) {
  document.title = t('管理配方库', 'Manage library') + ' · RecipeInk'
  main.innerHTML = `<section class="auth panel"><div class="hero">
  <div class="eyebrow">RECIPEINK &nbsp; / &nbsp; ${t('配方墨水', 'DRINK JOURNAL')}</div>
  <h1>${t('记下每一杯的<br>恰好风味。', 'A journal for<br>every pour.')}</h1>
  <p class="muted">${t('把原料、用量和步骤，收进自己的饮品配方库。', 'Keep your ingredients, measures and methods together.')}</p>
  <img src="/assets/drinks.svg" alt=""></div>
  <form class="stack" id="access"><div><h2>${initialized ? t('管理员登录', 'Admin sign in') : t('创建管理员', 'Set up your library')}</h2>
  <p class="help">${initialized ? t('登录后可编辑配方、收藏和查看历史。', 'Sign in to edit, save favorites and view history.') : t('首次使用，用本机初始化口令设置密码。', 'Set your password using the local setup token.')}</p></div>
  ${initialized ? '' : `<label>${t('初始化口令', 'Setup token')}<input name="token" required autocomplete="off" spellcheck="false"><small>${t('查看数据目录下的 setup-token 文件，或使用启动时指定的口令。', 'Read setup-token in the data folder, or use your configured token.')}</small></label>`}
  <label>${t('管理员密码', 'Admin password')}<input type="password" required autocomplete="${initialized ? 'current' : 'new'}-password" name="password" minlength="${initialized ? 1 : 8}" maxlength="256" placeholder="${initialized ? t('输入密码', 'Password') : t('至少 8 个字符', 'At least 8 characters')}"></label>
  ${initialized ? '' : `<label>${t('确认密码', 'Confirm password')}<input name="confirm" type="password" autocomplete="new-password" required></label>`}
  <div class="error" role="alert"></div><button class="primary">${initialized ? t('登录', 'Sign in') : t('创建并进入配方库', 'Create and continue')}${icon('next')}</button>
  <a class="btn quiet" href="/?guest=1">${t('以访客身份浏览', 'Browse as guest')}</a></form></section>`
  if (initialized && query.get('restored') === '1') {
    const notice = document.createElement('p')
    notice.className = 'hint'
    notice.textContent = t(
      '配方库已恢复。请用本机原密码登录并重新授权设备。',
      'Library restored. Sign in with your existing password and pair devices again.',
    )
    $('#access').prepend(notice)
  }
  on(
    '#access',
    async (e) => {
      e.preventDefault()
      const { password, confirm, token } = Object.fromEntries(new FormData(e.target))
      if (!initialized && password !== confirm) {
        $('.error').textContent = t('两次密码不一致', 'Passwords do not match')
        return
      }
      const button = $('#access button')
      button.disabled = true
      try {
        await api(
          initialized ? '/login' : '/setup',
          'POST',
          { password },
          initialized ? {} : { 'X-Setup-Token': token.trim() },
        )
        location.replace('/')
      } catch (err) {
        $('.error').textContent = err.message
        button.disabled = false
      }
    },
    'submit',
  )
}
async function importFile(file) {
  if (!file) return
  if (file.size > 1048576) throw Error(t('分享包不能超过 1 MiB', 'Share file exceeds 1 MiB'))
  let data
  try {
    data = JSON.parse(await file.text())
  } catch {
    throw Error(t('无法解析 JSON 文件', 'Invalid JSON file'))
  }
  if (!data?.doc || typeof data.doc.name !== 'string')
    throw Error(t('请选择 RecipeInk 分享包', 'Choose a RecipeInk share file'))
  const name = data.doc.name
  const found = await api('/recipes?q=' + encodeURIComponent(name) + '&limit=100')
  const same = found.items.some((item) => item.name === name)
  modal(
    t('导入配方', 'Import recipe'),
    `<p>${t('作为新配方 V1 保存，现有配方不变。', 'Save a new V1 without changing existing recipes.')}</p>
 ${same ? `<div class="warn">${t('库中已有同名配方，可修改名称另存。', 'This name already exists. You can rename your copy.')}</div>` : ''}
 <label>${t('名称', 'Name')}<input required maxlength="200" name="name" value="${esc(name)}"></label>`,
    t('确认导入', 'Import'),
    async (f) => {
      data.doc.name = f.name
      const ref = await api('/recipes/import', 'POST', data)
      location.assign('/recipe/' + ref.recipe_id)
    },
  )
}
function card(item) {
  return `<a class="panel card" href="/recipe/${item.recipe_id}">
 <div class="spread">${category(item.category)}<small>V${item.version}</small></div>
 <div class="row"><div class="grow stack tight"><h2>${title(item)}</h2>
 <div class="wrap">${item.tags
   .slice(0, 4)
   .map((key) => `<span class="muted">#${label(key)}</span>`)
   .join('')}</div>
 </div>${illustration(item.category)}</div>
 <div class="meta"><span>${icon('cup')}${item.ingredient_count} ${t('项原料', 'ingredients')}</span><span>${icon('list')}${item.step_count} ${t('步', 'steps')}</span>
 <span class="grow"></span>${icon('next')}</div></a>`
}
async function home() {
  const lookup = `<a class="btn soft" href="/search">${icon('search')}${t('配方检索', 'Find recipes')}</a>`
  const create = `<a class="btn primary" href="/new">${icon('plus')}${t('新建配方', 'New recipe')}</a>`
  main.innerHTML = `<div class="spread titleline"><div class="row"><h1>${starred ? t('我的收藏', 'Favorites') : t('配方库', 'Library')}</h1><span id="count" class="count">0</span></div>
 ${state.admin ? `<div class="actions"><input hidden type="file" id="file" accept=".json,application/json"><button id="import">${icon('import')}${t('导入', 'Import')}</button>${lookup}${create}</div>` : ''}</div>
 <div class="filters row"><div class="search">${icon('search')}<input type="search" aria-label="${t('搜索', 'Search')}" id="q" maxlength="200" placeholder="${t('搜索配方名称、原料或步骤…', 'Search recipes, ingredients or steps…')}"></div>
 <select id="tag" aria-label="${t('标签', 'Tag')}">${opt('', t('全部标签', 'All tags'))}${[
   ...state.tags.values(),
 ]
   .filter((x) => !cats.includes(x.key))
   .map((x) => opt(x.key, x[lang()]))
   .join('')}</select>
 <select id="origin" aria-label="${t('来源', 'Source')}">${opt('', t('全部来源', 'All sources'))}${opt('manual', t('手动录入', 'Manual'))}${opt('import', t('导入', 'Imported'))}${opt('builtin', t('内置配方', 'Built-in'))}${opt('pack', t('离线配方包', 'Offline pack'))}${opt('public_api', t('公开源', 'Public source'))}${opt('llm', t('模型检索', 'Model'))}</select></div>
 <div class="tabs">${['', ...cats].map((c) => `<button class="chip" data-cat="${c}">${c ? label(c) : t('全部', 'All')}</button>`).join('')}</div>
 <div id="results" class="stack" aria-live="polite"></div>`
  on('#import', () => $('#file').click())
  on(
    '#file',
    async (e) => {
      const f = e.target.files[0]
      e.target.value = ''
      await importFile(f)
    },
    'change',
  )
  let cat = query.get('category') || '',
    generation = 0,
    timer
  for (const id of ['q', 'tag', 'origin']) $('#' + id).value = query.get(id) || ''
  async function refresh(offset = 0) {
    const request = ++generation
    all('[data-cat]').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.cat === cat)
      btn.setAttribute('aria-pressed', btn.dataset.cat === cat)
    })
    const params = new URLSearchParams()
    if (starred && state.admin) params.set('favorite', 'true')
    for (const [key, val] of Object.entries({
      q: $('#q').value,
      category: cat,
      tag: $('#tag').value,
      origin: $('#origin').value,
      offset,
    }))
      if (val) params.set(key, val)
    const filtered = [...params.keys()].some((k) => k !== 'favorite')
    const page = await api('/recipes?limit=12&' + params)
    if (generation !== request) return
    history.replaceState(null, '', params.size ? '/?' + params : '/')
    $('#count').textContent = page.total
    $('#results').innerHTML = page.items.length
      ? `<div class="cards">${page.items.map(card).join('')}</div>${pageButtons(page, 12)}`
      : `<section class="panel empty"><img src="/assets/drinks.svg" alt="">
    <h2>${filtered ? t('没有匹配的配方', 'No matches') : starred ? t('还没有收藏', 'No favorites yet') : t('配方库还是空的', 'Your library is empty')}</h2>
    <p>${filtered ? t('换个关键词，或清除筛选条件。', 'Try another search or clear the filters.') : starred ? t('打开一份配方，点击收藏。', 'Open a recipe to add a favorite.') : state.admin ? t('从一杯喜欢的饮品开始。只填名称就能保存，其他细节可以慢慢补充。', 'Start with a favorite drink. A name is enough to save your first recipe.') : t('管理员添加配方后，访客就能在这里阅读。', 'Public recipes will appear here once added.')}</p>
    ${filtered || starred ? `<a class="btn" href="/">${t('查看全部配方', 'Show all recipes')}</a>` : state.admin ? `<div class="actions empty-actions">${create}${lookup}</div>` : `<a class="btn" href="/login">${t('管理员登录', 'Admin sign in')}</a>`}</section>`
    if (state.admin && page.items.length) {
      $('#results').insertAdjacentHTML('afterbegin', `<div class="spread"><small>${t('本页', 'This page')} · ${page.items.length}</small>
      <button id="batchLocalize" class="quiet">${icon('globe')}${t('批量本地化', 'Localize page')}</button></div>`)
      on('#batchLocalize', () => batchLocalize(page.items))
    }
    on('#next', () => refresh(offset + 12))
    on('#prev', () => refresh(Math.max(0, offset - 12)))
  }
  on(
    '#q',
    () => {
      clearTimeout(timer)
      timer = setTimeout(() => refresh().catch((err) => toast(err.message)), 180)
    },
    'input',
  )
  for (const id of ['#tag', '#origin']) on(id, () => refresh(), 'change')
  all('[data-cat]').forEach(
    (btn) =>
      (btn.onclick = () => {
        cat = btn.dataset.cat
        refresh().catch((err) => toast(err.message))
      }),
  )
  await refresh(Math.max(0, Number(query.get('offset')) || 0))
}
async function historySettings() {
  const [limit, usage] = await Promise.all([api('/settings/history'), api('/usage')])
  $('#historySettings').innerHTML = `<h2>${t('历史版本', 'History')}</h2>
 <p>${t(`共 ${usage.recipes} 份配方，${usage.old_versions} 个旧版本。数据库 `, `${usage.recipes} recipes · ${usage.old_versions} old versions · `)}${(usage.db_bytes / 1e6).toFixed(2)} MB</p>
 <p>${t('常用组合', 'Collections')} ${usage.collections} · ${t('预览缓存', 'Preview cache')} ${(usage.cache_bytes / 1e6).toFixed(2)} MB</p>
 <form id="limit" class="stack"><label>${t('每份保留最近几版，含当前版', 'Versions to keep per recipe, including current')}
 <input list="limits" type="number" name="keep" value="${limit.keep}" required min="1" max="9007199254740991" step="1"></label>
 <datalist id="limits"><option>1</option><option>3</option><option>5</option><option>10</option></datalist>
 <div class="warn" id="warning"></div>
 <div class="actions"><button class="primary">${t('保存上限', 'Save limit')}</button><button type="button" class="danger" id="purge">${t('全库仅保留最新版', 'Remove all old versions')}</button></div></form>`
  const done = async () => {
    await historySettings()
    toast(t('已保存', 'Saved'))
  }
  const warn = () =>
    ($('#warning').textContent =
      Number($('#limit input').value) === 1
        ? t(
            '只保留当前版，后续编辑无法回退。',
            'Only the current version will remain. Edits cannot be undone.',
          )
        : '')
  warn()
  on('#limit input', warn, 'input')
  on(
    '#limit',
    async (e) => {
      e.preventDefault()
      const keep = Number(e.target.keep.value)
      if (keep < limit.keep) return cleanup(null, keep, true, done)
      await api('/settings/history', 'PUT', { keep })
      await done()
    },
    'submit',
  )
  on('#purge', () => cleanup(null, 1, false, done))
}
async function settings() {
  main.innerHTML = `<h1 class="titleline">${t('设置', 'Settings')}</h1><div class="split"><div class="stack">
 <section class="panel stack" id="historySettings"></section>
 <section class="panel stack" id="localDefaults"><h2>${t('配方本地化', 'Recipe localization')}</h2>
 ${controls()}<small>${t('自动保存在此浏览器，用于下次检索和本地化预览。已保存的配方保持不变。', 'Saved automatically in this browser for searches and previews. Existing recipes stay unchanged.')}</small></section>
 <section class="panel stack" id="glossary"></section>
 <section class="panel stack" id="model"></section>
 <section class="panel stack"><h2>${t('全局参数', 'Parameter dictionary')}</h2><p class="muted">${t('内置与自定义参数可在每份配方的编辑页选用。', 'Built-in and custom parameters are available in every editor.')}</p><div><button id="addSlot">${icon('plus')}${t('新增全局参数', 'New parameter')}</button></div></section>
 </div><div class="stack">
 <section class="panel stack" id="packs"></section>
 <section class="panel stack" id="maintenance"></section>
 <section class="panel stack"><h2>${t('界面语言', 'Interface language')}</h2><select id="locale" aria-label="Language">${[
   ['', t('跟随浏览器', 'Browser default')],
   ['zh', '简体中文'],
   ['en', 'English'],
 ]
   .map(([k, v]) => opt(k, v, localStorage.getItem('ri-language') || ''))
   .join('')}</select></section>
 <form class="panel stack" id="password"><h2>${t('修改密码', 'Change password')}</h2>
 <label>${t('当前密码', 'Current password')}<input required type="password" name="current" autocomplete="current-password"></label>
 <label>${t('新密码', 'New password')}<input required type="password" minlength="8" maxlength="256" name="new" autocomplete="new-password"></label><small>${t('改密后所有设备都需要重新登录。', 'All sessions will end after this change.')}</small>
 <button>${t('修改并退出', 'Change and sign out')}</button></form></div></div>`
  on(
    '#password',
    async (e) => {
      e.preventDefault()
      await api('/settings/password', 'PUT', Object.fromEntries(new FormData(e.target)))
      location.replace('/login')
    },
    'submit',
  )
  on('#localDefaults', (event) => saveDefaults(event.currentTarget), 'change')
  on(
    '#locale',
    (e) => {
      localStorage.setItem('ri-language', e.target.value)
      location.reload()
    },
    'change',
  )
  on('#addSlot', () =>
    modal(
      t('新增全局参数', 'New global parameter'),
      `<label>${t('稳定标识，如 tea_grade', 'Key, e.g. tea_grade')}<input required pattern="[a-z][a-z0-9_]{0,63}" name="key"></label>
 <label>中文<input name="zh" required></label><label>English<input name="en" required></label>
 <label>${t('单位（留空为文本）', 'Unit (blank for text)')}<input name="unit"></label>`,
      t('保存', 'Save'),
      async (f) => {
        await api('/slots', 'POST', {
          ...f,
          unit: f.unit || null,
          group: 'custom',
          kind: f.unit ? 'quantity' : 'text',
          render_style: 'line',
          priority: 3,
          scale_mode: 'manual',
          scope: 'both',
        })
        await dictionary()
        toast(t('参数已添加', 'Parameter added'))
      },
    ),
  )
  await historySettings()
  const { maintenance } = await import('./maintenance.js')
  maintenance(historySettings)
  const { offlineSettings } = await import('./offline.js')
  await offlineSettings()
  try {
    await (await import('./model.js')).modelSettings()
  } catch (error) {
    $('#model').classList.add('error')
    $('#model').textContent = t('模型设置读取失败。', 'Could not load model settings. ') + error.message
  }
}
async function start() {
  const me = await api('/me')
  state.admin = me.role === 'admin'
  shell(me)
  if (path === '/login' || (!me.initialized && !query.has('guest'))) return login(me.initialized)
  if (!state.admin && ((path !== '/' && !/^\/recipe\/\d+$/.test(path)) || starred))
    return location.replace('/login')
  await dictionary()
  if (path === '/') return home()
  if (path === '/settings') return settings()
  if (path === '/search') return (await import('./search.js')).searchPage()
  if (path === '/display') return (await import('./display.js')).display(query)
  if (path === '/new') return editor(null)
  const id = Number(path.split('/')[2])
  if (!Number.isSafeInteger(id) || id <= 0) throw Error(t('配方不存在', 'Recipe not found'))
  const recipe = await api('/recipes/' + id)
  if (path.endsWith('/edit')) return editor(recipe)
  if (path.endsWith('/history')) return historyPage(recipe)
  return detail(recipe)
}
start().catch((err) => {
  main.innerHTML = `<section class="panel stack"><h2>${esc(err.message)}</h2><a href="/">${t('返回配方库', 'Back to library')}</a></section>`
})
