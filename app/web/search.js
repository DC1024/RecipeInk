import { controls, options, originals, cautions } from './localize.js'
import { $, all, api, cats, esc, icon, main, on, opt, sourceLabel, state, t, lang, title } from './ui.js'
import { editor, empty } from './editor.js'

const notices = {
  public_timeout: t('公开源超时。', 'Public lookup timed out.'),
  public_unavailable: t('公开源暂时不可用。', 'Public provider unavailable.'),
  public_empty: t('公开源没有匹配的配方。', 'No matching public recipe.'),
  public_limit: t('公开源暂时限制请求。', 'The public provider is rate limiting requests.'),
  web_unverified: t(
    '没有可核对的联网记录，按模型知识标注。',
    'No web evidence was returned. Marked as model knowledge.',
  ),
  model_missing: t(
    '尚未配置可用模型。可前往设置，或直接手填。',
    'No model configured. Open settings or enter a recipe manually.',
  ),
  partial_results: t(
    '部分结果无法校验，仅保留可核对的候选。',
    'Some results failed validation and were excluded.',
  ),
}
function requestId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(18)), (n) =>
    n.toString(16).padStart(2, '0'),
  ).join('')
}
function tags() {
  const list = ['stir', 'shake', 'build', 'steep', 'muddle', 'pour_over', 'espresso', 'blend']
  return list.map((k) => opt(k, state.tags.get(k)?.[lang()] || k)).join('')
}
export async function searchPage() {
  document.title = t('联网检索', 'Find recipes') + ' · RecipeInk'
  let config = (await api('/settings/llm')).config
  let drafts = [],
    active = 0,
    last = '',
    manual = null
  main.innerHTML = `<div class="spread titleline"><h1>${t('联网检索', 'Find recipes')}</h1>
 <a class="btn quiet" href="/settings#model" target="_blank" rel="noopener">${icon('settings')}${t('模型设置', 'Model settings')}</a></div>
 <section class="panel stack tight lookup">
 <form id="lookup" class="stack tight">
 <div class="lookup-row">
 <label>${t('饮品名称', 'Drink name')}<input id="drink" name="query" maxlength="200" required placeholder="${t('例如，教父、冰手冲、桂花乌龙', 'Godfather, iced pour over, oolong…')}"></label>
 <label>${t('品类', 'Category')}<select name="category">${opt('', t('自动识别', 'Auto'))}${cats.map((k) => opt(k, state.tags.get(k)?.[lang()] || k)).join('')}</select></label>
 <label>${t('制作手法', 'Method')}<select name="method">${opt('', t('不限', 'Any'))}${tags()}</select></label>
 <button class="primary" type="submit" id="find">${icon('search')}${t('检索', 'Search')}</button></div>
 ${controls()}
 <details><summary>${t('补充描述', 'Additional details')}</summary>
 <textarea name="description" maxlength="800" aria-label="${t('补充描述', 'Additional details')}" placeholder="${t('例如，用冷萃代替浓缩。只填写本次检索需要的信息。', 'For example, use cold brew instead of espresso.')}" rows="2"></textarea></details>
 <div class="spread"><label class="row"><input type="checkbox" name="allow_web" id="allowWeb" ${!config || config.web_enabled ? 'checked' : ''}>${t('允许联网检索', 'Allow web lookup')}</label>
 <button class="quiet" type="button" id="manual">${icon('edit')}${t('改为手填', 'Enter manually')}</button></div>
 <p class="muted" id="privacy"></p>
 </form>
 <div id="problem" role="alert" class="error"></div>
 <div id="message" class="warn" role="status"></div>
 </section>
 <section id="choices" aria-live="polite"></section>
 <div id="conversion"></div>
 <div id="review"></div>`
  function privacy() {
    const allowed = !config || config.web_enabled
    $('#allowWeb').disabled = !allowed
    if (!allowed) $('#allowWeb').checked = false
    const web = $('#allowWeb').checked
    $('#privacy').textContent =
      (!allowed ? t('设置中已关闭自动联网。', 'Automatic web lookup is off in settings. ') : '') +
      (web
        ? t(
            '鸡尾酒优先按名称查询 TheCocktailDB。',
            'Cocktails are looked up by name on TheCocktailDB first. ',
          )
        : '') +
      (config?.model
        ? (web
            ? t('需要模型时会发送本次检索条件。', 'Only this query is sent when a model is needed.')
            : t(
                '关闭联网仍会将本次输入发送给配置的模型。只在本机操作请选手填。',
                'With web lookup off, your configured model still receives the query. Use manual entry for local-only work.',
              )) +
          ' · ' +
          config.model
        : t(
            '未配置模型，可检索公开鸡尾酒配方或手填。',
            'Without a model you can look up public cocktails or enter a recipe manually.',
          ))
  }
  function banner() {
    return `<div class="panel search-intro"><div class="stack tight">
  <h2>${t('先核对，再收录', 'Review before saving')}</h2>
  <p>${t('最多比较三份配方。原方没写的用量和参数会留空，确认收录后才会加入配方库。', 'Compare up to three recipes. Missing amounts stay blank. Nothing is added until you confirm.')}</p>
  <a class="crumb" href="/">${icon('book')}${t('只查本地配方库', 'Search your local library')}</a></div>
  <img src="/assets/drinks.svg" alt=""></div>`
  }
  function current() {
    return active === -1 ? manual : drafts[active]
  }
  function updateDirty() {
    window.riDirty = [...drafts, manual].some((d) => d?.dirty && !d.saved)
  }
  function tabs() {
    if (!drafts.length && !manual) {
      $('#choices').innerHTML = banner()
      return
    }
    const card = (d, i) => {
      const doc = d.doc
      const caption = d.saved
        ? t('已收录', 'Saved')
        : d.manual
          ? t('手动录入', 'Manual')
          : d.variant_label
      return `<button data-variant="${i}" class="variant" aria-pressed="${i === active}"><span class="spread"><small>${d.manual ? t('手填', 'Manual') : t('候选 ', 'Option ') + (i + 1)}</small>
    <strong>${esc(caption)}</strong></span><b>${title(doc) || t('未命名', 'Untitled')}</b>
    <span class="muted">${doc.ingredients.length} ${t('项原料', 'ingredients')} · ${doc.steps.length} ${t('步', 'steps')}${d.dirty ? t(' · 已编辑', ' · Edited') : ''}</span>
    <span class="short-food">${doc.ingredients
      .slice(0, 4)
      .map((x) => esc(x.name))
      .join(' · ')}</span></button>`
    }
    $('#choices').innerHTML =
      `<div class="spread"><h2>${last ? esc(last) : t('手动录入', 'Manual entry')}</h2>
   <small>${t('每份独立编辑，未收录的内容仅在本页保留。', 'Each draft is independent. Unsaved changes stay on this page.')}</small></div>
   <div class="variants">${drafts.map(card).join('')}${manual ? card(manual, -1) : ''}</div>`
    all('[data-variant]').forEach(
      (b) =>
        (b.onclick = () => {
          active = +b.dataset.variant
          draw()
        }),
    )
  }
  function draw() {
    tabs()
    const d = current()
    const host = $('#review')
    const panel = $('#conversion')
    panel.replaceChildren()
    if (d && !d.saved && !d.manual && (d.original_doc || d.warnings.length)) {
      const action = d.raw ? t('应用本地化', 'Use localized') : t('使用原文', 'Use original')
      panel.innerHTML = `<section class="panel stack tight">
        ${d.original_doc ? `<div class="spread"><strong>${d.raw ? t('原文', 'Original') : t('已应用本地化', 'Localized')}</strong>
        <button class="soft" id="toggleOriginal">${action}</button></div>
        ${originals(d.localized.original_lines)}` : ''}
        ${d.raw ? '' : cautions(d.warnings)}</section>`
      on('#toggleOriginal', () => {
        if (d.dirty && !confirm(t('切换将丢弃这份候选的编辑，继续吗？', 'Discard edits to this draft and switch?'))) return
        d.raw = !d.raw
        d.doc = structuredClone(d.raw ? d.original_doc : d.localized)
        d.recommended = new WeakSet()
        d.dirty = false
        updateDirty()
        draw()
      })
    }
    if (!d) {
      host.replaceChildren()
      return
    }
    if (d.saved) {
      host.innerHTML = `<section class="panel stack"><h2>${title(d.doc)} · V1</h2><p>${t('已加入配方库。已保存的展示保持不变。', 'Added to the library. Saved displays are unchanged.')}</p>
    <div class="actions"><a class="btn primary" id="openCaptured" href="/recipe/${d.saved.recipe_id}">${t('查看配方', 'View recipe')}</a><a class="btn soft" href="/display?recipe=${d.saved.recipe_id}">${t('去制作', 'Make')}</a></div></section>`
      return
    }
    editor(null, {
      host,
      doc: d.doc,
      manual: d.manual,
      source: sourceLabel(d.doc.source),
      recommended: d.recommended,
      changed: () => {
        d.dirty = true
        updateDirty()
      },
      save: async (doc) => {
        panel.inert = true
        $('#choices').inert = true
        $('#lookup').inert = true
        try {
          d.saved = d.manual
            ? await api('/recipes', 'POST', doc)
            : await api('/recipes/capture', 'POST', {
                doc,
                candidate_id: d.candidate_id,
                request_id: d.request,
              })
          d.dirty = false
          updateDirty()
          draw()
          host.scrollIntoView({ block: 'nearest' })
        } finally {
          panel.inert = false
          $('#choices').inert = false
          $('#lookup').inert = false
        }
      },
    })
  }
  function values() {
    const f = Object.fromEntries(new FormData($('#lookup')))
    return {
      query: f.query.trim(),
      description: f.description.trim(),
      method: f.method || null,
      category: f.category || null,
      allow_web: $('#allowWeb').checked,
      localization: options($('#lookup')),
    }
  }
  on('#manual', () => {
    const f = values()
    manual ??= {
      manual: true,
      doc: { ...empty(), name: f.query, category: f.category, tags: f.method ? [f.method] : [] },
      recommended: new WeakSet(),
    }
    active = -1
    draw()
    $('#choices').scrollIntoView()
  })
  on('#allowWeb', privacy, 'change')
  on(
    '#lookup',
    async (e) => {
      e.preventDefault()
      const body = values()
      if (!body.query) return $('#drink').focus()
      const problem = $('#problem'),
        message = $('#message'),
        button = $('#find')
      problem.textContent = ''
      message.textContent = ''
      button.disabled = true
      button.textContent = t('检索中…', 'Searching…')
      $('#lookup').inert = true
      $('#choices').inert = true
      $('#conversion').inert = true
      $('#review').inert = true
      try {
        const { config: latest } = await api('/settings/llm')
        if (JSON.stringify(config) !== JSON.stringify(latest)) {
          const hadWeb = !config || config.web_enabled
          config = latest
          if (!hadWeb && config?.web_enabled) $('#allowWeb').checked = true
          privacy()
          message.textContent = t(
            '模型设置已更新，请核对后再次检索。',
            'Model settings changed. Review them before searching again.',
          )
          return
        }
        const result = await api('/search', 'POST', body)
        const notes = result.warnings.map((w) => notices[w.code]).filter(Boolean)
        if (!result.candidates.length) {
          message.textContent = [
            t('没有找到可收录的配方。', 'No usable recipes found.'),
            ...notes,
            drafts.length ? t('下方保留上次结果。', 'Previous results are kept below.') : '',
          ].join(' ')
          return
        }
        if (
          drafts.some((d) => d.dirty) &&
          !confirm(t('新结果将替换之前编辑的候选。继续吗？', 'Replace the previous edited candidates?'))
        )
          return
        drafts = result.candidates.map((d) => ({
          ...d,
          localized: d.original_doc ? structuredClone(d.doc) : null,
          request: requestId(),
          recommended: new WeakSet(),
        }))
        last = body.query + ' · ' + drafts.length + t(' 份候选', ' results')
        message.textContent = notes.join(' ')
        active = 0
        updateDirty()
        draw()
      } catch (err) {
        problem.textContent =
          err.message +
          (drafts.length ? t(' 下方保留上次结果。', ' Previous results remain below.') : '')
      } finally {
        button.disabled = false
        button.innerHTML = icon('search') + t('检索', 'Search')
        $('#lookup').inert = false
        $('#choices').inert = false
        $('#conversion').inert = false
        $('#review').inert = false
      }
    },
    'submit',
  )
  privacy()
  draw()
}
