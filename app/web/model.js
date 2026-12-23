import { $, api, esc, on, opt, t } from './ui.js'

const endpoints = {
  DeepSeek: 'https://api.deepseek.com',
  [t('通义千问 · 北京', 'Qwen · Beijing')]:
    'https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1',
  Kimi: 'https://api.moonshot.cn/v1',
  Ollama: 'http://localhost:11434/v1',
  'LM Studio': 'http://localhost:1234/v1',
}

export async function modelSettings() {
  const root = $('#model')
  let current = await api('/settings/llm')
  const config = current.config || {
    base_url: '',
    model: '',
    temperature: 0.2,
    timeout_s: 30,
    max_tokens: 2048,
    web_enabled: true,
    web_protocol: 'none',
  }
  root.innerHTML = `<div class="spread"><h2>${t('检索模型', 'Search model')}</h2><a class="crumb" href="/search">${t('去检索', 'Find recipes')} ↗</a></div>
 <p class="muted">${t('可选。使用一个兼容 OpenAI 的端点。未配置时仍可手填和查询公开鸡尾酒配方。', 'Optional. Use one OpenAI-compatible endpoint. Public cocktail lookup and manual entry work without a model.')}</p>
 <form id="modelForm" class="stack tight">
 <label>${t('地址模板', 'Address preset')}<select id="preset">${opt('', t('自定义', 'Custom'))}${Object.keys(
   endpoints,
 )
   .map((k) => opt(k, k))
   .join('')}</select></label>
 <label>Base URL<input required type="url" name="base_url" maxlength="2048" autocomplete="off" placeholder="https://example.org/v1" value="${esc(config.base_url)}"></label>
 <p class="muted" id="addressHint"></p>
 <label>API Key<input type="password" name="api_key" maxlength="4096" autocomplete="new-password" spellcheck="false"></label>
 <label class="row" id="clearRow"><input name="clear_key" type="checkbox">${t('保存时清除原密钥', 'Clear stored key on save')}</label>
 <div class="warn" id="keyHint"></div>
 <label>${t('模型名', 'Model name')}<input name="model" maxlength="200" list="modelNames" value="${esc(config.model || '')}" placeholder="${t('可先保存地址，再获取列表', 'Save the URL first to list models')}"></label>
 <datalist id="modelNames"></datalist>
 <select id="modelPick" aria-label="${t('可用模型', 'Available models')}" hidden></select>
 <details><summary>${t('高级设置', 'Advanced settings')}</summary>
 <div class="stack tight">
 <div class="grid three">
 <label>${t('温度', 'Temperature')}<input required name="temperature" type="number" step="any" min="0" max="2" value="${config.temperature}"></label>
 <label>${t('超时（秒）', 'Timeout (s)')}<input required name="timeout_s" type="number" min="1" max="120" value="${config.timeout_s}"></label>
 <label>${t('输出上限', 'Max tokens')}<input required name="max_tokens" type="number" min="1" max="16384" value="${config.max_tokens}"></label>
 </div>
 <label class="row"><input type="checkbox" name="web_enabled" ${config.web_enabled ? 'checked' : ''}>${t('允许自动联网，包括公开鸡尾酒接口', 'Allow web lookup including the public cocktail provider')}</label>
 <label>${t('已确认的模型联网能力', 'Confirmed model web support')}<select name="web_protocol">
 ${opt('none', t('未知或不支持 · 只用模型知识', 'Unknown or unsupported · knowledge only'), config.web_protocol)}
 ${opt('qwen', t('已确认支持通义联网检索', 'Confirmed Qwen search'), config.web_protocol)}
 ${opt('openai', t('已确认支持 OpenAI 联网检索', 'Confirmed OpenAI search'), config.web_protocol)}</select></label>
 <small>${t('只在核实模型支持后选择协议。没有可核对的检索记录时，结果仍标为模型知识。关闭联网后，远程模型仍可能收到检索输入。', 'Select a protocol only when confirmed by your provider. Without search evidence, results are marked as model knowledge. Remote models still receive your query when web lookup is off.')}</small>
 </div></details>
 <div class="actions"><button class="primary" type="submit">${t('保存设置', 'Save settings')}</button>
 <button type="button" id="modelList">${t('获取模型', 'List models')}</button>
 <button type="button" id="modelTest">${t('测试连接', 'Test connection')}</button></div>
 <small>${t('获取列表和测试使用已保存的设置。测试会发送一条简短请求，可能消耗额度。', 'Listing and testing use the saved settings. The short test request may consume credits.')}</small>
 <div id="modelResult" role="status"></div>
 </form>`
  const form = $('#modelForm'),
    el = form.elements
  const stored = () => current.key_suffix || current.key_unavailable
  const result = (text, error = false) => {
    $('#modelResult').className = text ? (error ? 'error' : 'hint') : ''
    $('#modelResult').textContent = text
  }
  let dirty = false
  function hints() {
    const url = el.base_url.value.trim()
    const changed = !!current.config && url.replace(/\/+$/, '') !== current.config.base_url
    $('#clearRow').hidden = !stored() || changed
    el.api_key.placeholder =
      stored() && !changed && !el.clear_key.checked
        ? (current.key_suffix ? '•••• ' + current.key_suffix + ' · ' : '') +
          t('留空保留原密钥', 'Leave blank to keep key')
        : t('不需要时可留空', 'Optional for local endpoints')
    $('#keyHint').textContent =
      changed && stored()
        ? t(
            '地址已更改。保存后移除旧密钥，新地址需重新填写。',
            'URL changed. Saving removes the old key. Enter a new one for this address.',
          )
        : current.key_unavailable
          ? t(
              '无法解密旧密钥。请恢复保护文件或重新填写密钥。',
              'Stored key unavailable. Restore your key file or replace the key.',
            )
          : ''
    $('#addressHint').textContent = url.includes('{WorkspaceId}')
      ? t(
          '请用百炼工作空间 ID 替换 {WorkspaceId}，并核对地域。',
          'Replace {WorkspaceId} and check the region.',
        )
      : url.startsWith('http:')
        ? t(
            'HTTP 未加密，仅用于可信环境。容器中的 localhost 指容器自身。',
            'HTTP is unencrypted. Use on trusted networks only. Inside Docker, localhost is the container.',
          )
        : t(
            '填写基础地址，省略 /chat/completions。',
            'Enter the base address without /chat/completions.',
          )
    el.web_protocol.disabled = !el.web_enabled.checked
    $('#modelTest').disabled = !current.config?.model || dirty
    $('#modelList').disabled = !current.config || dirty
  }
  function edit() {
    dirty = true
    window.riDirty = true
    hints()
    result('')
  }
  on('#modelForm', edit, 'input')
  on(
    '#modelForm [name=base_url]',
    () => {
      $('#preset').value = ''
      el.api_key.value = ''
      el.clear_key.checked = false
      el.web_protocol.value = 'none'
      $('#modelPick').hidden = true
      $('#modelNames').replaceChildren()
      hints()
    },
    'input',
  )
  on(
    '#preset',
    (e) => {
      if (e.target.value) {
        el.base_url.value = endpoints[e.target.value]
        el.api_key.value = ''
        el.model.value = ''
        el.web_protocol.value = 'none'
        el.clear_key.checked = false
        $('#modelPick').hidden = true
        $('#modelNames').replaceChildren()
      }
      edit()
    },
    'change',
  )
  on(
    '#modelPick',
    (e) => {
      if (e.target.value) el.model.value = e.target.value
      edit()
    },
    'change',
  )
  on(
    '#modelForm',
    async (e) => {
      e.preventDefault()
      const key = el.api_key.value.trim()
      const body = {
        base_url: el.base_url.value.trim(),
        model: el.model.value.trim() || null,
        temperature: +el.temperature.value,
        timeout_s: +el.timeout_s.value,
        max_tokens: +el.max_tokens.value,
        web_enabled: el.web_enabled.checked,
        web_protocol: el.web_protocol.value,
        clear_key: el.clear_key.checked,
      }
      if (key && body.clear_key)
        return result(t('请在替换和清除密钥之间选择一项。', 'Choose replace or clear.'), true)
      if (key) body.api_key = key
      form.inert = true
      try {
        await api('/settings/llm', 'PUT', body)
        el.api_key.value = ''
        el.clear_key.checked = false
        current = await api('/settings/llm')
        el.base_url.value = current.config.base_url
        el.model.value = current.config.model || ''
        dirty = false
        window.riDirty = false
        hints()
        result(t('模型设置已保存。', 'Model settings saved.'))
      } catch (err) {
        result(err.message, true)
      } finally {
        form.inert = false
      }
    },
    'submit',
  )
  async function request(test) {
    form.inert = true
    result(t('正在连接…', 'Connecting…'))
    try {
      if (test) {
        const r = await api('/settings/llm/test', 'POST')
        result(t('连接成功 · ', 'Connected · ') + r.latency_ms + ' ms')
      } else {
        const { names } = await api('/settings/llm/models')
        $('#modelNames').innerHTML = names.map((x) => opt(x, x)).join('')
        $('#modelPick').innerHTML =
          opt('', t('选择模型后保存设置', 'Choose a model and save')) + $('#modelNames').innerHTML
        $('#modelPick').hidden = !names.length
        result(
          names.length
            ? t('已获取可用模型，请选择后保存。', 'Choose a model and save.')
            : t('列表为空，可直接填写模型名。', 'Empty list. Enter the model name manually.'),
        )
      }
    } catch (err) {
      result(err.message, true)
    } finally {
      form.inert = false
    }
  }
  on('#modelTest', () => request(true))
  on('#modelList', () => request(false))
  hints()
  if (location.hash === '#model') root.scrollIntoView()
}
