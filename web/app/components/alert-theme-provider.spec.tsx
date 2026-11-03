/** @jest-environment node */
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { usePathname, useSearchParams } from 'next/navigation'
import { ThemeProvider } from 'next-themes'
import AlertThemeProvider from './alert-theme-provider'
import useTheme from '@/hooks/use-theme'

jest.mock('next/navigation', () => ({ usePathname: jest.fn(), useSearchParams: jest.fn() }))

it.each([
  ['/app/diagnosis/run-once', 'embed=alert', 'dark'],
  ['/app/check/logs/existing-run', 'embed=alert', 'dark'],
  ['/app/check/logs/existing-run', '', 'light'],
  ['/app/check/workflow', 'embed=alert', 'light'],
  ['/apps', 'embed=alert', 'light'],
  ['/app/diagnosis/run-once', 'embed=other', 'light'],
])('scopes the forced appearance for %s?%s', (path, query, expected) => {
  jest.mocked(usePathname).mockReturnValue(path)
  jest.mocked(useSearchParams).mockReturnValue(new URLSearchParams(query) as ReturnType<typeof useSearchParams>)
  function Probe() {
    return <span data-current-theme={useTheme().theme}>analysis</span>
  }
  const html = renderToStaticMarkup(<AlertThemeProvider><Probe /></AlertThemeProvider>)
  expect(html).toContain(`data-current-theme="${expected}"`)
})

it('uses the forced dark theme for components even when the stored/default preference is light', () => {
  function Probe() {
    return <span data-current-theme={useTheme().theme}>analysis</span>
  }
  const html = renderToStaticMarkup(<ThemeProvider defaultTheme='light' forcedTheme='dark'><Probe /></ThemeProvider>)
  expect(html).toContain('data-current-theme="dark"')
})
