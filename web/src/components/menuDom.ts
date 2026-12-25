// What the row's menu asks of the page itself, kept apart from the menu so each can be read alone.

/** The acts in a menu's list that can be chosen now, in the order drawn. */
export function actsOf(list: HTMLElement | null): HTMLElement[] {
  return [...(list?.querySelectorAll<HTMLElement>('[role="menuitem"]:not(:disabled)') ?? [])]
}

/** Should the list open upward? Yes when it would run past the bottom of the window and there is room above. */
export function opensUp(button: HTMLElement | null, list: HTMLElement | null): boolean {
  if (!button || !list) return false
  const at = button.getBoundingClientRect()
  const height = list.offsetHeight
  return at.bottom + height + 8 > window.innerHeight && at.top - height - 8 > 0
}

/** Did this press land inside the menu? */
export function isInside(root: HTMLElement | null, target: EventTarget | null): boolean {
  return !!root && target instanceof Node && root.contains(target)
}

/** Which of the acts holds the keyboard, or -1. */
export function heldAct(acts: HTMLElement[]): number {
  return acts.indexOf(document.activeElement as HTMLElement)
}
