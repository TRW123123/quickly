import { NavLink, Outlet } from 'react-router-dom';

const tab = ({ isActive }) =>
  `flex-1 py-3 text-center text-sm font-medium ${isActive ? 'text-teal-600' : 'text-gray-500'}`;

/** Phone shell: content on top, three tabs at the bottom. No desktop sidebar. */
export default function MobileLayout() {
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
        <NavLink to="/m/overview" className={tab}>Übersicht</NavLink>
        <NavLink to="/m/replies" className={tab}>Antworten</NavLink>
        <NavLink to="/m/settings" className={tab}>Einstellungen</NavLink>
      </nav>
    </div>
  );
}
