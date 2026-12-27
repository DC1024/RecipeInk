export const $ = (s, root = document) => root.querySelector(s)
export const all = (s, root = document) => [...root.querySelectorAll(s)]
export const main = $('#main')
export const state = { admin: false, slots: new Map(), tags: new Map(), rules: [] }
export const lang = () =>
  localStorage.getItem('ri-language') || (navigator.language.startsWith('zh') ? 'zh' : 'en')
export const t = (zh, en) => (lang() === 'zh' ? zh : en)
export const esc = (v) =>
  String(v ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  )
export const filled = (v) => v !== undefined && v !== null && String(v).trim() !== ''
export const date = (v) =>
  new Date(v).toLocaleString(lang() === 'zh' ? 'zh-CN' : 'en-GB', {
    dateStyle: 'medium',
    timeStyle: 'short',
  })
export const title = (doc) => esc(t(doc.name, doc.name_en?.trim() || doc.name))
export const label = (key) => esc(state.tags.get(key)?.[lang()] || key)
export const slotLabel = (key) => esc(state.slots.get(key)?.[lang()] || key)
export const opt = (value, text, current) =>
  `<option value="${esc(value)}" ${current === value ? 'selected' : ''}>${esc(text)}</option>`
export const units = (u) => (u === 'count' ? t('次', 'count') : esc(u))
export const category = (key) =>
  `<span class="category ${esc(key || '')}">${key ? label(key) : t('未分类', 'Unsorted')}</span>`
export const cats = ['cocktail', 'coffee', 'tea', 'other']
const paths = {
  book: 'M12 6Q8 2 2 5v15q6-3 10 0 4-3 10 0V5q-6-3-10 1v14',
  heart: 'M12 21S2 15 2 8a5 5 0 0 1 10-1A5 5 0 0 1 22 8c0 7-10 13-10 13Z',
  settings:
    'M4 7h6m4 0h6M4 17h10m4 0h2M14 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0M18 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  search: 'M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0m-2 6 6 6',
  plus: 'M5 12h14M12 5v14',
  x: 'M6 6l12 12M18 6 6 18',
  back: 'M20 12H4m7-7-7 7 7 7',
  next: 'M4 12h16m-7-7 7 7-7 7',
  up: 'm6 15 6-6 6 6',
  down: 'm6 9 6 6 6-6',
  export: 'M12 3v13m-5-5 5 5 5-5M4 16v5h16v-5',
  import: 'M12 16V3M7 8l5-5 5 5M4 16v5h16v-5',
  globe: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2q-9 10 0 20 9-10 0-20',
  list: 'M9 6h12M9 12h12M9 18h12M3 6h1m-1 6h1m-1 6h1',
  cup: 'M3 7h14v7a7 7 0 0 1-14 0ZM17 9h1a4 4 0 0 1 0 8h-2M6 3h8',
  edit: 'm15 5 4 4M4 20l5-1L21 7l-4-4L5 15Z',
  history: 'M3 12a9 9 0 1 0 3-7L3 8m0-5v5h5M12 7v6l3 2',
  copy: 'M8 8h12v13H8ZM15 8V3H3v13h5',
  check: 'M3 12l6 6L21 6',
  user: 'M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0M4 21a8 7 0 1 1 16 0Z',
}
export const icon = (name) =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[name]}"/></svg>`
const errors = {
  offline_stale: t('内容已在另一处更改，请刷新页面后重试。', 'Data changed. Reload this page and retry.'),
  pack_version: t('已有同名标识的相同或更高版本。如需升级，请提高版本号。', 'This pack ID already has the same or a newer version.'),
  pack_recipe: t('请检查配方是否重复、缺少内容，或使用了不支持的全局参数、标签或数值。', 'Check for duplicate or empty recipes, unsupported global fields, tags or values.'),
  pack_capacity: t('最多安装 20 个包、共 500 份配方。请先卸载不需要的包。', 'Limit of 20 packs and 500 recipes. Remove unused packs first.'),
  dictionary_full: t('词典最多可保存 500 条。', 'The dictionary holds up to 500 entries.'),
  cleanup_expired: t('清理预览已失效，请重新检查。', 'Review expired. Check the files again.'),
  cleanup_unavailable: t('无法安全核对暂存文件，请检查文件系统和权限。', 'Cannot verify files safely. Check filesystem permissions.'),
  restore_busy: t('正在执行恢复或清理，请稍后重试。', 'A restore or cleanup is in progress. Try again shortly.'),
  restore_expired: t('预览已过期，请重新选择备份。', 'Preview expired. Select the backup again.'),
  restore_changed: t(
    '预览后数据发生变化。请重新选择备份并核对。',
    'The library changed. Select the backup and review again.',
  ),
  restore_failed: t(
    '恢复失败，已保留原库。请检查磁盘空间。',
    'Restore failed. Original data retained. Check disk space.',
  ),
  backup_size: t('当前数据库超过备份上限。', 'Current database exceeds the backup size limit.'),
  unsupported_target: t('目标缺少可用的更新方式。', 'No usable delivery method for this target.'),
  unreachable: t('无法到达全部页，请在手机上选一页。', 'Select one reachable page.'),

  probe_limit: t(
    '获取模型和测试连接每分钟合计最多 10 次。',
    'Limit of ten model lists or tests per minute.',
  ),
  local_search_limit: t('内置检索每分钟最多 60 次。', 'Up to 60 built-in searches per minute.'),
  search_limit: t(
    '请求过于频繁，请稍后再试。检索每分钟最多 5 次。',
    'Slow down. Limit of five searches per minute.',
  ),
  model_missing: t('请先在设置里保存地址和模型名。', 'Save a URL and model name first.'),
  invalid_endpoint: t(
    '请检查基础地址，去除账号、查询参数和占位符。',
    'Check the URL and remove credentials, queries and placeholders.',
  ),
  invalid_key: t('密钥格式不正确，请重新填写。', 'Check your API key.'),
  key_unavailable: t(
    '无法解密模型密钥，请恢复保护文件或重新填写。',
    'Model key unavailable. Restore your key file or replace the key.',
  ),
  public_timeout: t('公开源超时，请重试或手填。', 'Public provider timed out. Retry or enter manually.'),
  public_unavailable: t(
    '公开源暂时不可用，请重试或手填。',
    'Public provider unavailable. Retry or enter manually.',
  ),
  public_limit: t('公开源暂时限制请求，请稍后再试。', 'Public provider rate limit. Retry later.'),
  remote_timeout: t(
    '模型请求超时，请稍后重试或调整超时时间。',
    'Model timed out. Retry or adjust timeout.',
  ),
  remote_auth: t(
    '模型服务拒绝凭证，请核对密钥和权限。',
    'Model credentials rejected. Check key and permissions.',
  ),
  remote_limit: t(
    '模型服务限制请求，请检查额度或稍后再试。',
    'Model rate limit. Check quota or retry later.',
  ),
  remote_unavailable: t(
    '无法连接模型，请检查地址和网络。',
    'Cannot connect. Check model address and network.',
  ),
  remote_request: t(
    '模型服务拒绝请求，请核对地址、模型名及接口能力。',
    'Request rejected. Check address, model and supported features.',
  ),
  remote_format: t(
    '返回格式不符合要求。可重试或改为手填。',
    'Invalid response format. Retry or use manual entry.',
  ),
  remote_size: t(
    '返回内容过大或被截断，请缩小范围或调整输出上限。',
    'Output was too large or truncated. Narrow your query or adjust the limit.',
  ),
  candidate_expired: t(
    '候选已过期或会话已变更，请重新检索。',
    'Draft expired or session changed. Search again.',
  ),
  capture_conflict: t('该候选已经收录，请到配方库查看。', 'Already captured. Check the library.'),
  capture_removed: t('收录过的配方已删除，请重新检索。', 'Recipe removed. Search again.'),
  preview_expired: t('预览已过期，请重新预览。', 'Preview expired. Preview again.'),
  preview_stale: t(
    '配方、目标或展示已变化，请重新选择并预览。',
    'Recipe, target or display changed. Review again.',
  ),
  invalid_page: t('页码已变化，请重新选页。', 'Choose an available page.'),
  invalid_interval: t('轮播间隔为 2 至 86400 秒。', 'Use 2 to 86400 seconds.'),
  component_cycle: t(
    '组件互相引用，请先修正或关闭展开。',
    'Circular references. Fix or disable expansion.',
  ),
  not_enough_recipes: t('符合条件的配方不足。', 'Too few matching recipes.'),
  plan_too_large: t('内容过多，请减少饮品、页数或尺寸。', 'Reduce drinks, pages or size.'),
  invalid: t('请检查输入内容', 'Check the highlighted fields'),
  origin: t('请从同一站点操作', 'Use the same site for this request'),
  login_required: t('登录已过期，请在新窗口登录后重试。', 'Sign in again in a new tab, then retry.'),
  invalid_credentials: t('密码不正确', 'Incorrect password'),
  weak_password: t('密码需为 8 到 256 个字符', 'Use 8–256 characters'),
  setup_token: t('初始化口令不正确', 'Incorrect setup token'),
  configured: t('已完成初始化，请登录', 'Already initialized. Please sign in.'),
  rate_limit: t('尝试过于频繁，请一分钟后再试', 'Too many attempts. Wait a minute.'),
  version_conflict: t('版本已变化，保留了当前输入。', 'Version changed. Your draft is intact.'),
  stale_preview: t(
    '操作范围已变化或预览已过期，请重新确认。',
    'Preview expired or changed. Review again.',
  ),
  referenced: t('仍有组合或展示在使用此配方。', 'A collection or display still uses this recipe.'),
  too_large: t('配方或文件过大', 'Recipe or file is too large'),
  slot_conflict: t('已有同名参数定义', 'Parameter key already in use'),
  unknown_slot: t('参数缺少定义', 'Missing parameter definition'),
  not_found: t('没有找到此条目', 'Entry not found'),
  database: t('数据库暂时不可用，请稍后重试', 'Database unavailable. Retry shortly.'),
  unused_slot: t('分享包包含未使用的定义', 'Share package has unused definitions'),
}
export async function api(url, method = 'GET', data, headers = {}) {
  const options = { method, headers: { 'X-RecipeInk': '1', ...headers } }
  if (data !== undefined) {
    options.body = JSON.stringify(data)
    options.headers['Content-Type'] = 'application/json'
  }
  const res = await fetch('/api' + url, options)
  if (res.status === 204) return
  const body = await res.json()
  if (!res.ok) {
    const message =
      (errors[body.code] || t('操作失败，请重试', 'Request failed. Please retry.')) +
      (body.path ? ' · ' + body.path : '')
    throw Object.assign(new Error(message), { code: body.code, status: res.status })
  }
  return body
}
export async function dictionary() {
  const tags = await api('/tags')
  state.tags = new Map(tags.tags.map((tag) => [tag.key, tag]))
  state.rules = tags.rules
  const slots = []
  do {
    const part = await api('/slots?limit=100&offset=' + slots.length)
    slots.push(...part.items)
    if (slots.length >= part.total || !part.items.length) break
  } while (true)
  state.slots = new Map(slots.map((s) => [s.key, s]))
}
let timer
export function toast(message) {
  clearTimeout(timer)
  $('#notice').textContent = message
  timer = setTimeout(() => ($('#notice').textContent = ''), 4000)
}
export function on(selector, fn, event = 'click') {
  const el = $(selector)
  if (el)
    el.addEventListener(event, async (e) => {
      try {
        await fn(e)
      } catch (error) {
        toast(error.message)
      }
    })
}
export function modal(heading, html, submit, callback, danger = false) {
  const d = $('#modal')
  d.innerHTML = `<form class="stack"><div class="spread"><h2>${heading}</h2><button aria-label="${t('关闭', 'Close')}" class="square quiet" type="button" data-close>${icon('x')}</button></div>
 ${html}<div class="error" role="alert"></div><div class="actions"><button type="button" data-close>${t('取消', 'Cancel')}</button>
 <button class="primary ${danger ? 'danger' : ''}" type="submit">${submit}</button></div></form>`
  all('[data-close]', d).forEach((b) => (b.onclick = () => d.close()))
  $('form', d).onsubmit = async (e) => {
    e.preventDefault()
    const b = $('[type=submit]', d)
    b.disabled = true
    try {
      await callback(Object.fromEntries(new FormData(e.target)))
      d.close()
    } catch (err) {
      $('.error', d).textContent = err.message
      b.disabled = false
    }
  }
  d.showModal()
}
export function pageButtons(page, limit) {
  if (page.total <= limit) return ''
  return `<div class="row center"><button id="prev" ${page.offset === 0 ? 'disabled' : ''}>${icon('back')}${t('上一页', 'Previous')}</button>
 <small>${1 + Math.floor(page.offset / limit)} / ${Math.ceil(page.total / limit)}</small>
 <button id="next" ${page.offset + limit >= page.total ? 'disabled' : ''}>${t('下一页', 'Next')}${icon('next')}</button></div>`
}
export async function cleanup(rid, keep, permanent, done) {
  const scope = {
    scope: rid ? 'one' : 'all',
    recipe_id: rid || null,
    keep,
    purpose: permanent ? 'change_limit' : 'once',
  }
  const plan = await api('/history/preview', 'POST', scope)
  modal(
    t('核对历史清理范围', 'Review history removal'),
    `<p>${t(
      `将影响 ${plan.recipes_affected} 份配方，永久删除 ${plan.versions_removed} 个旧版本。每份保留最近 ${keep} 版，含当前版。`,
      `${plan.recipes_affected} recipes affected. Permanently remove ${plan.versions_removed} older versions and keep the latest ${keep}, including the current one.`,
    )}</p>
 <div class="warn">${permanent ? t('同时更改以后的保留上限。', 'This also changes your future retention limit.') : t('这次清理不改变以后的保留上限。', 'Your future retention limit stays the same.')}</div>`,
    t('确认清理', 'Confirm removal'),
    async () => {
      if (permanent) await api('/settings/history', 'PUT', { keep, preview_id: plan.preview_id })
      else await api('/history/cleanup', 'POST', { ...scope, preview_id: plan.preview_id })
      await done()
    },
    true,
  )
}

export const providerNames = {
  auto: t('自动 · 中文公制优先', 'Auto · Chinese & metric first'),
  pack: t('离线配方包', 'Offline packs'),
  house: t('RecipeInk · 内置配方', 'RecipeInk · built-in'),
  howtodrink: 'HowToDrink',
  howtocook: 'HowToCook',
  twobrew: '2brew',
  cocktaildb: 'TheCocktailDB',
  model: t('已配置的模型', 'Configured model'),
}
export function sourceLabel(source) {
  if (source?.origin === 'pack')
    return [providerNames.pack, esc(source.pack_name), source.pack_version && 'v' + source.pack_version].filter(Boolean).join(' · ')
  if (source?.origin === 'builtin') return providerNames.house
  if (source?.origin === 'import') return t('导入', 'Imported')
  if (!source || source.origin === 'manual') return t('手动录入', 'Manual')
  const parts = [
    source.origin === 'public_api'
      ? t('公开源 · ', 'Public source · ') + (providerNames[source.provider] || 'TheCocktailDB')
      : source.mode === 'web'
        ? t('模型联网检索', 'Model web lookup')
        : t('模型知识', 'Model knowledge'),
  ]
  if (source.model) parts.push(esc(source.model))
  if (source.queried_at) parts.push(esc(date(source.queried_at)))
  if (/^https?:\/\//i.test(source.url || ''))
    parts.push(
      `<a class="origin-link" rel="noopener noreferrer" target="_blank" href="${esc(source.url)}">${t('查看链接 ↗', 'Open link ↗')}</a>`,
    )
  return parts.join(' · ')
}
