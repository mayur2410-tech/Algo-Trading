import { createContext, useCallback, useContext } from 'react'
import { QueryCache, QueryClient, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError, type Me, type PublicConfig } from '@/lib/api'

const ME = ['me']
const EXPIRED = ['session-expired']

/** Drop everything the previous user loaded, then record who is signed in now. */
function setSession(client: QueryClient, me: Me | null, expired = false) {
  client.removeQueries({ predicate: ({ queryKey }) => queryKey[0] === 'account' })
  client.setQueryData(ME, me)
  client.setQueryData(EXPIRED, expired)
}

export function createQueryClient() {
  const onError = (error: unknown) => {
    if (error instanceof ApiError && error.status === 401 && error.code !== 'invalid_credentials') {
      if (client.getQueryData(ME)) setSession(client, null, true)
    }
  }
  const client = new QueryClient({
    queryCache: new QueryCache({ onError }),
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        retry: (count, error) => count < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
      },
      mutations: { onError },
    },
  })
  return client
}

export function useMe() {
  const client = useQueryClient()
  return useQuery({
    queryKey: ME,
    refetchOnWindowFocus: 'always',
    queryFn: async () => {
      try {
        return await api<Me>('GET', '/me')
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) {
          if (client.getQueryData(ME) || error.code === 'session_expired') client.setQueryData(EXPIRED, true)
          return null
        }
        throw error
      }
    },
  })
}

/** Provided by the route guard, so signed-in pages never render with the session already gone. */
export const CurrentUserContext = createContext<Me | null>(null)

export function useCurrentUser(): Me {
  const me = useContext(CurrentUserContext)
  if (!me) throw new Error('useCurrentUser needs a signed-in session')
  return me
}

export function useSessionExpired() {
  return useQuery({ queryKey: EXPIRED, queryFn: () => false, enabled: false }).data === true
}

export function useExpireSession() {
  const client = useQueryClient()
  return useCallback(() => setSession(client, null, true), [client])
}

export function usePublicConfig() {
  return useQuery({ queryKey: ['config'], queryFn: () => api<PublicConfig>('GET', '/auth/config'), staleTime: Infinity })
}

export interface Credentials {
  email: string
  password: string
  display_name?: string
}

export function useSignIn(path: '/auth/login' | '/auth/register') {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: Credentials) => api<Me>('POST', path, { body }),
    onSuccess: (me) => setSession(client, me),
  })
}

export function useLogout() {
  const client = useQueryClient()
  const me = useCurrentUser()
  return useMutation({
    mutationFn: () => api<void>('POST', '/auth/logout', { csrf: me.csrf_token }),
    onSuccess: () => setSession(client, null),
  })
}
