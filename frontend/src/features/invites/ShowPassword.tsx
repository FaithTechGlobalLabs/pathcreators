import { useId } from 'react'

import { Checkbox } from '../../components/ui/checkbox'
import { Label } from '../../components/ui/label'

/**
 * "Show password": shows what was typed in every password field it controls (`controls`, the
 * inputs' ids). A checkbox rather than an eye icon, so its name and state are read out plainly.
 */
export function ShowPassword({
  shown,
  onChange,
  controls,
}: {
  shown: boolean
  onChange: (shown: boolean) => void
  controls: string
}) {
  const id = useId()
  return (
    <div className="flex items-center gap-3">
      <Checkbox
        id={id}
        checked={shown}
        aria-controls={controls}
        onCheckedChange={(value) => {
          onChange(value === true)
        }}
      />
      <Label htmlFor={id} className="font-normal">
        Show password
      </Label>
    </div>
  )
}
