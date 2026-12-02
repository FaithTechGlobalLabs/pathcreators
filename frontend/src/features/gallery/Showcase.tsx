import {
  InboxIcon,
  InfoIcon,
  CircleCheckIcon,
  TriangleAlertIcon,
  CircleXIcon,
  PlusIcon,
} from 'lucide-react'
import { useState, type ReactNode, type SubmitEvent } from 'react'

import { Alert, AlertDescription, AlertTitle } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from '../../components/ui/card'
import { Checkbox } from '../../components/ui/checkbox'
import { Checklist, type ChecklistItem } from '../../components/ui/checklist'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '../../components/ui/dialog'
import { EmptyState } from '../../components/ui/empty-state'
import { FormField } from '../../components/ui/form-field'
import { Input } from '../../components/ui/input'
import { Progress } from '../../components/ui/progress'
import { Select } from '../../components/ui/select'
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../../components/ui/table'
import { Textarea } from '../../components/ui/textarea'

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-4">
      <h3 className="type-h3 text-foreground">{title}</h3>
      {children}
    </section>
  )
}

const readiness: ChecklistItem[] = [
  { id: 'team', label: 'Form your team', done: true },
  { id: 'github', label: 'Add everyone’s GitHub username', done: true },
  {
    id: 'invite',
    label: 'Accept the GitHub invite',
    description: 'Check your email for a message from GitHub.',
    done: false,
  },
  { id: 'install', label: 'Install Creator', done: false },
]

const teams = [
  { name: 'Lamplight', members: 4, status: 'Ready', variant: 'success' },
  { name: 'Mustard Seed', members: 3, status: 'Needs attention', variant: 'warning' },
  { name: 'Open Table', members: 5, status: 'Setting up', variant: 'info' },
] as const

function GalleryForm() {
  const [error, setError] = useState<string>()
  const [sent, setSent] = useState(false)
  const onSubmit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault()
    const name = new FormData(event.currentTarget).get('team-name')
    if (typeof name !== 'string' || name.trim() === '') {
      setSent(false)
      setError('Add a team name so your teammates can find you.')
      event.currentTarget.querySelector<HTMLInputElement>('[name="team-name"]')?.focus()
      return
    }
    setError(undefined)
    setSent(true)
  }
  return (
    <form noValidate onSubmit={onSubmit} className="grid gap-4">
      <FormField
        label="Team name"
        required
        description="Pick something your teammates will recognise."
        error={error}
      >
        <Input name="team-name" autoComplete="off" />
      </FormField>
      <FormField label="What are you building?" description="One or two sentences is plenty.">
        <Textarea name="idea" />
      </FormField>
      <FormField label="Send me a reminder 30 minutes before the end" layout="inline">
        <Checkbox name="reminder" defaultChecked />
      </FormField>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit">Save team</Button>
        {sent && (
          <p role="status" className="text-sm text-muted-foreground">
            Saved. Your team can see the name now.
          </p>
        )}
      </div>
    </form>
  )
}

/** One full set of components, rendered once per theme by the gallery page. */
export function Showcase() {
  const [items, setItems] = useState(readiness)
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-section lg:grid-cols-[repeat(2,minmax(0,1fr))]">
      <Section title="Buttons">
        <div className="flex flex-wrap gap-3">
          <Button>Create repository</Button>
          <Button variant="secondary">Secondary</Button>
          <Button variant="outline">Outline</Button>
          <Button variant="ghost">Ghost</Button>
          <Button variant="destructive">Remove teammate</Button>
          <Button variant="link">Read the guide</Button>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button size="sm">Small</Button>
          <Button size="lg">Large</Button>
          <Button size="icon" aria-label="Add teammate">
            <PlusIcon aria-hidden="true" />
          </Button>
          <Button busy>Saving…</Button>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button disabled>Disabled</Button>
          <Button variant="outline" disabled>
            Disabled outline
          </Button>
          <Button variant="ghost" disabled>
            Disabled ghost
          </Button>
        </div>
      </Section>

      <Section title="Inputs">
        <div className="grid gap-3">
          <Input aria-label="Email address" type="email" placeholder="you@example.com" />
          <Select aria-label="Event" defaultValue="beirut">
            <option value="beirut">Beirut Build Night</option>
            <option value="amman">Amman Hack</option>
          </Select>
          <Input aria-label="Disabled field" disabled value="Not editable" readOnly />
          <Input aria-label="Field with an error" aria-invalid defaultValue="not-an-email" />
          <Textarea aria-label="Notes" placeholder="Anything your team should know" />
        </div>
      </Section>

      <Section title="Forms">
        <GalleryForm />
      </Section>

      <Section title="Cards">
        <div className="grid gap-4">
          <Card>
            <CardHeader>
              <CardTitle as="h4">Your team page</CardTitle>
              <CardDescription>
                Everything your team needs for tonight, in one place.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <p className="text-sm">Start with the first step. It takes about two minutes.</p>
            </CardContent>
            <CardFooter>
              <Button size="sm">Open team page</Button>
            </CardFooter>
          </Card>
          <Card variant="feature">
            <CardHeader>
              <CardTitle as="h4">Build night progress</CardTitle>
              <CardDescription>Your team has 2 h 50 m left tonight.</CardDescription>
            </CardHeader>
          </Card>
        </div>
      </Section>

      <Section title="Badges">
        <div className="flex flex-wrap gap-2">
          <Badge>Current</Badge>
          <Badge variant="secondary">Draft</Badge>
          <Badge variant="outline">Optional</Badge>
          <Badge variant="neutral">Archived</Badge>
          <Badge variant="success" dot>
            Ready
          </Badge>
          <Badge variant="warning" dot>
            Needs attention
          </Badge>
          <Badge variant="info" dot>
            Setting up
          </Badge>
          <Badge variant="destructive" dot>
            Blocked
          </Badge>
        </div>
        <div className="flex flex-wrap gap-2">
          <Badge variant="success" appearance="solid">
            Solid success
          </Badge>
          <Badge variant="warning" appearance="solid">
            Solid warning
          </Badge>
          <Badge variant="outline" shape="tag">
            v0.1.0
          </Badge>
        </div>
      </Section>

      <Section title="Progress">
        <GalleryProgress />
      </Section>

      <Section title="Tables">
        <Table>
          <TableCaption>Teams at Build Night</TableCaption>
          <TableHeader>
            <TableRow>
              <TableHead>Team</TableHead>
              <TableHead className="text-right">Members</TableHead>
              <TableHead>Status</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {teams.map((team) => (
              <TableRow key={team.name}>
                <TableCell className="font-medium">{team.name}</TableCell>
                <TableCell className="text-right">{team.members}</TableCell>
                <TableCell>
                  <Badge variant={team.variant}>{team.status}</Badge>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Section>

      <Section title="Checklist">
        <div className="grid gap-6">
          <Checklist
            label="Get your team ready"
            items={items}
            onCheckedChange={(id, done) => {
              setItems((current) => current.map((i) => (i.id === id ? { ...i, done } : i)))
            }}
          />
          <Checklist label="Team Lamplight (read only)" items={readiness} />
        </div>
      </Section>

      <Section title="Alerts">
        <div className="grid gap-3">
          <Alert icon title="Tonight’s plan">
            <AlertDescription>Doors open at 6 pm. Building starts at 6:30.</AlertDescription>
          </Alert>
          <Alert variant="info">
            <InfoIcon aria-hidden="true" />
            <AlertTitle>Creating your repository</AlertTitle>
            <AlertDescription>This usually takes under a minute.</AlertDescription>
          </Alert>
          <Alert variant="success">
            <CircleCheckIcon aria-hidden="true" />
            <AlertTitle>Repository created</AlertTitle>
            <AlertDescription>Everyone on your team has been invited.</AlertDescription>
          </Alert>
          <Alert
            variant="warning"
            icon={<TriangleAlertIcon aria-hidden="true" />}
            title="30 minutes left tonight"
            action={
              <Button size="sm" variant="outline">
                How to push
              </Button>
            }
          >
            <AlertDescription>Commit and push your work so it’s saved.</AlertDescription>
          </Alert>
          <Alert variant="destructive">
            <CircleXIcon aria-hidden="true" />
            <AlertTitle>This sign-in link has expired</AlertTitle>
            <AlertDescription>Links work for 15 minutes. Ask for a new one below.</AlertDescription>
          </Alert>
        </div>
      </Section>

      <Section title="Empty states">
        <EmptyState
          headingLevel={4}
          icon={<InboxIcon />}
          title="No teams yet"
          description="Teams appear here once people sign up for the event. Share the sign-up link to get started."
          action={<Button size="sm">Copy sign-up link</Button>}
        />
      </Section>

      <Section title="Dialogs">
        <Dialog>
          <DialogTrigger asChild>
            <Button variant="outline">Leave team</Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>Leave Team Lamplight?</DialogTitle>
              <DialogDescription>
                You can join again later. Your code stays in the team repository.
              </DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <DialogClose asChild>
                <Button variant="outline">Stay in team</Button>
              </DialogClose>
              <DialogClose asChild>
                <Button variant="destructive">Leave team</Button>
              </DialogClose>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </Section>
    </div>
  )
}

function GalleryProgress() {
  return (
    <div className="grid gap-2">
      <div className="flex justify-between text-sm">
        <span>Team setup</span>
        <span className="text-muted-foreground">3 of 4 steps</span>
      </div>
      <Progress value={75} aria-label="Team setup" />
      <div className="mt-2 flex justify-between text-sm">
        <span>Intake answers</span>
        <span className="text-muted-foreground">Complete</span>
      </div>
      <Progress value={100} tone="success" size="sm" aria-label="Intake answers" />
    </div>
  )
}
