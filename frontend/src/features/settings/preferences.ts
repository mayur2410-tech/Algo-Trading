import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCurrentUser } from '@/features/auth/session'
import { api, type Preference } from '@/lib/api'

function useKey() {
  const me = useCurrentUser()
  return ['account', me.user.id, me.tenant.id, 'preferences']
}

export function usePreferences() {
  return useQuery({ queryKey: useKey(), queryFn: () => api<Preference[]>('GET', '/preferences') })
}

export function usePreferenceValue(key: Preference['key']) {
  return usePreferences().data?.find((preference) => preference.key === key)?.value
}

export function useSavePreference() {
  const client = useQueryClient()
  const { csrf_token: csrf } = useCurrentUser()
  const key = useKey()
  return useMutation({
    mutationFn: ({ id, value }: { id: string; value: string }) =>
      api<Preference>('PATCH', `/preferences/${id}`, { body: { value }, csrf }),
    onSuccess: (saved) =>
      client.setQueryData<Preference[]>(key, (list) => list?.map((item) => (item.id === saved.id ? saved : item))),
  })
}
