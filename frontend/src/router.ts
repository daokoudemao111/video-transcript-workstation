export type AppRoute =
  | { name: 'workbench' }
  | { name: 'task-detail'; taskId: number }

export function readRoute(pathname = window.location.pathname): AppRoute {
  const match = /^\/tasks\/(\d+)\/?$/.exec(pathname)
  if (!match) return { name: 'workbench' }
  return { name: 'task-detail', taskId: Number(match[1]) }
}

export function openTaskDetail(taskId: number): AppRoute {
  window.history.pushState({ videoTranscriptDetail: true }, '', `/tasks/${taskId}`)
  return { name: 'task-detail', taskId }
}

export function returnToWorkbench(): AppRoute {
  window.history.replaceState({}, '', '/')
  return { name: 'workbench' }
}
