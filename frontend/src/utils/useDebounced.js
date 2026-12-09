import { useEffect, useState } from 'react'

// The value, but only after it has stopped changing for `delay` ms.
// Used so the search does not call the backend on every key press.
export default function useDebounced(value, delay = 300) {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])
  return debounced
}
