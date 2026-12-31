import AppStorePanel from '../components/cockpit/AppStorePanel';

export default function Apps() {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto max-w-6xl space-y-3 px-6 py-5">
        <h1 className="text-xl font-semibold text-gray-900">Apps</h1>
        <AppStorePanel />
      </div>
    </div>
  );
}
