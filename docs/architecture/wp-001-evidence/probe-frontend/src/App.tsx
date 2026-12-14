import { useTranslation } from 'react-i18next'
import './i18n'
export default function App({ state = 'unknown' }: { state?: string }) {
  const { t } = useTranslation()
  return <main className="p-4 bg-white text-slate-900 dark:bg-slate-900 dark:text-slate-100"><h1>{t('status', { state })}</h1></main>
}
