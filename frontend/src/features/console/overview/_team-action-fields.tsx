import { FormField } from '../../../components/ui/form-field'
import { Input } from '../../../components/ui/input'
import { inputClasses } from '../../../components/ui/styles'
import { formatAllowance, formatCost } from '../../../lib/money'
import { useTeamRepository } from '../../team-repo/api'
import type { Part } from '../panels/_team-environments-api'
import type { FieldsProps } from './_action-dialog'
import { belowUsage, formOf, QUOTA_FIELDS, useTeamQuota, type QuotaForm } from './_actions-api'

function text(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

export function PartField({ values, set }: FieldsProps) {
  const parts = values.parts as Part[]
  return (
    <FormField label="Part">
      <select
        className={`${inputClasses} h-10`}
        value={text(values.part)}
        onChange={(e) => {
          set({ part: e.target.value })
        }}
      >
        {parts.map((p) => (
          <option key={p.part} value={p.part}>
            {p.title}
          </option>
        ))}
      </select>
    </FormField>
  )
}

export function RepoNameField({ errors, values, set }: FieldsProps) {
  const repo = useTeamRepository(text(values.teamId))
  const shown = typeof values.name === 'string' ? values.name : (repo.data?.suggested_name ?? '')
  return (
    <FormField
      label="Repository name"
      description="Lower-case letters, numbers and dashes. The team's suggestion is filled in."
      error={errors.name}
      required
    >
      <Input
        value={shown}
        autoComplete="off"
        onChange={(e) => {
          set({ name: e.target.value })
        }}
      />
    </FormField>
  )
}

export function QuotaFields({ errors, values, set }: FieldsProps) {
  const teamName = text(values.teamName)
  const quota = useTeamQuota(text(values.teamId))
  const current = quota.data
  if (!current) {
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading the team’s quota…
      </p>
    )
  }
  if (!current.set_up) {
    return (
      <p className="text-sm">
        {teamName} has no AI quota yet. Teams get one when they are approved.
      </p>
    )
  }
  const edits = (values.edits ?? {}) as Partial<QuotaForm>
  const form: QuotaForm = { ...formOf(current), ...edits }
  const warnings = belowUsage(current, form)
  return (
    <>
      <p className="text-sm">
        Used so far: {formatCost(current.used_usd)} of {formatAllowance(current.budget_usd)},{' '}
        {current.used_tokens.toLocaleString('en-US')} tokens. The budget can be at most{' '}
        {formatAllowance(current.max_budget_usd)}: the event’s spend cap of ${current.spend_cap_usd}{' '}
        per team minus its hosting, database and build costs.
      </p>
      <p className="text-sm font-medium">
        {current.source === 'manual'
          ? 'This quota was changed by hand, so it no longer follows the event’s defaults.'
          : 'Saving stops this quota following the event’s defaults: later changes to the event’s default budget and limits won’t reach this team.'}
      </p>
      <div className="grid gap-4 sm:grid-cols-2">
        {QUOTA_FIELDS.map(({ field, label, help, min }) => (
          <FormField key={field} label={label} description={help} error={errors[field]}>
            <Input
              type="number"
              inputMode={field === 'budget_usd' ? 'decimal' : 'numeric'}
              min={min}
              step={field === 'budget_usd' ? '0.01' : '1'}
              value={form[field]}
              onChange={(e) => {
                set({ edits: { ...edits, [field]: e.target.value } })
              }}
            />
          </FormField>
        ))}
      </div>
      <div aria-live="polite" className="text-sm font-medium text-destructive">
        {warnings.length > 0 && (
          <p>
            {warnings.join(' ')} If you save, {teamName}’s AI pauses until you raise it again.
          </p>
        )}
      </div>
    </>
  )
}
