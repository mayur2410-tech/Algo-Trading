import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { BrandMark } from '@/components/brand'
import { FormMessage } from '@/components/feedback'
import { TradePath } from '@/components/trade-path'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ApiError } from '@/lib/api'
import { usePublicConfig, useSessionExpired, useSignIn } from './session'

const COPY = {
  login: { title: 'Sign in', action: 'Sign in', busy: 'Signing in', path: '/auth/login' },
  register: { title: 'Create your account', action: 'Create account', busy: 'Creating account', path: '/auth/register' },
} as const

export function AuthPage({ mode }: { mode: 'login' | 'register' }) {
  const copy = COPY[mode]
  const registering = mode === 'register'
  const { data: config } = usePublicConfig()
  const expired = useSessionExpired()
  const signIn = useSignIn(copy.path)
  const [values, setValues] = useState({ display_name: '', email: '', password: '' })
  const fieldErrors = signIn.error instanceof ApiError ? signIn.error.fields : {}
  const closed = registering && config?.registration_enabled === false

  function submit(event: FormEvent) {
    event.preventDefault()
    const { display_name, email, password } = values
    signIn.mutate(registering ? { display_name, email, password } : { email, password })
  }

  function field(name: keyof typeof values, label: string, props: React.ComponentProps<'input'>, hint?: string) {
    const error = fieldErrors[name]
    const describedBy = error || hint ? `${name}-note` : undefined
    return (
      <div className="grid gap-2">
        <Label htmlFor={name}>{label}</Label>
        <Input
          id={name}
          name={name}
          required
          value={values[name]}
          onChange={(event) => setValues({ ...values, [name]: event.target.value })}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          {...props}
        />
        {describedBy && (
          <p id={describedBy} className={`text-sm ${error ? 'text-destructive' : 'text-muted-foreground'}`}>
            {error ?? hint}
          </p>
        )}
      </div>
    )
  }

  return (
    <div className="grid min-h-dvh lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
      <main className="flex flex-col justify-center px-6 py-12 sm:px-12">
        <div className="mx-auto w-full max-w-sm">
          <p className="mb-10 flex items-center gap-2 font-semibold lg:hidden">
            <span className="rounded-md bg-rail p-1.5">
              <BrandMark />
            </span>
            {config?.app_name ?? 'Algo Platform'}
          </p>
          <h1 className="text-2xl font-semibold tracking-tight">{copy.title}</h1>
          {closed ? (
            <p className="mt-4 text-sm">Registration is closed. Ask the owner of this installation for access.</p>
          ) : (
            <form onSubmit={submit} className="mt-6 grid gap-5">
              {expired && !registering && !signIn.error && (
                <FormMessage tone="info">Your session ended. Sign in again to continue.</FormMessage>
              )}
              {registering && field('display_name', 'Name', { autoComplete: 'name', maxLength: 80 })}
              {field('email', 'Email', { type: 'email', autoComplete: 'email' })}
              {field(
                'password',
                'Password',
                {
                  type: 'password',
                  autoComplete: registering ? 'new-password' : 'current-password',
                  minLength: registering ? 12 : undefined,
                  maxLength: 128,
                },
                registering ? 'At least 12 characters.' : undefined,
              )}
              {signIn.error && <FormMessage tone="error">{signIn.error.message}</FormMessage>}
              <Button type="submit" size="lg" disabled={signIn.isPending}>
                {signIn.isPending ? copy.busy : copy.action}
              </Button>
            </form>
          )}
          <p className="mt-6 text-sm text-muted-foreground">
            {registering ? 'Already have an account? ' : config?.registration_enabled && 'New here? '}
            {(registering || config?.registration_enabled) && (
              <Link
                to={registering ? '/login' : '/register'}
                onClick={() => signIn.reset()}
                className="font-medium text-foreground underline underline-offset-4"
              >
                {registering ? 'Sign in' : 'Create an account'}
              </Link>
            )}
          </p>
        </div>
      </main>
      <aside className="hidden flex-col justify-between bg-rail p-12 text-rail-foreground lg:flex">
        <p className="flex items-center gap-2 font-semibold">
          <BrandMark />
          {config?.app_name ?? 'Algo Platform'}
        </p>
        <div>
          <p className="max-w-md text-3xl leading-tight font-semibold tracking-tight text-balance">
            Your rules, tested on simulated money before anything else.
          </p>
          <p className="mt-4 max-w-md text-rail-muted">
            Every simulated trade will follow the same fixed path. No step can be skipped, and none of them places a real
            order.
          </p>
          <div className="mt-10">
            <TradePath />
          </div>
        </div>
        <p className="text-sm text-rail-muted">Private development build. No market data is connected.</p>
      </aside>
    </div>
  )
}
