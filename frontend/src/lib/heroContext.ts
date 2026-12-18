import { createContext } from 'react'

/** The element inside the photo band at the top of the app shell, where PageHeader renders (see Layout).
 *  undefined: no shell around the page (tests), so PageHeader renders in place.
 *  null: the shell is mounting and the band is not there yet. */
export const HeroSlotContext = createContext<HTMLElement | null | undefined>(undefined)
