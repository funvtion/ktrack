import { get, post } from './http'
import type { LoginPayload, RegisterPayload, RegisterResult, SessionUser, TokenPair } from './types'

/**
 * 与后端 M1 契约对齐（C-01）：
 * - login / refresh 只返回令牌，用户资料要再调 /users/me；
 * - register 返回 UserOut，不签发令牌，注册后需显式登录。
 */
export const authApi = {
  login: (payload: LoginPayload) => post<TokenPair>('/auth/login', payload),
  register: (payload: RegisterPayload) => post<RegisterResult>('/auth/register', payload),
  me: () => get<SessionUser>('/users/me'),
  logout: () => post<void>('/auth/logout', {}),
}
