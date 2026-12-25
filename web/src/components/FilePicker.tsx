import { File as FileIcon } from 'lucide-react'
import { useRef, useState, type ChangeEvent, type ReactNode } from 'react'

import { chosenFile } from './filePickerLabel'

/**
 * The file picker: a box that holds the chosen file (an icon, its name and size) with a button at its
 * right end to choose another. Before anything is chosen the box says so, and says which kinds of file
 * it takes when the caller gives a `hint`. The browser's own control words its button differently in
 * every browser and cannot be styled as one piece, so the real input is kept out of sight and the
 * button opens it.
 *
 * `onChange` receives the input's own change event, so a caller that read `e.target.files` from a
 * bare `<input type="file">` passes the same handler. The name is read before the handler runs: a
 * handler may empty the input (so that choosing the same file again is noticed) without the name in
 * the box going blank.
 *
 * The box remembers the last choice by itself. A caller that keeps the file, and may draw this
 * picker afresh while it still holds one (a wizard step returned to), passes it as `file`; the box
 * then shows that, and `null` shows an empty box.
 */
export default function FilePicker({
  accept,
  multiple = false,
  disabled = false,
  onChange,
  label = 'Choose file',
  hint,
  ariaLabel,
  file,
}: {
  accept?: string
  multiple?: boolean
  disabled?: boolean
  onChange: (e: ChangeEvent<HTMLInputElement>) => void
  /** The button's words while nothing is chosen. Afterwards it reads "Choose another". */
  label?: string
  /** The kinds of file this takes, shown in the box until one is chosen. */
  hint?: ReactNode
  /** What the file is, for a screen reader, when no visible label names it. */
  ariaLabel?: string
  /** The file the caller holds, when the caller is the one keeping it. */
  file?: { name: string; size: number } | null
}) {
  const input = useRef<HTMLInputElement>(null)
  const [own, setChosen] = useState<{ name: string; size: string | null } | null>(null)
  const chosen = file === undefined ? own : chosenFile(file === null ? [] : [file])
  const words = chosen === null ? label : 'Choose another'

  return (
    <span className={`file-pick${chosen === null ? ' file-pick--empty' : ''}`}>
      <input
        ref={input}
        type="file"
        hidden
        accept={accept}
        multiple={multiple}
        disabled={disabled}
        onChange={(e) => {
          const picked = chosenFile(Array.from(e.target.files ?? []))
          // Closing the browser's picker without choosing fires no change in most browsers and an
          // empty one in some: either way the last choice still stands.
          if (picked !== null) setChosen(picked)
          onChange(e)
        }}
      />
      <FileIcon className="file-pick__icon" size={18} aria-hidden="true" />
      <span className="file-pick__what" aria-live="polite">
        {chosen === null ? (
          <>
            <span className="file-pick__name file-pick__name--none">No file chosen</span>
            {hint != null && <span className="file-pick__hint">{hint}</span>}
          </>
        ) : (
          <>
            <span className="file-pick__name">{chosen.name}</span>
            {chosen.size !== null && <span className="file-pick__hint">{chosen.size}</span>}
          </>
        )}
      </span>
      <button
        type="button"
        className="btn btn--sm"
        disabled={disabled}
        aria-label={ariaLabel ? `${words}: ${ariaLabel}` : undefined}
        onClick={() => input.current?.click()}
      >
        {words}
      </button>
    </span>
  )
}
