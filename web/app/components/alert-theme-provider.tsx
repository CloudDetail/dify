'use client'

import type { ReactNode } from 'react'
import { useLayoutEffect } from 'react'
import { usePathname, useSearchParams } from 'next/navigation'
import { ThemeProvider } from 'next-themes'
import { ConfigProvider, theme as antdTheme } from 'antd'
import { isAlertEmbed } from '@/utils/alert-embed'

const AlertThemeProvider = ({ children }: { children: ReactNode }) => {
  const embedded = isAlertEmbed(usePathname(), useSearchParams().get('embed'))

  useLayoutEffect(() => {
    if (embedded)
      document.documentElement.dataset.apoAppearance = 'ecloud-alert'
    else
      delete document.documentElement.dataset.apoAppearance
    return () => {
      delete document.documentElement.dataset.apoAppearance
    }
  }, [embedded])

  return (
    <ThemeProvider
      attribute='data-theme'
      forcedTheme={embedded ? 'dark' : 'light'}
      defaultTheme='light'
      enableSystem
      disableTransitionOnChange
    >
      <ConfigProvider theme={embedded ? {
        algorithm: antdTheme.darkAlgorithm,
        token: {
          colorPrimary: '#3887ff',
          colorBgBase: '#0b1524',
          colorBgContainer: '#232c3b',
          colorBgElevated: '#293952',
          colorText: '#ccdaf0',
          colorTextSecondary: '#a9bfdf',
          colorBorder: '#394b66',
          colorBorderSecondary: '#2c3a50',
          fontSize: 12,
          borderRadius: 4,
        },
        components: { Table: { headerBg: '#373739', rowHoverBg: '#293952' } },
      } : undefined}>
        {children}
      </ConfigProvider>
    </ThemeProvider>
  )
}

export default AlertThemeProvider
