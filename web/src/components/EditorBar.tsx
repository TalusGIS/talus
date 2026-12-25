import { ChevronLeft } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

/**
 * The bar across the top of an editor: the way back to the list the item is in, the item's title as a
 * field, a mark while something on the page is not saved, and the editor's own buttons at the right,
 * the filled Save last. It is the map's bar (it wears the map bar's own styles), so that every editor
 * in the portal reads one way: what this is and what it is called at the left, Save at the right.
 *
 * Like the map's, it is not part of what scrolls. An editor puts it first inside `div.editor`, with
 * its page after it; the page scrolls under the bar and Save is in view however long the page is.
 *
 * The title is a field with no frame until it is pointed at, as on the map. While it is empty it
 * keeps its frame, so that a new item shows where its name goes.
 */
export default function EditorBar({
  back,
  title,
  onTitle,
  titleLabel,
  placeholder,
  maxLength,
  unsaved,
  tools,
  children,
}: {
  /** The list this item is in: where the link at the left goes, and what it is called. */
  back: { to: string; label: string }
  title: string
  onTitle: (title: string) => void
  /** What the title field is, for a screen reader: "Dashboard title". */
  titleLabel: string
  /** What the empty field says. Defaults to `titleLabel`. */
  placeholder?: string
  maxLength?: number
  /** Something here is not saved: a new item, or a change since the last save. */
  unsaved: boolean
  /** The editor's own tools, after the title: things that change the item, not ways out of it. */
  tools?: ReactNode
  /** The right-hand end: a way to see the item as its readers do, then the filled Save. */
  children?: ReactNode
}) {
  return (
    <div className="map-header editor-bar">
      <Link className="editor-bar__back" to={back.to}>
        <ChevronLeft size={15} aria-hidden="true" />
        {back.label}
      </Link>
      <div className="map-header__divider" aria-hidden="true" />
      <input
        className="map-header__title editor-bar__title"
        value={title}
        placeholder={placeholder ?? titleLabel}
        maxLength={maxLength}
        aria-label={titleLabel}
        onChange={(e) => onTitle(e.target.value)}
      />
      {unsaved && <span className="map-header__chip">Unsaved</span>}
      {tools != null && tools !== false && (
        <>
          <div className="map-header__divider" aria-hidden="true" />
          <div className="map-header__actions">{tools}</div>
        </>
      )}
      <div className="map-header__spacer" />
      <div className="map-header__actions">{children}</div>
    </div>
  )
}

/**
 * Why the editor's Save did not save. An editor draws it straight after the bar, before its page: Save
 * is in the bar, which does not scroll, so that is where the person is looking however far down the
 * page they are working. Said aloud to a screen reader. Nothing is drawn while there is nothing to say.
 */
export function EditorError({ children }: { children: ReactNode }) {
  if (children == null || children === '' || children === false) return null
  return (
    <p className="editor__error" role="alert">
      {children}
    </p>
  )
}
