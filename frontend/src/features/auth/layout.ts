/**
 * Routes that use the auth layout: no app frame at all (`shell: 'none'`, see app/AppLayout), as
 * `AuthLayout` brings its own skip link, header, `main` and footer. `layout: 'auth'` marks them
 * for anything that needs to know (screenshots, tests).
 */
export const AUTH_LAYOUT_HANDLE = { shell: 'none', layout: 'auth' } as const
