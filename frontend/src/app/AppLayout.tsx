import { NavLink, Outlet } from 'react-router'

import { navItems, type NavItem } from './nav'

const navLinkClass = ({ isActive }: { isActive: boolean }) =>
  isActive ? 'font-semibold underline' : 'hover:underline'

export function AppLayout({ items = navItems }: { items?: NavItem[] }) {
  return (
    <div className="min-h-screen bg-white text-slate-900">
      <header className="bg-brand text-brand-contrast">
        <nav
          aria-label="Main"
          className="mx-auto flex max-w-5xl items-center gap-6 px-4 py-3 text-sm"
        >
          <span className="text-base font-bold">PathCreators</span>
          {items.map((item) => (
            <NavLink key={item.id} to={item.to} end={item.end} className={navLinkClass}>
              {item.label}
            </NavLink>
          ))}
        </nav>
      </header>
      <main className="mx-auto max-w-5xl px-4 py-8">
        <Outlet />
      </main>
    </div>
  )
}
