import { Link } from 'wouter';
import { StateScreen } from '@/components/brand';

export default function NotFound() {
  return (
    <StateScreen testId="state-not-found" kicker="404" title="Wrong groove." body="There is no page here. The room lives at the start.">
      <Link href="/" className="press ink-shadow inline-flex rounded-full border-2 border-foreground bg-primary px-5 py-3 font-semibold text-primary-foreground" data-testid="link-home">
        Back to Music Room
      </Link>
    </StateScreen>
  );
}
