import type { RouteObject } from 'react-router'

import { DevicePage } from './DevicePage'

/**
 * /device: the `creator login` approval page. It checks the session itself (instead of
 * `handle.auth`) so the code from the link (`#code=…`) survives the trip through sign-in.
 */
export const routes: RouteObject[] = [{ path: 'device', element: <DevicePage /> }]
