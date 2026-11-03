// Presentation metadata is scoped to customer-visible analysis pages only.
export const isAlertEmbed = (pathname: string, embed: string | null) =>
  embed === 'alert' && /^\/app\/[^/]+\/(?:logs\/[^/]+|run-once)\/?$/.test(pathname)
