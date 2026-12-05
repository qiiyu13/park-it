import { onMounted, onUnmounted } from 'vue'

export function useKeyboard(handlers, { isBlocked } = {}) {
  function onKeydown(event) {
    if (event.defaultPrevented || event.isComposing || event.keyCode === 229 || event.repeat || isBlocked?.()) return

    const target = event.target
    const editing = target.matches?.('input, textarea, select') || target.isContentEditable
    const activating = ['Enter', ' '].includes(event.key) && target.closest?.('button, a[href], [role="button"]')
    if (activating || (editing && !/^F\d+$/.test(event.key))) return

    const handler = handlers.find(({ keys }) =>
      (event.ctrlKey || event.metaKey) === keys.includes('ctrl') &&
      event.shiftKey === keys.includes('shift') &&
      event.altKey === keys.includes('alt') &&
      keys.includes(event.key),
    )
    if (!handler) return

    event.preventDefault()
    handler.action()
  }

  onMounted(() => window.addEventListener('keydown', onKeydown))
  onUnmounted(() => window.removeEventListener('keydown', onKeydown))
}
