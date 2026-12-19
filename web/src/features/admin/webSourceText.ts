// The words a web source is described in, and the schedule a form builds. No React and no imports
// that need the bundler, so the unit tests run these as they are.

import type { WebSource, WebSourceRun, WebSourceSchedule } from '@/lib/api'

/** The time zone the browser is in, by its IANA name. A schedule's hour is an hour on that clock. */
export function browserTimeZone(): string {
  try {
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone
    // A browser that cannot tell says "Etc/Unknown", which no server knows either.
    return zone && zone !== 'Etc/Unknown' ? zone : 'UTC'
  } catch {
    return 'UTC'
  }
}

export type ScheduleKind = 'manual' | 'nightly' | 'interval'

/** What the schedule form holds, as typed. */
export interface ScheduleForm {
  kind: ScheduleKind
  hour: string // 0–23, for nightly
  hours: string // whole hours, 1 or more, for interval
}

/** The form a new source starts with: nightly at 02:00. */
export const DEFAULT_SCHEDULE_FORM: ScheduleForm = { kind: 'nightly', hour: '2', hours: '6' }

export function scheduleFormFrom(s: WebSourceSchedule): ScheduleForm {
  return {
    kind: s.kind,
    hour: String(s.hour ?? 2),
    hours: String(Math.max(1, Math.round((s.minutes ?? 360) / 60))),
  }
}

/** The schedule to send, or null when what was typed is not one. The server holds the same rules
 *  (an hour of the day; 60 minutes at least); this only saves a round trip. Going back to by hand
 *  names no time zone: it needs none, so it can never be refused over one. */
export function buildWebSchedule(form: ScheduleForm, timezone: string): WebSourceSchedule | null {
  if (form.kind === 'manual') return { kind: 'manual', hour: null, minutes: null }
  if (form.kind === 'nightly') {
    const h = Number(form.hour)
    return form.hour.trim() !== '' && Number.isInteger(h) && h >= 0 && h <= 23
      ? { kind: 'nightly', hour: h, minutes: null, timezone }
      : null
  }
  const n = Number(form.hours)
  return form.hours.trim() !== '' && Number.isInteger(n) && n >= 1 && n <= 24 * 31
    ? { kind: 'interval', hour: null, minutes: n * 60, timezone }
    : null
}

/** The time zone a source's schedule is set in. A source keeps the one it has, so changing the hour does
 *  not also move it to wherever this browser happens to be. A paused source is being set up afresh, by
 *  its new owner or one who has come back, so it is put on this person's clock, unless the source's own
 *  times are read in its zone: then another zone would move every one of them at the next refresh. */
export function scheduleZone(source: Pick<WebSource, 'paused' | 'timesReadInZone' | 'schedule'>, browserZone: string): string {
  if (source.paused && !source.timesReadInZone) return browserZone
  return source.schedule.timezone ?? browserZone
}

export function webScheduleLabel(s: WebSourceSchedule): string {
  if (s.kind === 'nightly') {
    const at = `nightly at ${String(s.hour ?? 2).padStart(2, '0')}:00`
    return s.timezone ? `${at} (${s.timezone})` : at
  }
  if (s.kind === 'interval') {
    const m = s.minutes ?? 60
    return m % 60 === 0 ? `every ${m / 60} h` : `every ${m} min`
  }
  return 'only when you press Refresh now'
}

const PAUSED = 'paused: '

/** Why a source is paused, without the marker, with a capital: "The layer changed owner on 2026-12-04". */
export function pauseReason(source: Pick<WebSource, 'paused' | 'lastError'>): string | null {
  if (!source.paused || !source.lastError) return null
  const text = source.lastError.startsWith(PAUSED) ? source.lastError.slice(PAUSED.length) : source.lastError
  return text.charAt(0).toUpperCase() + text.slice(1)
}

function count(n: number, word: string): string | null {
  return n > 0 ? `${n.toLocaleString('en-US')} ${word}` : null
}

export function webRunSummary(run: WebSourceRun | null): string {
  if (!run) return 'never refreshed'
  switch (run.status) {
    case 'pending':
      return 'waiting to start'
    case 'running':
      return `refreshing: ${run.processedRows.toLocaleString('en-US')}${run.totalRows != null ? ` of ${run.totalRows.toLocaleString('en-US')}` : ''} features`
    case 'completed': {
      const parts = [
        count(run.insertedRows, 'added'),
        count(run.updatedRows, 'changed'),
        count(run.deletedRows, 'removed'),
        count(run.unchangedRows, 'unchanged'),
        count(run.failedRows, 'refused'),
      ].filter((p): p is string => p !== null)
      return parts.length ? parts.join(', ') : 'nothing to copy'
    }
    case 'failed':
      return `failed: ${run.error ?? 'no reason was recorded'}`
    case 'canceled':
      return 'stopped; the last good copy is kept'
  }
}

/** True while a run is waiting or under way. */
export function isLive(run: WebSourceRun | null): boolean {
  return run !== null && (run.status === 'pending' || run.status === 'running')
}

/** A refusal in words a person can act on. The server's own sentence is the fallback; a few
 *  reasons get the next step added, because the server cannot know which screen the person is on. */
export function refusalHelp(reason: string | null, message: string): string {
  const sentence = message.charAt(0).toUpperCase() + message.slice(1)
  switch (reason) {
    case 'inside_not_approved':
      return 'That address is inside your organization’s network. An administrator has to approve its host first, under Admin → Data sources → Approved inside hosts.'
    case 'sign_in_required':
      return 'That service needs a sign-in. Talus keeps no credential for a web source, so only public addresses can be kept up to date. Ask its owner to share the layer publicly.'
    case 'switched_off':
      return 'Keeping layers up to date from a web address is switched off here. An administrator can see why, and switch it on if this installation offers it, under Admin → Data sources.'
    case 'scheme_not_https':
      return 'The address has to start with https://. An unencrypted address is allowed only for a host inside your network that an administrator has approved for it.'
    case 'not_a_publisher':
      return 'Your account can no longer keep a web source. Ask an administrator for the publisher role.'
    case 'paused_meanwhile':
      return 'This source was paused a moment ago. Reload to see why before setting a schedule.'
    default:
      return /[.!?]$/.test(sentence) ? sentence : `${sentence}.`
  }
}

/** "today, 2:00 AM", "yesterday, 2:00 AM", else a short date and time. `now` is passed in by tests. */
export function refreshedWhen(iso: string, now: Date = new Date(), locale?: string): string {
  const when = new Date(iso)
  const time = when.toLocaleTimeString(locale, { hour: 'numeric', minute: '2-digit' })
  const dayOf = (d: Date): number => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  const days = Math.round((dayOf(now) - dayOf(when)) / 86_400_000)
  if (days === 0) return `today, ${time}`
  if (days === 1) return `yesterday, ${time}`
  return `${when.toLocaleDateString(locale, { month: 'short', day: 'numeric' })}, ${time}`
}

/** The few words on a layer's card: when it was last refreshed, or that it is paused or failing. */
export function cardBadge(source: Pick<WebSource, 'paused' | 'staleSince' | 'lastSuccessAt'>, now: Date = new Date()): { text: string; tone: 'ok' | 'warn' } {
  if (source.paused) return { text: 'Refresh paused', tone: 'warn' }
  if (source.staleSince) return { text: 'Refresh failing', tone: 'warn' }
  if (source.lastSuccessAt) return { text: `Refreshed ${refreshedWhen(source.lastSuccessAt, now)}`, tone: 'ok' }
  return { text: 'Kept up to date', tone: 'ok' }
}
