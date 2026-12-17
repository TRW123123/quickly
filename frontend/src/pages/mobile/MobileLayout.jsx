import { NavLink, Outlet } from 'react-router-dom';
import { useCommandCenterAccess } from '../../context/CommandCenterAccess';

const tab = ({ isActive }) =>
  `flex min-h-[48px] min-w-0 flex-1 items-center justify-center break-words border-t-2 px-1 py-2 text-center text-sm focus-visible:outline focus-visible:outline-2 focus-visible:!outline-offset-[-4px] focus-visible:!outline-teal-800 ${isActive ? 'border-teal-800 bg-teal-50 font-bold text-teal-800' : 'border-transparent font-medium text-gray-600'}`;

/** Phone shell: content on top, three tabs at the bottom. No desktop sidebar. */
export default function MobileLayout() {
  const canSeeOverview = useCommandCenterAccess() === 'allowed';
  return (
    <div className="flex h-[100dvh] w-full flex-col bg-gray-50 text-gray-900">
      <div className="min-h-0 flex-1 overflow-y-auto">
        <Outlet />
      </div>
      <nav
        aria-label="App-Navigation"
        className="flex border-t border-gray-200 bg-white"
        style={{ paddingBottom: 'env(safe-area-inset-bottom)' }}
      >
        {canSeeOverview && <NavLink to="/m/overview" className={tab}>Übersicht</NavLink>}
        <NavLink to="/m/replies" className={tab}>Antworten</NavLink>
        <NavLink to="/m/settings" className={tab}>Einstellungen</NavLink>
      </nav>
    </div>
  );
}
