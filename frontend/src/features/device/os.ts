export type Os = 'macos' | 'windows' | 'linux'

/** The OS this browser runs on, to open the right install instructions first. */
export function guessOs(userAgent: string): Os {
  if (/Windows/i.test(userAgent)) return 'windows'
  if (/Mac OS X|Macintosh/i.test(userAgent)) return 'macos'
  return 'linux'
}
