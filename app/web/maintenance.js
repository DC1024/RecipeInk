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
  <div class="spread"><strong>${t('恢复暂存', 'Restore scratch space')}</strong><button id="reviewCleanup" class="quiet">${t('检查暂存文件', 'Review files')}</button></div>
  <small>${t('中断恢复可能留下临时副本。仅检查已过期且未使用的副本，安全备份始终保留。', 'An interrupted restore may leave copies. Only expired, inactive files are eligible. Safety backups are always kept.')}</small>
  <div role="status" id="cleanupStatus"></div>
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
  const cleanupStatus = $('#cleanupStatus')
  const size = (bytes) => (bytes >= 1048576 ? (bytes / 1048576).toFixed(2) + ' MiB' : bytes + ' B')
  on('#reviewCleanup', () =>
    busy(async () => {
      status.textContent = ''
      cleanupStatus.className = 'hint'
      cleanupStatus.textContent = t('正在核对暂存文件…', 'Checking files…')
      let plan
      try {
        plan = await api('/restore/cleanup/preview', 'POST')
      } finally {
        cleanupStatus.textContent = ''
      }
      const kept = t(
        `跳过 ${plan.skipped} 项，保留 ${plan.backups} 份安全备份。`,
        `Skipped ${plan.skipped}. Keeping ${plan.backups} safety backups.`,
      )
      const detail = t('正在使用、未过期或无法确认归属的文件将跳过。', 'Active, recent or unverified files are skipped.')
      if (!plan.tasks) {
        cleanupStatus.textContent = t('没有可清理的副本。', 'No eligible copies. ') + kept + ' ' + detail
        return
      }
      modal(
        t('确认清理恢复暂存', 'Review restore files'),
        `<p id="cleanupCounts">${t(
          `将移除 ${plan.tasks} 份过期副本，合计 ${size(plan.bytes)}。`,
          `Remove ${plan.tasks} expired copies (${size(plan.bytes)}). `,
        )}${kept}</p><p>${detail}</p>
         <p class="warn">${t('删除无法撤销。请确认已有所需的原始 ZIP。当前配方库和安全备份不受影响。', 'This cannot be undone. Make sure you have the original ZIP. The library and safety backups stay intact.')}</p>
         <label class="row"><input required type="checkbox" name="approved">${t('我已核对清理范围', 'I reviewed these files')}</label>`,
        t('删除过期副本', 'Delete expired copies'),
        async (form) => {
          cleanupStatus.textContent = t('正在复核并清理…', 'Rechecking and cleaning…')
          let result
          try {
            result = await api('/restore/cleanup', 'POST', {
              preview_id: plan.preview_id,
              confirm_delete: form.approved === 'on',
            })
          } catch (error) {
            cleanupStatus.className = 'error'
            cleanupStatus.textContent = t('无法确认结果，请重新检查。', 'Result unavailable. Check again.')
            throw error
          }
          cleanupStatus.className = result.errors || result.skipped ? 'warn' : 'hint'
          cleanupStatus.textContent = t(
            `已删除 ${result.removed} 份副本（${size(result.bytes)}），另跳过 ${result.skipped} 项，清理异常 ${result.errors} 项。安全备份已保留。`,
            `Removed ${result.removed} copies (${size(result.bytes)}). Skipped ${result.skipped}. Cleanup errors ${result.errors}. Safety backups kept.`,
          )
        },
        true,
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
