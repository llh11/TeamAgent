import { CheckCircle2 } from 'lucide-react';
import { useFoundation } from '@/context/FoundationContext';

export function ToastContainer() {
  const { toasts } = useFoundation();

  if (toasts.length === 0) return null;

  return (
    <div className="toast-stack" role="status" aria-live="polite">
      {toasts.map((toast) => (
        <div key={toast.id} className="toast-item">
          <CheckCircle2 size={16} color="var(--accent-secondary)" />
          <span>{toast.message}</span>
        </div>
      ))}
    </div>
  );
}
