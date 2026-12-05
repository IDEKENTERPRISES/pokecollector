import Button from './ios/Button'

/** A page or section whose data never arrived: says so, instead of looking empty. */
export default function LoadError({ message, onRetry, t, className = '' }) {
  return (
    <div role="alert" className={`space-y-4 rounded-[20px] bg-card px-4 py-10 text-center ${className}`}>
      <p className="text-subheadline text-red">{message}</p>
      <Button onClick={onRetry}>{t('scanner.queueTryAgain')}</Button>
    </div>
  )
}
