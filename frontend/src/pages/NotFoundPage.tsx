import { Link } from "react-router-dom";

import { Icon } from "../components/Icon";

export function NotFoundPage() {
  return (
    <div className="not-found">
      <span className="not-found-code">404</span>
      <h1>This shelf is empty</h1>
      <p>The page you requested does not exist. Head back to the dashboard to keep tracking your food.</p>
      <Link to="/" className="btn btn-primary">
        <Icon name="arrowRight" size={17} />
        Back to dashboard
      </Link>
    </div>
  );
}
