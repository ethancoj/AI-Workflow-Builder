export const apiFetch = (path, init) => fetch(path, {
  ...init, headers:{...init?.headers,'X-Preview':document.querySelector('meta[name=preview]').content}
})
export const apiErrorMessage = async res => (await res.json()).detail || res.statusText
