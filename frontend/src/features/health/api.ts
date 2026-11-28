import type { paths, Schemas } from '../../api/client'
import { getJson } from '../../lib/http'

// Types come from the backend's OpenAPI document (src/api/generated, `just api-client`), so a
// change to HealthResponse in backend/src/pathcreators/api/status.py fails the type-check here
// until the client is regenerated.
export type DatabaseState = Schemas['DatabaseState']
export type HealthResponse = Schemas['HealthResponse']

const healthPath = '/api/health' satisfies keyof paths

export const fetchHealth = () => getJson<HealthResponse>(healthPath)
