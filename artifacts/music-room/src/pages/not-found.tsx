import { Link } from 'wouter';
import { StateScreen } from '@/components/brand';

export default function NotFound() {
  return (
    <StateScreen testId="state-not-found" kicker="404" title="Wrong groove." body="There is no page here. The room lives at the start.">
      <Link href="/" className="btn-candy candy-magenta inline-flex rounded-full px-5 py-3 font-semibold" data-testid="link-home">
        Back to Music Room
      </Link>
    </StateScreen>
  );
}
