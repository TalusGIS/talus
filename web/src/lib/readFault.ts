import { ApiError } from '@/lib/api'

/** Why a read failed, for ReadFailed: the server's own words, which carry a fault's error code. */
export function readFault(e: unknown): string {
  return e instanceof ApiError ? e.message.replace(/\.$/, '') : 'no usable answer from the server'
}
