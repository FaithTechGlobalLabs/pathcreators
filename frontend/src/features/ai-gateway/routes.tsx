import type { RouteObject } from 'react-router'

import { AiGatewayPage } from './AiGatewayPage'

export const routes: RouteObject[] = [
  { path: 'admin/ai-gateway', element: <AiGatewayPage />, handle: { auth: { roles: ['admin'] } } },
]
