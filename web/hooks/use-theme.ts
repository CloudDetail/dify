import { Theme } from '@/types/app'
import { useTheme as useBaseTheme } from 'next-themes'

const useTheme = () => {
  const { theme, resolvedTheme, forcedTheme, ...rest } = useBaseTheme()
  return {
    // only returns 'light' or 'dark' theme
    theme: (forcedTheme || (theme === Theme.system ? resolvedTheme : theme)) as Theme,
    forcedTheme,
    ...rest,
  }
}

export default useTheme
