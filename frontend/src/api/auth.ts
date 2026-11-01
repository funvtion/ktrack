import { get, post } from './http'
import type { LoginPayload, RegisterPayload, SessionUser, TokenPair } from './types'

export const authApi = {
  login: (payload: LoginPayload) => post<TokenPair>('/auth/login', payload),
  register: (payload: RegisterPayload) => post<TokenPair>('/auth/register', payload),
  me: () => get<SessionUser>('/users/me'),
  logout: () => post<{ ok: boolean }>('/auth/logout', {}),
}
