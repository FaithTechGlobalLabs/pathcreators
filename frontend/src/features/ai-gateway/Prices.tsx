import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type SubmitEvent } from 'react'

import { ApiError, sendJson } from '../../app/auth/session'
import { Alert, AlertDescription } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../components/ui/table'
import { ConfirmButton, ConfirmDialog } from '../../components/ui/confirm-dialog'
import { AddSheet, TableSkeleton, TabToolbar, UnitInput } from './_parts'
import {
  ADMIN,
  KEYS,
  formatDateTime,
  getJson,
  localToIso,
  messageFor,
  otherFieldErrors,
  quiet,
  refreshAll,
  usd,
  type Price,
} from './api'

/**
 * Price tables (D-06, NFR-07, E12.S4). What each model costs, in US dollars per million
 * tokens, from an effective date. A change is a new row: charged prices stay on record, and
 * a price can start now or later (scheduled). Scheduled prices can be withdrawn before they
 * start. The API checks every field and answers in plain words.
 */

const STATUS: Record<Price['status'], { text: string; variant: 'success' | 'info' | 'secondary' }> =
  {
    in_effect: { text: 'In effect', variant: 'success' },
    scheduled: { text: 'Scheduled', variant: 'info' },
    replaced: { text: 'Replaced', variant: 'secondary' },
    withdrawn: { text: 'Withdrawn', variant: 'secondary' },
  }

export function Prices() {
  const prices = useQuery({
    queryKey: KEYS.prices,
    queryFn: () => getJson<Price[]>(`${ADMIN}/prices`),
  })
  const [history, setHistory] = useState(false)
  const shown = (prices.data ?? []).filter(
    (p) => history || (p.status !== 'replaced' && p.status !== 'withdrawn'),
  )

  return (
    <>
      <TabToolbar
        action={
          <AddSheet
            label="Add price"
            title="Add a price"
            description="To change a price, add a new one for the same model: the old one stays as history."
          >
            <AddPrice />
          </AddSheet>
        }
      >
        US dollars per million tokens. Team budgets and spend caps are counted with these prices.
        The row for <code>*</code> is charged for any model without its own price.
      </TabToolbar>
      {prices.isPending && <TableSkeleton label="Loading prices" />}
      {prices.isError && (
        <Alert variant="destructive" role="alert">
          <AlertDescription>{messageFor(prices.error)}</AlertDescription>
        </Alert>
      )}
      {prices.data && (
        <>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={history}
              onChange={(e) => {
                setHistory(e.target.checked)
              }}
            />
            Show replaced and withdrawn prices (history)
          </label>
          <Table aria-label="Model prices" scrollLabel="Model prices, scrollable">
            <TableHeader>
              <TableRow>
                <TableHead>Model</TableHead>
                <TableHead>Upstream</TableHead>
                <TableHead className="text-right">Input</TableHead>
                <TableHead className="text-right">Output</TableHead>
                <TableHead className="text-right">Cache write / read</TableHead>
                <TableHead>From</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>
                  <span className="sr-only">Actions</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {shown.map((p) => (
                <PriceRow key={p.id} price={p} />
              ))}
            </TableBody>
          </Table>
        </>
      )}
    </>
  )
}

function PriceRow({ price: p }: { price: Price }) {
  const client = useQueryClient()
  const [now] = useState(() => Date.now())
  const status = STATUS[p.status]
  return (
    <TableRow>
      <TableCell className="font-medium">
        <code>{p.model}</code>
        {p.note && <span className="block text-xs text-muted-foreground">{p.note}</span>}
      </TableCell>
      <TableCell>{p.upstream === '*' ? 'any' : p.upstream}</TableCell>
      <TableCell className="text-right">{usd(p.input_usd_per_mtok)}</TableCell>
      <TableCell className="text-right">{usd(p.output_usd_per_mtok)}</TableCell>
      <TableCell className="text-right">
        {usd(p.cache_write_usd_per_mtok)} / {usd(p.cache_read_usd_per_mtok)}
      </TableCell>
      <TableCell>{formatDateTime(p.effective_from)}</TableCell>
      <TableCell>
        <Badge variant={status.variant}>{status.text}</Badge>
      </TableCell>
      <TableCell>
        {p.status === 'scheduled' &&
          p.withdrawal_closes_at &&
          new Date(p.withdrawal_closes_at).getTime() > now && (
            <ConfirmButton
              describeError={messageFor}
              label="Withdraw"
              accessibleLabel={`Withdraw the scheduled price for ${p.model}`}
              title={`Withdraw the price for ${p.model}?`}
              description={`It would have started ${formatDateTime(p.effective_from)}. The current price stays. It stays listed as withdrawn, and is never charged.`}
              confirmLabel="Withdraw"
              pendingLabel="Withdrawing…"
              destructive
              onConfirm={async () => {
                await sendJson<Price>(
                  client,
                  'DELETE',
                  `${ADMIN}/prices/${encodeURIComponent(p.id)}`,
                  undefined,
                  quiet,
                )
                await refreshAll(client)
              }}
            />
          )}
      </TableCell>
    </TableRow>
  )
}

interface Draft {
  model: string
  upstream: string
  input: string
  output: string
  cacheWrite: string
  cacheRead: string
  from: string
  note: string
}

const EMPTY: Draft = {
  model: '',
  upstream: '*',
  input: '',
  output: '',
  cacheWrite: '',
  cacheRead: '',
  from: '',
  note: '',
}

function AddPrice() {
  const client = useQueryClient()
  const [draft, setDraft] = useState<Draft>(EMPTY)
  const [fields, setFields] = useState<Readonly<Record<string, string>>>({})
  const [saved, setSaved] = useState<Price | null>(null)
  const [confirming, setConfirming] = useState(false)
  const set = (key: keyof Draft) => (value: string) => {
    setDraft({ ...draft, [key]: value })
  }

  function review(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault()
    setSaved(null)
    const missing: Record<string, string> = {}
    if (!draft.model.trim()) missing.model = 'Enter the model id, for example claude-sonnet-4-5.'
    for (const [key, field] of [
      ['input', 'input_usd_per_mtok'],
      ['output', 'output_usd_per_mtok'],
    ] as const) {
      if (!draft[key].trim()) missing[field] = 'Enter a price in US dollars per million tokens.'
      else if (!Number.isFinite(Number(draft[key])) || Number(draft[key]) < 0)
        missing[field] = 'Enter a number of 0 or more, for example 3 or 0.30.'
    }
    if (draft.from && !localToIso(draft.from)) missing.effective_from = 'Pick a date and time.'
    setFields(missing)
    if (Object.keys(missing).length === 0) setConfirming(true)
  }

  async function save() {
    try {
      const created = await sendJson<Price>(
        client,
        'POST',
        `${ADMIN}/prices`,
        {
          model: draft.model.trim(),
          upstream: draft.upstream.trim() || '*',
          input_usd_per_mtok: draft.input.trim(),
          output_usd_per_mtok: draft.output.trim(),
          cache_write_usd_per_mtok: draft.cacheWrite.trim() || null,
          cache_read_usd_per_mtok: draft.cacheRead.trim() || null,
          effective_from: localToIso(draft.from),
          note: draft.note.trim() || null,
        },
        quiet,
      )
      setSaved(created)
      setDraft(EMPTY)
      await refreshAll(client)
    } catch (caught) {
      // Mark the fields, and keep the dialog open with the message: nothing is lost.
      if (caught instanceof ApiError) setFields(caught.fields)
      throw caught
    }
  }

  const when = localToIso(draft.from)
  return (
    <form onSubmit={review} className="grid gap-4" aria-label="Add a price" noValidate>
      {saved && (
        <Alert variant="success" icon>
          <AlertDescription>
            Saved the price for {saved.model}
            {saved.status === 'scheduled'
              ? `. It starts ${formatDateTime(saved.effective_from)}.`
              : '. The gateway charges it within a minute.'}
          </AlertDescription>
        </Alert>
      )}
      {otherFieldErrors(fields, [
        'model',
        'upstream',
        'input_usd_per_mtok',
        'output_usd_per_mtok',
        'cache_write_usd_per_mtok',
        'cache_read_usd_per_mtok',
        'effective_from',
        'note',
      ]).map((message) => (
        <Alert key={message} variant="destructive" role="alert">
          <AlertDescription>{message}</AlertDescription>
        </Alert>
      ))}
      <div className="grid gap-4">
        <FormField
          label="Model"
          description="Anthropic's model id, or a pattern such as claude-sonnet-4-5*."
          error={fields.model}
          required
        >
          <Input
            value={draft.model}
            autoComplete="off"
            onChange={(e) => {
              set('model')(e.target.value)
            }}
          />
        </FormField>
        <FormField
          label="Upstream"
          description="* for every upstream, or one upstream's name (a regional surcharge)."
          error={fields.upstream}
        >
          <Input
            value={draft.upstream}
            autoComplete="off"
            onChange={(e) => {
              set('upstream')(e.target.value)
            }}
          />
        </FormField>
        <FormField
          label="Input price"
          description="Per million input tokens, in US dollars."
          error={fields.input_usd_per_mtok}
          required
        >
          <UnitInput
            inputMode="decimal"
            prefix="$"
            suffix="per million tokens"
            value={draft.input}
            onChange={(e) => {
              set('input')(e.target.value)
            }}
          />
        </FormField>
        <FormField
          label="Output price"
          description="Per million output tokens, in US dollars."
          error={fields.output_usd_per_mtok}
          required
        >
          <UnitInput
            inputMode="decimal"
            prefix="$"
            suffix="per million tokens"
            value={draft.output}
            onChange={(e) => {
              set('output')(e.target.value)
            }}
          />
        </FormField>
        <FormField
          label="Cache write price"
          description="Optional, per million tokens. Empty: 1.25 × input."
          error={fields.cache_write_usd_per_mtok}
        >
          <UnitInput
            inputMode="decimal"
            prefix="$"
            suffix="per million tokens"
            value={draft.cacheWrite}
            onChange={(e) => {
              set('cacheWrite')(e.target.value)
            }}
          />
        </FormField>
        <FormField
          label="Cache read price"
          description="Optional, per million tokens. Empty: 0.1 × input."
          error={fields.cache_read_usd_per_mtok}
        >
          <UnitInput
            inputMode="decimal"
            prefix="$"
            suffix="per million tokens"
            value={draft.cacheRead}
            onChange={(e) => {
              set('cacheRead')(e.target.value)
            }}
          />
        </FormField>
        <FormField
          label="Starts"
          description="Empty: now. Prices can't start in the past."
          error={fields.effective_from}
        >
          <Input
            type="datetime-local"
            value={draft.from}
            onChange={(e) => {
              set('from')(e.target.value)
            }}
          />
        </FormField>
        <FormField
          label="Note"
          description="Optional. For example: list price from the pricing page."
          error={fields.note}
        >
          <Input
            value={draft.note}
            onChange={(e) => {
              set('note')(e.target.value)
            }}
          />
        </FormField>
      </div>
      <div>
        <Button type="submit">Add price</Button>
      </div>
      <ConfirmDialog
        describeError={messageFor}
        open={confirming}
        onOpenChange={setConfirming}
        title={`Add a price for ${draft.model.trim()}?`}
        description={`Input ${usd(draft.input || '0')}, output ${usd(draft.output || '0')} per million tokens, ${
          when ? `from ${formatDateTime(when)}` : 'from now'
        }${draft.upstream.trim() && draft.upstream.trim() !== '*' ? ` on ${draft.upstream.trim()}` : ''}. Requests already charged keep their price.`}
        confirmLabel="Add price"
        pendingLabel="Saving…"
        onConfirm={save}
      />
    </form>
  )
}
