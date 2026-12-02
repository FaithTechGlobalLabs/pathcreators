import { Link } from 'react-router'

import { PageHeader } from '../../components/ui/page-header'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../../components/ui/tabs'
import { useTabParam } from '../../components/ui/use-tab-param'
import { Capacity } from './Capacity'
import { ChangeLog } from './ChangeLog'
import { Keys } from './Keys'
import { Prices } from './Prices'
import { UpstreamPool } from './UpstreamPool'

/**
 * /admin/ai-gateway (E12.S4, GW-12 … GW-15, NFR-01, NFR-07): FaithTech admins manage the AI
 * gateway's upstream pool, keys, prices and capacity, and see who changed what. Settings are
 * data, not deploys: gateways apply a change within seconds. Each event's routing (primary,
 * fallbacks, allowed models, default model) is set in the console, for the event chosen there.
 *
 * The open tab is in the address (`?tab=prices`, C-11), so a link, a reload and Back keep it.
 */

const TABS = [
  { value: 'upstreams', label: 'Upstream pool', Component: UpstreamPool },
  { value: 'keys', label: 'Keys', Component: Keys },
  { value: 'prices', label: 'Prices', Component: Prices },
  { value: 'capacity', label: 'Capacity', Component: Capacity },
  { value: 'changes', label: 'Change log', Component: ChangeLog },
] as const

type Tab = (typeof TABS)[number]['value']

export function AiGatewayPage() {
  const [tab, setTab] = useTabParam<Tab>(
    'upstreams',
    TABS.map((t) => t.value),
  )
  return (
    <div className="grid min-w-0 grid-cols-[minmax(0,1fr)]">
      <PageHeader
        title="AI gateway"
        description={
          <>
            Where builders&apos; Claude requests go, with which keys, at what price. Set each
            event&apos;s routing in the{' '}
            <Link to="/console/routing" className="text-link underline underline-offset-4">
              console
            </Link>
            .
          </>
        }
        divider={false}
        className="pb-4"
      />
      <Tabs value={tab} onValueChange={setTab} className="min-w-0 gap-6">
        <TabsList aria-label="AI gateway settings">
          {TABS.map((t) => (
            <TabsTrigger key={t.value} value={t.value}>
              {t.label}
            </TabsTrigger>
          ))}
        </TabsList>
        {TABS.map(({ value, label, Component }) => (
          <TabsContent
            key={value}
            value={value}
            className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-4"
          >
            <h2 className="sr-only">{label}</h2>
            <Component />
          </TabsContent>
        ))}
      </Tabs>
    </div>
  )
}
