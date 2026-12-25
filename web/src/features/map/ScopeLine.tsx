import { Layers, Map as MapIcon } from 'lucide-react'

/**
 * The one line at the top of an inspector tab that says where a change made there goes. Two tabs of the
 * same strip write to different things: some change only the map that is open and are lost unless that
 * map is saved, others change the layer itself, for every map, as soon as their button is pressed. The
 * buttons alone ("Apply", "Save") never said which, so the tab says it before anything is changed.
 *
 * The words live here, once, so every tab of one kind reads the same and a test can hold each tab to the
 * kind its own save path is.
 */
export type Scope = 'map' | 'layer'

/** What the button that writes to the layer is called, on every tab that has one. */
export const SAVE_TO_LAYER = 'Save to layer'

/** When a change to the layer is stored: on the press of that button, named by its own words, so the
 *  sentence cannot be read as "while you type" and cannot drift from the button's label. */
export const SAVED_ON_PRESS = `Saved when you press ${SAVE_TO_LAYER}.`

// eslint-disable-next-line react-refresh/only-export-components -- the words sit beside the one part that draws them, so the tests read the same text
export const SCOPE_WORDS: Record<Scope, { where: string; when: string }> = {
  map: { where: 'On this map.', when: 'Kept when you save the map.' },
  layer: { where: 'On the layer,', when: `in every map that uses it. ${SAVED_ON_PRESS}` },
}

export default function ScopeLine({ scope }: { scope: Scope }) {
  const Icon = scope === 'map' ? MapIcon : Layers
  const words = SCOPE_WORDS[scope]
  return (
    <p className="inspector-scope" data-scope={scope}>
      <Icon size={14} aria-hidden="true" className="inspector-scope__icon" />
      <span>
        <strong>{words.where}</strong> {words.when}
      </span>
    </p>
  )
}
