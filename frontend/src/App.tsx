import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Link, NavLink, Navigate, Outlet, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { AudioLines, BookOpen, BriefcaseBusiness, ChartNoAxesColumn, ClipboardList, Database, FileText, GitCompare, House, LogOut, Menu, Mic, Moon, Settings, Sun, X } from 'lucide-react'
import { useAuth } from './auth'
import { ErrorState, Loading, Missing, useAction } from './ui'
import { AuthPage, ProfilePage } from './pages/account'
import { GapPage, JobsPage, ResumesPage } from './pages/analysis'
import { InterviewSetup, InterviewRoom, FeedbackPage, InterviewHistory } from './pages/interviews'
import { LearningPage } from './pages/learning'
import { AdminPage, AnalyticsPage, Dashboard, PrivacyPage, ReceiptPage } from './pages/workspace'

const mainLinks = [
  ['/dashboard', 'Overview', House], ['/interviews/new', 'Start interview', Mic],
  ['/interviews', 'Interview history', ClipboardList], ['/learning', 'Learning roadmap', BookOpen],
  ['/analytics', 'Performance', ChartNoAxesColumn],
] as const
const workspaceLinks = [
  ['/resumes', 'Resumes', FileText], ['/jobs', 'Job descriptions', BriefcaseBusiness], ['/skill-gaps', 'Skill gaps', GitCompare],
] as const

function Brand() {
  return <Link to="/" className="brand"><span className="brand-mark"><AudioLines size={23} aria-hidden /></span>Interview<span className="brand-accent">Studio</span></Link>
}

function Theme() {
  const [dark, setDark] = useState(() => {
    try { return (localStorage.getItem('interview-studio:theme') ?? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')) === 'dark' }
    catch { return false }
  })
  useEffect(() => { document.documentElement.dataset.theme = dark ? 'dark' : 'light' }, [dark])
  return <button className="icon-button" aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'} onClick={() => {
    setDark(!dark)
    try { localStorage.setItem('interview-studio:theme', dark ? 'light' : 'dark') } catch { /* Theme still works for this visit. */ }
  }}>{dark ? <Sun size={19} /> : <Moon size={19} />}</button>
}

function Shell() {
  const { user, signOut } = useAuth()
  const [menu, setMenu] = useState(false)
  const navigate = useNavigate()
  const action = useAction()
  useEffect(() => {
    if (menu) document.querySelector<HTMLElement>('#app-navigation nav a')?.focus()
  }, [menu])
  function links(items: typeof mainLinks | typeof workspaceLinks) {
    return items.map(([url, label, Icon]) => <NavLink key={url} to={url} end={url === '/interviews'} onClick={() => setMenu(false)}><Icon size={18} aria-hidden />{label}</NavLink>)
  }
  return <div className="shell">
    <a className="skip" href="#main">Skip to content</a>
    <aside className={`sidebar ${menu ? 'open' : ''}`} id="app-navigation" onKeyDown={event => {
      if (event.key === 'Escape' && menu) {
        setMenu(false)
        document.getElementById('navigation-toggle')?.focus()
      }
    }}>
      <Brand /><nav aria-label="Workspace navigation"><span className="nav-group">Practice</span>{links(mainLinks)}
      <span className="nav-group">Preparation</span>{links(workspaceLinks)}
      <span className="nav-group">Account</span><NavLink to="/settings" onClick={() => setMenu(false)}><Settings size={18} aria-hidden />Settings &amp; privacy</NavLink>
      {user?.role === 'administrator' && <NavLink to="/admin/knowledge" onClick={() => setMenu(false)}><Database size={18} aria-hidden />Knowledge base</NavLink>}</nav>
      <div className="side-footer"><button className="secondary small" disabled={action.pending} onClick={() => void action.run(async () => { await signOut(); navigate('/login') })}><LogOut size={16} aria-hidden /> Sign out</button><ErrorState error={action.error} /></div>
    </aside>
    <div className="workspace">
      <header className="topbar"><button id="navigation-toggle" className="icon-button mobile-menu" aria-label={menu ? 'Close navigation' : 'Open navigation'} aria-expanded={menu} aria-controls="app-navigation" onClick={() => setMenu(!menu)}>{menu ? <X /> : <Menu />}</button>
      <span className="top-label">Candidate workspace</span><div className="top-tools"><Theme /><Link to="/settings" className="avatar" aria-label="Account settings">{(user?.profile.display_name || user?.email || 'U').slice(0, 1).toUpperCase()}</Link></div></header>
      <main id="main" tabIndex={-1} className="main-content"><Outlet /></main>
    </div>
  </div>
}

function RequireAccount({ admin = false }: { admin?: boolean }) {
  const { user, error, reload } = useAuth()
  const { pathname } = useLocation()
  if (error && !user) return <main className="public-main"><ErrorState error={error} retry={reload} /></main>
  if (user === undefined) return <main className="public-main"><Loading label="Checking your session" /></main>
  if (!user) return <Navigate replace to="/login" state={{ from: pathname }} />
  if (admin && user.role !== 'administrator') return <Navigate replace to="/dashboard" />
  return <Outlet />
}

function Public({ children }: { children: ReactNode }) {
  const { user } = useAuth()
  return <div className="public"><a className="skip" href="#main">Skip to content</a><header className="public-header"><Brand /><nav aria-label="Account"><Theme />{user ? <Link className="primary" to="/dashboard">My workspace</Link> : <><Link to="/login">Sign in</Link><Link className="primary" to="/register">Get started</Link></>}</nav></header>
    <main id="main" tabIndex={-1}>{children}</main></div>
}

function Landing() {
  const { user } = useAuth()
  return <Public><div className="landing">
    <div className="hero-copy"><h1>Practice for the interview you want.</h1><p>Turn your resume and a job description into focused mock interviews, actionable feedback, and a study plan you can follow.</p>
    <div className="actions"><Link className="primary" to={user ? '/interviews/new' : '/register'}>{user ? 'Set up an interview' : 'Create your account'}</Link><a className="secondary" href="#practice">See how it works</a></div></div>
    <div className="hero-art" aria-hidden="true"><div className="hero-window"><div className="hero-window-top"><span className="brand-mark"><AudioLines size={21}/></span><strong>Interview Studio</strong><span className="preview-tag">Sample question</span></div><div className="hero-question"><Mic size={24}/><strong>How would you make an API request safe to retry?</strong><div className="preview-line"/><div className="preview-line short"/></div><div className="hero-bottom"><span><FileText size={18}/> Written practice</span><span><AudioLines size={18}/> Voice practice</span></div></div></div>
  </div><section id="practice" className="feature-grid" aria-label="How interview preparation works">
    <article><FileText aria-hidden/><h2>Prepare for a role</h2><p>Review what your resume shows against a job’s requirements.</p></article>
    <article><Mic aria-hidden/><h2>Practice one question at a time</h2><p>Write or speak your answers. Review transcripts before submitting them.</p></article>
    <article><BookOpen aria-hidden/><h2>Know what to study next</h2><p>Use rubric-based feedback and a learning roadmap to guide your practice.</p></article>
  </section></Public>
}

export function App() {
  return <Routes>
    <Route path="/" element={<Landing />} />
    {(['login', 'register', 'verify-email', 'forgot-password', 'reset-password', 'resend-verification'] as const).map(mode =>
      <Route key={mode} path={mode} element={<Public><AuthPage key={mode} mode={mode} /></Public>} />)}
    <Route path="privacy-requests/:id" element={<Public><ReceiptPage /></Public>} />
    <Route element={<RequireAccount />}><Route element={<Shell />}>
      <Route path="dashboard" element={<Dashboard />} />
      <Route path="onboarding" element={<ProfilePage onboarding />} />
      <Route path="resumes/:id?" element={<ResumesPage />} />
      <Route path="jobs/:id?" element={<JobsPage />} />
      <Route path="skill-gaps/:id?" element={<GapPage />} />
      <Route path="interviews/new" element={<InterviewSetup />} />
      <Route path="interviews" element={<InterviewHistory />} />
      <Route path="interviews/:id/text" element={<InterviewRoom />} />
      <Route path="interviews/:id/voice" element={<InterviewRoom voice />} />
      <Route path="interviews/:id/feedback" element={<FeedbackPage />} />
      <Route path="learning/:id?" element={<LearningPage />} />
      <Route path="analytics" element={<AnalyticsPage />} />
      <Route path="settings" element={<PrivacyPage />} />
      <Route element={<RequireAccount admin />}><Route path="admin/knowledge/:id?" element={<AdminPage />} /></Route>
    </Route></Route>
    <Route path="*" element={<Public><div className="public-main"><Missing /></div></Public>} />
  </Routes>
}
