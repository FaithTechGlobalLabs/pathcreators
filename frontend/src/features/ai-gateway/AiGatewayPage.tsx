import { Tabs } from 'radix-ui'
import { Link } from 'react-router'

import { cn } from '../../components/cn'
import { focusRing } from '../../components/ui/styles'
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
 */

const TABS = [
  { value: 'upstreams', label: 'Upstream pool', Component: UpstreamPool },
  { value: 'keys', label: 'Keys', Component: Keys },
  { value: 'prices', label: 'Prices', Component: Prices },
  { value: 'capacity', label: 'Capacity', Component: Capacity },
  { value: 'changes', label: 'Change log', Component: ChangeLog },
]

export function AiGatewayPage() {
  return (
    <section className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl">AI gateway</h1>
        <p className="text-muted-foreground">
          Where builders&apos; Claude requests go, with which keys, at what price. Set each
          event&apos;s routing in the{' '}
          <Link to="/console" className="text-link underline underline-offset-4">
            console
          </Link>
          .
        </p>
      </div>
      <Tabs.Root defaultValue="upstreams" className="space-y-4">
        <Tabs.List aria-label="AI gateway settings" className="flex flex-wrap gap-1 border-b">
          {TABS.map((t) => (
            <Tabs.Trigger
              key={t.value}
              value={t.value}
              className={cn(
                'cursor-pointer rounded-t-md border-b-2 border-transparent px-3 py-2 text-sm font-medium text-muted-foreground',
                'hover:text-foreground data-[state=active]:border-primary data-[state=active]:text-foreground',
                focusRing,
              )}
            >
              {t.label}
            </Tabs.Trigger>
          ))}
        </Tabs.List>
        {TABS.map(({ value, label, Component }) => (
          <Tabs.Content key={value} value={value} className={cn('space-y-4', focusRing)}>
            <h2 className="sr-only">{label}</h2>
            <Component />
          </Tabs.Content>
        ))}
      </Tabs.Root>
    </section>
  )
}
