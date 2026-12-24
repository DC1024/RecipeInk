'use strict'

const menu = document.querySelector('.menu')
const nav = document.querySelector('#nav')
function toggleMenu(open) {
  nav.classList.toggle('open', open)
  menu.setAttribute('aria-expanded', String(open))
  menu.setAttribute('aria-label', open ? '收起导航' : '展开导航')
}
menu.addEventListener('click', () => toggleMenu(!nav.classList.contains('open')))
document.addEventListener('click', event => {
  if (!menu.contains(event.target)) toggleMenu(false)
})
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && nav.classList.contains('open')) {
    toggleMenu(false)
    menu.focus()
  }
})

const steps = document.querySelectorAll('.steps a')
const shot = document.querySelector('#shot')
const openShot = document.querySelector('#open-shot')
const caption = document.querySelector('figcaption')
const dialog = document.querySelector('dialog')
for (const step of steps) {
  step.addEventListener('click', event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    for (const other of steps) other.removeAttribute('aria-current')
    step.setAttribute('aria-current', 'true')
    const title = step.dataset.name
    shot.alt = title + '界面截图'
    shot.src = openShot.href = step.getAttribute('href')
    openShot.setAttribute('aria-label', '放大查看' + shot.alt)
    caption.textContent = title
  })
}
openShot.addEventListener('click', event => {
  if (!dialog.showModal || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  const original = dialog.querySelector('img')
  original.src = shot.src
  original.alt = shot.alt
  dialog.showModal()
  dialog.scrollTop = 0
})
dialog.querySelector('.close').addEventListener('click', () => dialog.close())
dialog.addEventListener('click', event => {
  if (event.target === dialog) dialog.close()
})

const copy = document.querySelector('#copy-code')
const code = document.querySelector('#commands')
let timer
copy.addEventListener('click', async () => {
  const label = copy.querySelector('span')
  try {
    await navigator.clipboard.writeText(code.textContent)
    label.textContent = '已复制'
  } catch {
    const range = document.createRange()
    range.selectNodeContents(code)
    const selection = window.getSelection()
    selection.removeAllRanges()
    selection.addRange(range)
    label.textContent = '已选中，请手动复制'
  }
  clearTimeout(timer)
  timer = setTimeout(() => { label.textContent = '复制命令' }, 3000)
})
