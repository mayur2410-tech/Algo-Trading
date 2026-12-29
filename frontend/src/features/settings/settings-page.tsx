import { useState, type FormEvent } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { FormMessage, LoadError, Loading, Panel } from '@/components/feedback'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { useCurrentUser } from '@/features/auth/session'
import { api, type Me, type Preference } from '@/lib/api'
import { usePreferences, useSavePreference } from './preferences'

const CHOICES: Record<Preference['key'], { label: string; options: [string, string][] }> = {
  theme: {
    label: 'Theme',
    options: [
      ['system', 'Match my device'],
      ['light', 'Light'],
      ['dark', 'Dark'],
    ],
  },
  timezone: {
    label: 'Time zone for the clock',
    options: [
      ['Asia/Kolkata', 'India (IST)'],
      ['Asia/Dubai', 'Dubai'],
      ['Asia/Singapore', 'Singapore'],
      ['Europe/London', 'London'],
      ['America/New_York', 'New York'],
      ['UTC', 'UTC'],
    ],
  },
}

function NameForm(props: { id: string; label: string; initial: string; save: (name: string, csrf: string) => Promise<Partial<Me>> }) {
  const me = useCurrentUser()
  const client = useQueryClient()
  const [name, setName] = useState(props.initial)
  const save = useMutation({
    mutationFn: () => props.save(name, me.csrf_token),
    onSuccess: (changes) => client.setQueryData<Me | null>(['me'], (current) => current && { ...current, ...changes }),
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    save.mutate()
  }

  return (
    <form onSubmit={submit} className="grid gap-2">
      <Label htmlFor={props.id}>{props.label}</Label>
      <div className="flex gap-2">
        <Input
          id={props.id}
          required
          maxLength={80}
          value={name}
          onChange={(event) => {
            setName(event.target.value)
            save.reset()
          }}
        />
        <Button type="submit" variant="outline" disabled={save.isPending || name.trim() === props.initial || !name.trim()}>
          Save
        </Button>
      </div>
      {save.isSuccess && <FormMessage tone="success">Saved</FormMessage>}
      {save.error && <FormMessage tone="error">{save.error.message}</FormMessage>}
    </form>
  )
}

function PreferenceSelect({ preference }: { preference: Preference }) {
  const save = useSavePreference()
  const { label, options } = CHOICES[preference.key]
  const id = `preference-${preference.key}`
  return (
    <div className="grid gap-2">
      <Label htmlFor={id}>{label}</Label>
      <Select
        value={preference.value}
        disabled={save.isPending}
        onValueChange={(value) => save.mutate({ id: preference.id, value })}
      >
        <SelectTrigger id={id} className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map(([value, text]) => (
            <SelectItem key={value} value={value}>
              {text}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {save.error && <FormMessage tone="error">{save.error.message}</FormMessage>}
    </div>
  )
}

export function SettingsPage() {
  const me = useCurrentUser()
  const preferences = usePreferences()
  return (
    <div className="grid max-w-2xl gap-5">
      <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
      <Panel title="Profile" description={`Signed in as ${me.user.email}`}>
        <NameForm
          id="display-name"
          label="Name"
          initial={me.user.display_name}
          save={(display_name, csrf) => api<Me>('PATCH', '/me', { body: { display_name }, csrf })}
        />
      </Panel>
      <Panel title="Workspace" description="Everything you create belongs to this workspace. Other workspaces cannot see it.">
        {me.role === 'owner' ? (
          <NameForm
            id="workspace-name"
            label="Workspace name"
            initial={me.tenant.name}
            save={async (name, csrf) => ({
              tenant: await api<Me['tenant']>('PATCH', '/tenants/current', { body: { name }, csrf }),
            })}
          />
        ) : (
          <p className="text-sm">{me.tenant.name}. Only an owner can rename it.</p>
        )}
      </Panel>
      <Panel title="Display">
        {preferences.isPending && <Loading />}
        {preferences.error && <LoadError error={preferences.error} onRetry={() => void preferences.refetch()} />}
        <div className="grid gap-5 sm:grid-cols-2">
          {preferences.data?.map((item) => <PreferenceSelect key={item.id} preference={item} />)}
        </div>
      </Panel>
    </div>
  )
}
