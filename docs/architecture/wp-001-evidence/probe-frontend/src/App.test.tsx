import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import App from './App'
test('renders translated, escaped status text', () => {
  render(<App state="<b>ok</b>" />)
  expect(screen.getByRole('heading').textContent).toBe('Platform status: <b>ok</b>')
  expect(document.querySelector('b')).toBeNull()
})
