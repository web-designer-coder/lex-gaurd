// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { api } from './api'
import { LandingPage, LoginPage, PublicHeader } from './PublicPages'
import { WaveField } from './WaveField'

const fiber = vi.hoisted(() => ({ fail: false }))
vi.mock('./api', () => ({ api: { login: vi.fn() } }))
vi.mock('@react-three/fiber', () => ({
  Canvas: ({ frameloop }: { frameloop: string }) => {
    if (fiber.fail) throw new Error('WebGL unavailable')
    return <div data-testid="webgl-canvas" data-frameloop={frameloop} />
  },
  useFrame: () => {},
}))

afterEach(() => { cleanup(); fiber.fail = false; vi.restoreAllMocks(); vi.unstubAllGlobals() })

describe('public experience', () => {
  it('links to a separate login and exposes the platform sections', () => {
    render(<><PublicHeader page="landing" signedIn={false} /><LandingPage /></>)
    expect(screen.getByRole('link', { name: 'Login' }).getAttribute('href')).toBe('/login')
    expect(screen.getByRole('link', { name: 'LexGuard home' })).toBeTruthy()
    expect(screen.queryByLabelText('Password')).toBeNull()
    for (const id of ['platform', 'workflow', 'security']) {
      expect(document.getElementById(id)).not.toBeNull()
    }
    expect(screen.getByRole('link', { name: /Explore the platform/ }).getAttribute('href')).toBe('#platform')
  })

  it('closes the mobile navigation on Escape or section selection', () => {
    render(<PublicHeader page="landing" signedIn={false} />)
    const menu = screen.getByRole('button', { name: 'Menu' })
    fireEvent.click(menu)
    expect(menu.getAttribute('aria-expanded')).toBe('true')
    fireEvent.keyDown(screen.getByRole('link', { name: 'Platform' }), { key: 'Escape' })
    expect(document.activeElement).toBe(menu)
    expect(menu.getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(menu)
    fireEvent.click(screen.getByRole('link', { name: 'Workflow' }))
    expect(menu.getAttribute('aria-expanded')).toBe('false')
  })

  it('shows all three sample steps and sends signed-in visitors to the workspace', () => {
    render(<LandingPage signedIn />)
    expect(screen.getByText('Refund policy · v1')).toBeTruthy()
    const draft = screen.getByRole('button', { name: /Request approval/ })
    fireEvent.click(draft)
    expect(draft.getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByText('₹4,500')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /Verify the receipt/ }))
    expect(draft.getAttribute('aria-pressed')).toBe('false')
    expect(screen.getByText('Original receipt returned')).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Open workspace' }).getAttribute('href')).toBe('/workspace')
  })

  it('offers a route back to the overview from login', () => {
    render(<><PublicHeader page="login" signedIn={false} /><LoginPage ssoEnabled /></>)
    expect(screen.getByRole('link', { name: 'Overview' }).getAttribute('href')).toBe('/')
    expect(screen.getByRole('link', { name: /identity provider/ }).getAttribute('href')).toBe('/api/auth/sso/start')
    expect(screen.getByLabelText('Password').getAttribute('type')).toBe('password')
  })

  it('submits the workspace credentials and displays an authentication error', async () => {
    vi.mocked(api.login).mockRejectedValueOnce(new Error('Invalid workspace or credentials'))
    render(<LoginPage ssoEnabled={false} />)
    fireEvent.change(screen.getByLabelText('Workspace code'), { target: { value: 'acme' } })
    fireEvent.change(screen.getByLabelText('Email address'), { target: { value: 'test@example.test' } })
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'test-password' } })
    fireEvent.click(screen.getByRole('button', { name: /Sign in to workspace/ }))
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Invalid workspace or credentials'))
    expect(api.login).toHaveBeenCalledWith('acme', 'test@example.test', 'test-password')
  })

  it.each(['landing', 'login'] as const)('renders the %s waves continuously without controls', (variant) => {
    vi.stubGlobal('matchMedia', () => ({
      matches: false, addEventListener: () => {}, removeEventListener: () => {},
    }))
    render(<WaveField variant={variant} />)
    expect(screen.getByTestId('webgl-canvas').dataset.frameloop).toBe('always')
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('renders the static field without mounting WebGL for reduced motion', () => {
    vi.stubGlobal('matchMedia', () => ({
      matches: true, addEventListener: () => {}, removeEventListener: () => {},
    }))
    const { container } = render(<WaveField variant="login" />)
    expect(container.querySelector('.static-field')).not.toBeNull()
    expect(screen.queryByTestId('webgl-canvas')).toBeNull()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('keeps the page usable when WebGL cannot initialize', () => {
    fiber.fail = true
    vi.stubGlobal('matchMedia', () => ({
      matches: false, addEventListener: () => {}, removeEventListener: () => {},
    }))
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const { container } = render(<WaveField />)
    expect(container.querySelector('.static-field')).not.toBeNull()
  })
})
