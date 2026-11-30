import { useEffect, useState } from 'react'

// The value, but only after it has stopped changing for `delay` ms. Use it
// for search boxes so typing "priya" sends one request, not five.
export function useDebouncedValue(value, delay = 250) {
  const [debounced, setDebounced] = useState(value)

  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delay)
    return () => window.clearTimeout(timer)
  }, [value, delay])

  return debounced
}
