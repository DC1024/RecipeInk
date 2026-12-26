import { $, api, modal, on, t, toast } from './ui.js'

export function maintenance(refreshUsage) {
  const area = $('#maintenance')
  area.innerHTML = `<h2>${t('备份与恢复', 'Backup & restore')}</h2>
  <p class="muted">${t('完整备份包含配方历史、个人记录、词典、离线包、组合、设备设置和保存的展示。请私下保存 ZIP，并另行保管密钥保护文件。', 'Includes history, personal notes, dictionaries, packs, collections, devices and saved displays. Keep the ZIP private and store the key file separately.')}</p>
  <div class="actions"><button class="primary" id="backup">${t('下载完整备份', 'Download backup')}</button>
  <button id="chooseBackup">${t('从备份恢复', 'Restore from ZIP')}</button></div>
  <input type="file" accept=".zip,application/zip" id="restoreFile" hidden>
  <div role="status" id="backupStatus"></div>
  <hr>
  <div class="spread"><strong>${t('预览图片缓存', 'Preview cache')}</strong><button id="clearCache" class="quiet">${t('清理缓存', 'Clear cache')}</button></div>
  <small>${t('清理后需要重新预览。配方、保存的展示和下载文件不受影响。', 'Preview again after clearing. Recipes, saved displays and downloads stay intact.')}</small>`
  const status = $('#backupStatus')
  async function busy(work) {
    area.inert = true
    status.className = 'hint'
    try {
      await work()
    } catch (e) {
      status.className = 'error'
      status.textContent = e.message
    } finally {
      area.inert = false
    }
  }
  on('#backup', () =>
    busy(async () => {
      status.textContent = t('正在生成一致性快照…', 'Creating a snapshot…')
      const res = await fetch('/api/backup', { method: 'POST', headers: { 'X-RecipeInk': '1' } })
      if (!res.ok)
        throw Error(
          t(
            '无法生成备份。请检查登录状态、磁盘空间和数据库大小。',
            'Backup failed. Check your login, storage and database size.',
          ),
        )
      const a = document.createElement('a')
      a.href = URL.createObjectURL(await res.blob())
      a.download = 'RecipeInk-' + new Date().toISOString().slice(0, 10) + '.zip'
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 60000)
      status.textContent = t(
        '备份已生成，请检查浏览器下载记录。',
        'Backup ready. Check browser downloads.',
      )
    }),
  )
  on('#clearCache', () =>
    modal(
      t('清理预览缓存', 'Clear preview cache'),
      `<p>${t('所有编辑窗口的预览将失效，已保存的页面仍可读取。', 'All open previews will expire. Saved pages remain available.')}</p>`,
      t('清理', 'Clear'),
      async () => {
        await api('/cache/clear', 'POST')
        await refreshUsage()
        toast(t('预览缓存已清理', 'Preview cache cleared'))
      },
    ),
  )
  const input = $('#restoreFile')
  on('#chooseBackup', () => input.click())
  on(
    '#restoreFile',
    () =>
      busy(async () => {
        const file = input.files[0]
        if (!file) return
        input.value = ''
        if (file.size > 256 * 1024 * 1024 + 65536)
          throw Error(t('文件超过允许大小。', 'Backup exceeds the size limit.'))
        status.textContent = t(
          '正在检查备份，当前配方库保持不变…',
          'Validating without modifying the library…',
        )
        const res = await fetch('/api/restore/preview', {
          method: 'POST',
          body: file,
          headers: { 'Content-Type': 'application/zip', 'X-RecipeInk': '1' },
        })
        if (!res.ok)
          throw Error(
            res.status === 401
              ? t('请重新登录。', 'Sign in again.')
              : t(
                  '无法验证备份。请检查 ZIP 的完整性、版本和大小。原库未更改。',
                  'Cannot verify backup. Check ZIP integrity, version and size. Your library is unchanged.',
                ),
          )
        const plan = await res.json()
        status.textContent = t(
          '已校验。确认替换前不会修改配方库。',
          'Verified. Your library stays unchanged until confirmation.',
        )
        const labels = {
          recipes: t('配方', 'Recipes'),
          terms: t('自定义词条', 'Custom terms'),
          packs: t('离线配方包', 'Offline packs'),
          versions: t('保留版本', 'Versions'),
          collections: t('常用组合', 'Collections'),
          targets: t('目标', 'Targets'),
          displays: t('已保存展示', 'Saved displays'),
        }
        const clearsOffline =
          (plan.current_terms > 0 && plan.terms === 0) || (plan.current_packs > 0 && plan.packs === 0)
        modal(
          t('核对恢复范围', 'Review replacement'),
          `<table class="restore-counts"><thead><tr><th>${t('内容', 'Data')}</th><th>${t('当前', 'Current')}</th><th>${t('恢复后', 'After')}</th></tr></thead>
      <tbody>${Object.entries(labels)
        .map(([k, v]) => `<tr><td>${v}</td><td>${plan['current_' + k]}</td><td>${plan[k]}</td></tr>`)
        .join('')}</tbody></table>
      ${clearsOffline ? `<p class="warn" id="restoreOfflineWarning">${t('恢复后数量变为 0 的自定义词条或离线配方包将被清空。请先单独导出需要保留的内容。', 'Restoring will clear any custom terms or offline packs whose count drops to zero. Export anything you want to keep first.')}</p>` : ''}
      <p class="warn">${t('将先在数据目录备份当前库，再整体替换。保留本机管理员密码。所有会话、阅读链接和设备授权都将失效。', 'The current library will be backed up before replacement. Your administrator password stays. All sessions, reading links and device grants will expire.')}</p>
      ${plan.warnings.length ? `<p class="warn">${t('本机无法解密备份中的模型密钥，恢复后请重新填写。', 'Re-enter the model key after restoring. This system cannot decrypt it.')}</p>` : ''}
      <small>${t('仅恢复受信来源的备份。模型地址也会替换，请在检索前核对。确认有效至', 'Only restore trusted backups. Review the restored model address before searching. Confirm by')} ${new Date(plan.expires_at).toLocaleTimeString()}</small>
      <label class="row"><input type="checkbox" required name="confirm">${t('我确认用这份备份替换当前配方库', 'Replace the current library with this backup')}</label>`,
          t('确认恢复', 'Restore'),
          async () => {
            await api('/restore', 'POST', { preview_id: plan.preview_id, confirm_replace: true })
            window.riDirty = false
            location.replace('/login?restored=1')
          },
          true,
        )
      }),
    'change',
  )
}
