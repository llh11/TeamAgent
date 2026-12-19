import { Outlet } from 'react-router-dom';
import { Navbar } from '@/components/layout/Navbar';

export function AppShell() {
  return (
    <>
      <Navbar />
      <main><Outlet /></main>
    </>
  );
}
