import { getJson } from '../../lib/http'

// Mirrors HealthResponse in backend/src/pathcreators/api/status.py. Replaced by the generated
// OpenAPI client (src/api/generated) once E01.S2.T7 lands.
export type DatabaseState = 'connected' | 'unavailable' | 'not_configured'

export interface HealthResponse {
  status: 'healthy' | 'degraded'
  version: string
  environment: string
  database: {
    status: DatabaseState
    schema_revision: string | null
    latency_ms: number | null
  }
}

export const fetchHealth = () => getJson<HealthResponse>('/api/health')
